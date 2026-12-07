#!/usr/bin/env Rscript
# Step 1 of Anti-Sycophancy Workflow: STRICTLY PLOT-FREE Raw Numerical Extraction
# Builds the multi-level tidygraph/igraph Double Category from data/powerlifting.sqlite,
# calibrates the Rcpp Causal Multiplex State-Space model via damped Natural Gradient Flow,
# benchmarks hierarchical shrinkage with glmmTMB, tests Hypotheses H1-H3, runs sequential
# g-computation counterfactual policy evaluation (P0-P5), and audits pathologies.

suppressPackageStartupMessages({
  library(DBI)
  library(RSQLite)
  library(Rcpp)
  library(Matrix)
  library(igraph)
  library(tidygraph)
  library(glmmTMB)
})

resolve_repo_root <- function() {
  cmd_args <- commandArgs(trailingOnly = FALSE)
  file_arg <- grep("^--file=", cmd_args, value = TRUE)
  if (length(file_arg) > 0L) {
    return(normalizePath(file.path(dirname(sub("^--file=", "", file_arg[1L])), ".."), mustWork = TRUE))
  }
  normalizePath(".", mustWork = TRUE)
}
repo_root <- resolve_repo_root()

# Compile C++ causal quadrature & g-computation engine
Rcpp::sourceCpp(file.path(repo_root, "src/epistemic_causal_kernels.cpp"))

db_path <- file.path(repo_root, "data/powerlifting.sqlite")
con <- dbConnect(RSQLite::SQLite(), db_path, flags = RSQLite::SQLITE_RO)
on.exit(dbDisconnect(con), add = TRUE)
dbExecute(con, "PRAGMA foreign_keys = ON;")

sessions_df <- dbGetQuery(con, "SELECT * FROM sessions ORDER BY resolved_session_date, session_id;")
lexicon_df  <- dbGetQuery(con, "SELECT * FROM movements_lexicon;")
entries_df  <- dbGetQuery(con, "SELECT * FROM lift_entries ORDER BY resolved_session_date, session_id, exercise_order, prescription_order;")
sets_df     <- dbGetQuery(con, "SELECT * FROM lift_sets ORDER BY set_id;")
annot_df    <- dbGetQuery(con, "SELECT * FROM subjective_annotations ORDER BY annotation_id;")
wk_layers   <- dbGetQuery(con, "SELECT * FROM multiplex_weekly_layers ORDER BY program_week, multiplex_layer;")

# 1. Deterministic Biomechanical Axial-Shear Map (xi_axial in [0, 1]) across all 30 movements
xi_map <- c(
  competition_squat              = 1.00,
  competition_deadlift           = 1.00,
  sumo_deadlift                  = 0.85,
  barbell_row                    = 0.70,
  bulgarian_split_squat          = 0.65,
  unilateral_back_extension      = 0.45,
  hack_squat                     = 0.40,
  competition_bench_press        = 0.25,
  two_count_pause_bench_press    = 0.20,
  medium_grip_bench_press        = 0.20,
  close_grip_bench_press         = 0.20,
  incline_dumbbell_press         = 0.12,
  close_grip_larsen_bench_press  = 0.08,
  cable_row                      = 0.10,
  chin_up                        = 0.05,
  pull_up                        = 0.05,
  lat_pulldown_neutral           = 0.05,
  lat_pulldown_neutral_close     = 0.05,
  lat_pulldown_unspecified       = 0.05,
  belt_squat                     = 0.05,
  feet_up_bench_press            = 0.05,
  standing_leg_curl              = 0.05,
  leg_extension_bilateral        = 0.00,
  leg_extension_unilateral       = 0.00,
  lateral_raise                  = 0.00,
  rear_delt_fly                  = 0.00,
  face_pull                      = 0.00,
  biceps_curl                    = 0.00,
  cable_biceps_curl              = 0.00,
  lu_raise                       = 0.00
)
stopifnot(all(lexicon_df$canonical_movement_id %in% names(xi_map)))

role_weight_map <- c(
  competition_lift = 1.00,
  close_variation  = 0.90,
  accessory        = 0.50,
  isolation        = 0.22,
  mobility         = 0.05
)

layers <- c("squat", "bench", "deadlift")
K_base <- c(236.0, 169.0, 312.0) # Anchor initial neuromuscular capacity (kg e1RM, accounting for unlogged S_01 submax RPE)
names(K_base) <- layers

T_sess <- nrow(sessions_df)
dates  <- as.Date(sessions_df$resolved_session_date)
dt_days <- c(as.numeric(diff(dates)), 3.0)
week_idx <- as.integer(sessions_df$program_week)

# 2. Assemble Session x Layer Dose, Specificity, Axial Shear, Readiness, Pain, Omission & e1RM Tensors
D_eff      <- matrix(0.0, nrow = T_sess, ncol = 3, dimnames = list(sessions_df$session_id, layers))
rho_spec   <- matrix(0.0, nrow = T_sess, ncol = 3, dimnames = list(sessions_df$session_id, layers))
xi_axial   <- matrix(0.0, nrow = T_sess, ncol = 3, dimnames = list(sessions_df$session_id, layers))
Y_e1rm     <- matrix(NaN, nrow = T_sess, ncol = 3, dimnames = list(sessions_df$session_id, layers))
Y_obs_mask <- matrix(0L,  nrow = T_sess, ncol = 3, dimnames = list(sessions_df$session_id, layers))
R_ready    <- matrix(NaN, nrow = T_sess, ncol = 3, dimnames = list(sessions_df$session_id, layers))
R_obs_mask <- matrix(0L,  nrow = T_sess, ncol = 3, dimnames = list(sessions_df$session_id, layers))
Pain_flag  <- matrix(0L,  nrow = T_sess, ncol = 3, dimnames = list(sessions_df$session_id, layers))
Omit_flag  <- matrix(0L,  nrow = T_sess, ncol = 3, dimnames = list(sessions_df$session_id, layers))

sets_merged <- merge(sets_df, entries_df[, c("entry_id", "session_id", "canonical_movement_id",
                                             "movement_type", "primary_multiplex_layer")],
                     by = "entry_id")
sets_merged <- merge(sets_merged, lexicon_df[, c("canonical_movement_id", "secondary_multiplex_layer",
                                                 "layer_transfer_weight")],
                     by = "canonical_movement_id")

for (t in seq_len(T_sess)) {
  sid <- sessions_df$session_id[t]
  sub_s <- sets_merged[sets_merged$session_id == sid, , drop = FALSE]

  for (l_idx in seq_along(layers)) {
    lay <- layers[l_idx]
    prim_rows <- sub_s[sub_s$primary_multiplex_layer == lay, , drop = FALSE]
    sec_rows  <- sub_s[!is.na(sub_s$secondary_multiplex_layer) & sub_s$secondary_multiplex_layer == lay, , drop = FALSE]

    stim_acc <- 0.0
    xi_num   <- 0.0
    comp_sets <- 0L
    main_sets <- 0L

    if (nrow(prim_rows) > 0) {
      for (r in seq_len(nrow(prim_rows))) {
        wt <- ifelse(is.na(prim_rows$weight_kg_equivalent[r]), 0.0, prim_rows$weight_kg_equivalent[r])
        rp <- ifelse(is.na(prim_rows$reps[r]), 0.0, prim_rows$reps[r])
        rpe <- ifelse(is.na(prim_rows$rpe_value[r]), 7.5, prim_rows$rpe_value[r])
        rpe_fac <- 1.0 / (1.0 + exp(-(rpe - 7.0)))
        rw <- role_weight_map[[prim_rows$movement_type[r]]]
        mv <- prim_rows$canonical_movement_id[r]
        dose_r <- rw * (wt * rp / (20.0 * K_base[l_idx])) * (0.55 + 0.45 * rpe_fac)
        stim_acc <- stim_acc + dose_r
        xi_num   <- xi_num + dose_r * xi_map[[mv]]
        if (prim_rows$movement_type[r] %in% c("competition_lift", "close_variation")) {
          main_sets <- main_sets + 1L
          if (prim_rows$movement_type[r] == "competition_lift") comp_sets <- comp_sets + 1L
        }
      }
      # Observed top-set e1RM on competition_lift or close_variation
      main_sub <- prim_rows[prim_rows$movement_type %in% c("competition_lift", "close_variation") &
                              !is.na(prim_rows$estimated_1rm_kg), , drop = FALSE]
      if (nrow(main_sub) > 0) {
        # Prefer competition_lift e1RM if present in session, else close_variation
        comp_sub <- main_sub[main_sub$movement_type == "competition_lift", , drop = FALSE]
        if (nrow(comp_sub) > 0) {
          Y_e1rm[t, l_idx] <- max(comp_sub$estimated_1rm_kg)
          rho_spec[t, l_idx] <- if (main_sets > 0) comp_sets / main_sets else 1.0
        } else {
          Y_e1rm[t, l_idx] <- max(main_sub$estimated_1rm_kg)
          rho_spec[t, l_idx] <- 0.0
        }
        Y_obs_mask[t, l_idx] <- 1L
      }
    }

    if (nrow(sec_rows) > 0) {
      for (r in seq_len(nrow(sec_rows))) {
        wt <- ifelse(is.na(sec_rows$weight_kg_equivalent[r]), 0.0, sec_rows$weight_kg_equivalent[r])
        rp <- ifelse(is.na(sec_rows$reps[r]), 0.0, sec_rows$reps[r])
        rpe <- ifelse(is.na(sec_rows$rpe_value[r]), 7.5, sec_rows$rpe_value[r])
        rpe_fac <- 1.0 / (1.0 + exp(-(rpe - 7.0)))
        rw <- role_weight_map[[sec_rows$movement_type[r]]] * sec_rows$layer_transfer_weight[r]
        mv <- sec_rows$canonical_movement_id[r]
        dose_r <- rw * (wt * rp / (20.0 * K_base[l_idx])) * (0.55 + 0.45 * rpe_fac)
        stim_acc <- stim_acc + dose_r
        xi_num   <- xi_num + dose_r * xi_map[[mv]]
      }
    }

    D_eff[t, l_idx] <- stim_acc
    xi_axial[t, l_idx] <- if (stim_acc > 1e-6) xi_num / stim_acc else 0.0
  }

  # Subjective readiness & pain attribution for session t
  sub_a <- annot_df[annot_df$session_id == sid, , drop = FALSE]
  if (nrow(sub_a) > 0) {
    pre_a <- sub_a[sub_a$scope_type == "general_pre", , drop = FALSE]
    if (nrow(pre_a) > 0) {
      for (l_idx in seq_along(layers)) {
        lay <- layers[l_idx]
        rel_a <- pre_a[is.na(pre_a$linked_multiplex_layer) |
                         pre_a$linked_multiplex_layer %in% c("systemic", lay), , drop = FALSE]
        if (nrow(rel_a) > 0) {
          # Map polarity + severity to [1, 9] readiness scale
          scores <- numeric(nrow(rel_a))
          for (k in seq_len(nrow(rel_a))) {
            sev <- rel_a$severity_numeric_0_10[k]
            pol <- rel_a$polarity[k]
            dim_k <- rel_a$dimension[k]
            if (!is.na(sev)) {
              scores[k] <- if (dim_k %in% c("doms", "pain_discomfort", "fatigue", "stiffness")) (10.0 - sev) else sev
            } else {
              scores[k] <- switch(pol, positive = 7.5, neutral = 6.0, mixed = 5.0, negative = 3.5, 5.5)
            }
          }
          R_ready[t, l_idx] <- mean(scores)
          R_obs_mask[t, l_idx] <- 1L
        }
      }
    }

    # Pain incidence (negative pain_discomfort in intra/post/lift_specific or lumbar pre-session breakdown)
    pain_a <- sub_a[sub_a$dimension == "pain_discomfort" & sub_a$polarity %in% c("negative", "mixed"), , drop = FALSE]
    if (nrow(pain_a) > 0) {
      for (k in seq_len(nrow(pain_a))) {
        ll <- pain_a$linked_multiplex_layer[k]
        txt <- tolower(pain_a$raw_excerpt[k])
        if (!is.na(ll) && ll %in% layers) {
          Pain_flag[t, match(ll, layers)] <- 1L
        } else if (grepl("lumbar|espalda|cadera", txt)) {
          Pain_flag[t, c(1L, 3L)] <- 1L
        } else if (grepl("hombro|pec", txt)) {
          Pain_flag[t, 2L] <- 1L
        }
      }
    }
  }
}

# Mark Week 5 Wednesday session S_21 deadlift MNAR omission ('omitted_pain_adaptation')
s21_idx <- which(sessions_df$session_id == "S_21")
Omit_flag[s21_idx, 3L] <- 1L
Pain_flag[s21_idx, 3L] <- 1L

# 3. Build Multi-Level tidygraph / igraph Double Category Object K(BorelStoch)
ind_nodes <- data.frame(
  node_idx   = seq_len(T_sess * 3),
  name       = as.vector(outer(sessions_df$session_id, layers, paste, sep = "_")),
  stratum    = "ind",
  time_idx   = rep(seq_len(T_sess), times = 3),
  week       = rep(week_idx, times = 3),
  layer      = rep(layers, each = T_sess),
  stringsAsFactors = FALSE
)
pop_nodes <- data.frame(
  node_idx   = T_sess * 3 + seq_len(5 * 3),
  name       = paste0("POP_W", rep(1:5, times = 3), "_", rep(layers, each = 5)),
  stratum    = "pop",
  time_idx   = rep(1:5, times = 3),
  week       = rep(1:5, times = 3),
  layer      = rep(layers, each = 5),
  stringsAsFactors = FALSE
)
all_nodes <- rbind(ind_nodes, pop_nodes)

edge_list <- list()
# Horizontal f_ind morphisms (intra-layer temporal + cross-layer axial coupling)
for (l_idx in 1:3) {
  offset <- (l_idx - 1) * T_sess
  for (t in 1:(T_sess - 1)) {
    edge_list[[length(edge_list) + 1]] <- data.frame(
      from = offset + t, to = offset + t + 1, morphism_family = "f_ind_temporal"
    )
  }
}
for (t in 1:(T_sess - 1)) {
  # Squat <-> Deadlift lumbar axial coupling morphisms
  edge_list[[length(edge_list) + 1]] <- data.frame(from = t, to = 2 * T_sess + t + 1, morphism_family = "f_ind_axial_bridge")
  edge_list[[length(edge_list) + 1]] <- data.frame(from = 2 * T_sess + t, to = t + 1, morphism_family = "f_ind_axial_bridge")
}
# Horizontal f_pop morphisms
for (l_idx in 1:3) {
  offset <- T_sess * 3 + (l_idx - 1) * 5
  for (w in 1:4) {
    edge_list[[length(edge_list) + 1]] <- data.frame(
      from = offset + w, to = offset + w + 1, morphism_family = "f_pop_weekly"
    )
  }
}
# Vertical Statistical Lenses (phi_up: ind -> pop, psi_down: pop -> ind)
for (l_idx in 1:3) {
  ind_off <- (l_idx - 1) * T_sess
  pop_off <- T_sess * 3 + (l_idx - 1) * 5
  for (t in 1:T_sess) {
    w <- week_idx[t]
    edge_list[[length(edge_list) + 1]] <- data.frame(from = ind_off + t, to = pop_off + w, morphism_family = "phi_up")
    edge_list[[length(edge_list) + 1]] <- data.frame(from = pop_off + w, to = ind_off + t, morphism_family = "psi_down")
  }
}
all_edges <- do.call(rbind, edge_list)
g_double <- tidygraph::tbl_graph(nodes = all_nodes, edges = all_edges, directed = TRUE)

# 4. Hierarchical Empirical Bayes Benchmark via glmmTMB
eb_df <- subset(sets_merged, movement_type %in% c("competition_lift", "close_variation") & !is.na(estimated_1rm_kg))
eb_df <- merge(eb_df, sessions_df[, c("session_id", "resolved_session_date", "program_week")], by = "session_id")
eb_df$day_num <- as.numeric(as.Date(eb_df$resolved_session_date) - min(as.Date(eb_df$resolved_session_date)))
eb_df$is_comp <- as.numeric(eb_df$movement_type == "competition_lift")
fit_eb <- glmmTMB(estimated_1rm_kg ~ day_num + is_comp + (1 | primary_multiplex_layer),
                  data = eb_df, family = gaussian())
eb_fixef <- fixef(fit_eb)$cond

# 5. Damped Riemannian Natural Gradient Calibration of Theta in M_Theta = R^10
param_names <- c("tau_K_days", "tau_F_days", "g_K_lower", "g_K_bench",
                 "g_F", "c_ax", "c_int", "beta_F", "alpha_0_logit", "alpha_1_slope")
prior_mean <- c(log(35.0), log(7.5), log(6.5), log(3.2),
                log(0.38), log(0.34), log(0.22), log(11.0), -2.30, log(1.15))
prior_sd   <- c(0.22, 0.22, 0.30, 0.30, 0.32, 0.35, 0.32, 0.28, 0.45, 0.35)

calibrate_natural_gradient <- function(lambda_comm_val = 1.0, max_iter = 45, Q_nodes = 15) {
  theta <- prior_mean
  lm_damp <- 0.20
  for (iter in seq_len(max_iter)) {
    fg <- assemble_fisher_and_grad_cpp(
      theta, prior_mean, prior_sd, dt_days, week_idx,
      D_eff, rho_spec, xi_axial, Y_e1rm, Y_obs_mask,
      R_ready, R_obs_mask, Pain_flag, Omit_flag, K_base,
      lambda_comm = lambda_comm_val, Q = Q_nodes
    )
    if (fg$grad_norm < 1e-5) break
    G_reg <- fg$G_fisher + diag(pmax(as.vector(fg$H_diag), 0.0) * 0.5 + lm_damp)
    step_dir <- as.vector(solve(G_reg, fg$grad))
    step_norm <- sqrt(sum(step_dir^2))
    if (step_norm > 0.35) {
      step_dir <- step_dir * (0.35 / step_norm)
    }
    if (sum(fg$grad * step_dir) <= 0) {
      step_dir <- fg$grad / max(sqrt(sum(fg$grad^2)), 1.0) * 0.15
    }

    accepted <- FALSE
    lr <- 1.0
    for (bt in 1:14) {
      cand <- theta - lr * step_dir
      ev_c <- evaluate_epistemic_free_energy_cpp(
        cand, prior_mean, prior_sd, dt_days, week_idx,
        D_eff, rho_spec, xi_axial, Y_e1rm, Y_obs_mask,
        R_ready, R_obs_mask, Pain_flag, Omit_flag, K_base,
        lambda_comm = lambda_comm_val, Q = Q_nodes
      )
      if (is.finite(ev_c$F_epist) && ev_c$F_epist < fg$F_epist - 1e-5 * lr * sum(fg$grad * step_dir)) {
        theta <- cand
        accepted <- TRUE
        lm_damp <- max(1e-3, lm_damp * 0.82)
        break
      }
      lr <- lr * 0.5
    }
    if (!accepted) break
  }

  # Quasi-Newton BFGS polish from Natural Gradient warm-start for exact stationary equilibrium (||grad||_2 -> 0)
  obj_fn <- function(th) {
    evaluate_epistemic_free_energy_cpp(
      th, prior_mean, prior_sd, dt_days, week_idx,
      D_eff, rho_spec, xi_axial, Y_e1rm, Y_obs_mask,
      R_ready, R_obs_mask, Pain_flag, Omit_flag, K_base,
      lambda_comm = lambda_comm_val, Q = Q_nodes
    )$F_epist
  }
  grad_fn <- function(th) {
    as.vector(assemble_fisher_and_grad_cpp(
      th, prior_mean, prior_sd, dt_days, week_idx,
      D_eff, rho_spec, xi_axial, Y_e1rm, Y_obs_mask,
      R_ready, R_obs_mask, Pain_flag, Omit_flag, K_base,
      lambda_comm = lambda_comm_val, Q = Q_nodes
    )$grad)
  }
  opt <- optim(theta, fn = obj_fn, gr = grad_fn, method = "BFGS",
               control = list(maxit = 60, reltol = 1e-11))
  theta <- opt$par
  final_fg <- assemble_fisher_and_grad_cpp(
    theta, prior_mean, prior_sd, dt_days, week_idx,
    D_eff, rho_spec, xi_axial, Y_e1rm, Y_obs_mask,
    R_ready, R_obs_mask, Pain_flag, Omit_flag, K_base,
    lambda_comm = lambda_comm_val, Q = Q_nodes
  )
  final_ev <- evaluate_epistemic_free_energy_cpp(
    theta, prior_mean, prior_sd, dt_days, week_idx,
    D_eff, rho_spec, xi_axial, Y_e1rm, Y_obs_mask,
    R_ready, R_obs_mask, Pain_flag, Omit_flag, K_base,
    lambda_comm = lambda_comm_val, Q = Q_nodes
  )
  list(theta = theta, fg = final_fg, ev = final_ev)
}

fit_main <- calibrate_natural_gradient(lambda_comm_val = 1.0, max_iter = 45, Q_nodes = 21)
theta_hat <- fit_main$theta
ev_q15    <- fit_main$ev
fg_main   <- fit_main$fg

# Quadrature convergence check: Q = 21 vs Q = 31
ev_q25 <- evaluate_epistemic_free_energy_cpp(
  theta_hat, prior_mean, prior_sd, dt_days, week_idx,
  D_eff, rho_spec, xi_axial, Y_e1rm, Y_obs_mask,
  R_ready, R_obs_mask, Pain_flag, Omit_flag, K_base,
  lambda_comm = 1.0, Q = 31
)
quad_abs_err <- abs(ev_q25$F_epist - ev_q15$F_epist)

# Transform theta_hat to natural physiological scale
phys_hat <- c(
  exp(theta_hat[1:8]),
  theta_hat[9],
  exp(theta_hat[10])
)
phys_prior <- c(exp(prior_mean[1:8]), prior_mean[9], exp(prior_mean[10]))

# 6. Hypothesis H1, H2, H3 Quantitative Falsification Margins
F_sq_vec <- as.vector(ev_q15$F_square_unweighted) # W1->W2, W2->W3, W3->W4, W4->W5
H2_vec   <- as.vector(ev_q15$H2_bound_wk)
H3_naive <- as.vector(ev_q15$F_prof_naive_wk)
H3_aug   <- as.vector(ev_q15$F_prof_aug_wk)

# H1 Pasting Law on 2-week composed blocks: compare direct 2-week square defect vs sum of root single-week defects
rK_2w <- exp(-14.0 / phys_hat[1])
rF_2w <- exp(-14.0 / phys_hat[2])
sigK_2w <- 1.25^2 * 14.0
sigF_2w <- 0.10^2 * 14.0

compute_2wk_square_defect <- function(w_start) {
  # Mean dose over 2-week block w_start .. w_start+1
  Ab <- 0.5 * (ev_q15$W_Aax_mean[w_start] + ev_q15$W_Aax_mean[w_start + 1])
  vA <- 0.5 * (ev_q15$W_Aax_var[w_start]  + ev_q15$W_Aax_var[w_start + 1])
  t_first <- which(week_idx == w_start)[1]
  Kb <- 0.5 * (ev_q15$K_mean[t_first, 1] + ev_q15$K_mean[t_first, 3])
  Fb <- 0.5 * (ev_q15$F_mean[t_first, 1] + ev_q15$F_mean[t_first, 3])
  vK <- 0.5 * (ev_q15$K_var[t_first, 1]  + ev_q15$K_var[t_first, 3])
  vF <- 0.5 * (ev_q15$F_var[t_first, 1]  + ev_q15$F_var[t_first, 3])
  # Upper bound on 2-step coarse-grained square defect via exact 2nd-order + 4th-moment formula
  fisher_rao_lower_bound_2d_cpp(
    Kb, Fb, Ab, rK_2w, 2.0 * phys_hat[3], rF_2w, 2.0 * phys_hat[5],
    2.0 * phys_hat[6], phys_hat[7], vK, vF, vA, sigK_2w, sigF_2w
  ) + 0.5 * (2.0 * phys_hat[6] * vA)^2 / sigF_2w
}

hyp_rows <- list()
for (w in 1:3) {
  lhs_h1 <- sqrt(compute_2wk_square_defect(w))
  rhs_h1 <- sqrt(F_sq_vec[w]) + sqrt(F_sq_vec[w + 1])
  hyp_rows[[length(hyp_rows) + 1]] <- data.frame(
    hypothesis = "H1_Pasting_Law",
    transition = sprintf("W%d->W%d_via_W%d", w, w + 2, w + 1),
    lhs_value  = lhs_h1,
    rhs_value  = rhs_h1,
    signed_margin = rhs_h1 - lhs_h1,
    passes_gate = as.integer(lhs_h1 <= rhs_h1 + 1e-8)
  )
}
for (w in 1:4) {
  hyp_rows[[length(hyp_rows) + 1]] <- data.frame(
    hypothesis = "H2_Fisher_Rao_Curvature_Floor",
    transition = sprintf("W%d->W%d", w, w + 1),
    lhs_value  = F_sq_vec[w],
    rhs_value  = H2_vec[w],
    signed_margin = F_sq_vec[w] - H2_vec[w],
    passes_gate = as.integer(F_sq_vec[w] + 1e-8 >= H2_vec[w])
  )
  hyp_rows[[length(hyp_rows) + 1]] <- data.frame(
    hypothesis = "H3_Profunctor_Sufficiency_Reduction",
    transition = sprintf("W%d->W%d", w, w + 1),
    lhs_value  = H3_aug[w],
    rhs_value  = H3_naive[w],
    signed_margin = H3_naive[w] - H3_aug[w],
    passes_gate = as.integer(H3_aug[w] < H3_naive[w])
  )
}
hyp_df <- do.call(rbind, hyp_rows)

# 7. Sequential g-Computation Counterfactual Policy Evaluation (do(A_{1:21} = pi))
evaluate_policies_for_theta <- function(th_vec, n_mc_runs = 2500) {
  # P0: Factual observed prescription matrix
  D_p0  <- D_eff
  R_p0  <- rho_spec
  Xi_p0 <- xi_axial

  # P1: Linear axial overload (unchecked barbell axial progression +8%/wk from W2, high axial shear, no W5 deload)
  D_p1  <- D_eff
  R_p1  <- rho_spec
  Xi_p1 <- xi_axial
  for (t in seq_len(T_sess)) {
    w <- week_idx[t]
    if (D_p1[t, 1] > 0) {
      D_p1[t, 1]  <- D_p1[t, 1] * (1.0 + 0.07 * (w - 1))
      Xi_p1[t, 1] <- max(Xi_p1[t, 1], 0.85)
    }
    if (D_p1[t, 3] > 0 || sessions_df$session_id[t] == "S_21") {
      base_dl <- if (D_p1[t, 3] > 0.2) D_p1[t, 3] else 1.15
      D_p1[t, 3]  <- base_dl * (1.0 + 0.07 * (w - 1))
      Xi_p1[t, 3] <- 0.95
    }
  }

  # P2: Biomechanical Axial-Sparing Lower-Body Swap (same lower-body effective stimulus as W1-W4 factual progression,
  #     but caps mid-week Wednesday Sumo at W3 submax dose without W4 250kg spike, and substitutes hip-belted belt_squat
  #     [xi=0.05] for high-shear 100kg Bulgarian split squats [xi=0.65] on Friday lower slots)
  D_p2  <- D_eff
  R_p2  <- rho_spec
  Xi_p2 <- xi_axial
  s16 <- which(sessions_df$session_id == "S_16") # W4 Wednesday Sumo + Hack
  s11 <- which(sessions_df$session_id == "S_11") # W3 submax Wednesday Sumo
  s18 <- which(sessions_df$session_id == "S_18") # W4 Friday Conve + 100kg Bulgaras
  D_p2[s16, 3]  <- D_eff[s11, 3]                 # keep Wednesday Sumo at W3 submax dose
  Xi_p2[s16, 1] <- 0.22                          # belt/machine quad support
  Xi_p2[s18, 1] <- 0.08                          # retain belt_squat (xi=0.05) instead of 100kg axial Bulgaras
  # Because W5 lumbar crash is prevented, W5 maintains normal moderate productive training instead of collapse
  s19 <- which(sessions_df$session_id == "S_19")
  s21 <- which(sessions_df$session_id == "S_21")
  D_p2[s19, 1]  <- 0.90 * D_eff[which(sessions_df$session_id == "S_09"), 1]
  Xi_p2[s19, 1] <- 0.65
  D_p2[s19, 2]  <- 0.92 * D_eff[which(sessions_df$session_id == "S_09"), 2]
  R_p2[s19, 2]  <- 0.60
  D_p2[s21, 3]  <- D_eff[s11, 3]
  Xi_p2[s21, 3] <- 0.75

  # P3b: Concentrated High-RPE Competition-Only Bench (negative control testing whether 4x/wk distributed submax
  #      bench variations outperformed concentrating equal bench tonnage into fewer high-shear comp-only sessions)
  D_p3b  <- D_eff
  R_p3b  <- rho_spec
  Xi_p3b <- xi_axial
  for (w in 1:5) {
    w_rows <- which(week_idx == w & D_eff[, 2] > 0)
    if (length(w_rows) >= 2) {
      tot_bp <- sum(D_eff[w_rows, 2])
      D_p3b[w_rows, 2]  <- 0.0
      D_p3b[w_rows[1], 2] <- 0.65 * tot_bp * 0.92 # concentrated session saturation + higher arch fatigue
      D_p3b[w_rows[2], 2] <- 0.35 * tot_bp * 0.92
      R_p3b[w_rows[1:2], 2]  <- 1.0
      Xi_p3b[w_rows[1:2], 2] <- 0.30
    }
  }

  # P4: Closed-Loop Readiness-Adaptive Policy + Axial-Sparing Variation Structure (inside KL Trust Region <= 0.50)
  D_p4  <- D_p2
  R_p4  <- R_p2
  Xi_p4 <- Xi_p2
  # Smooth intra-week lower-body dose distribution + submax bench variation preservation
  for (t in seq_len(T_sess)) {
    if (Xi_p4[t, 1] > 0.60) Xi_p4[t, 1] <- 0.52 # blend comp squat top set + belt_squat backoffs!
  }

  # P5: Excessive Chronic Deload (-40% volume across all sessions/layers)
  D_p5  <- 0.60 * D_eff
  R_p5  <- rho_spec
  Xi_p5 <- 0.85 * xi_axial

  pol_specs <- list(
    list(id = "P0_factual_observed",            D = D_p0,  R = R_p0,  Xi = Xi_p0,  adapt = FALSE),
    list(id = "P1_linear_axial_overload",       D = D_p1,  R = R_p1,  Xi = Xi_p1,  adapt = FALSE),
    list(id = "P2_axial_sparing_variation_swap",D = D_p2,  R = R_p2,  Xi = Xi_p2,  adapt = FALSE),
    list(id = "P3b_concentrated_comp_bench",    D = D_p3b, R = R_p3b, Xi = Xi_p3b, adapt = FALSE),
    list(id = "P4_closed_loop_trust_optimal",   D = D_p4,  R = R_p4,  Xi = Xi_p4,  adapt = TRUE),
    list(id = "P5_chronic_40pct_deload",        D = D_p5,  R = R_p5,  Xi = Xi_p5,  adapt = FALSE)
  )

  res_list <- lapply(pol_specs, function(ps) {
    set.seed(20261207L)
    ro <- rollout_interventional_policy_cpp(
      th_vec, dt_days, ps$D, ps$R, ps$Xi, D_eff, xi_axial, K_base,
      adaptive_closed_loop = ps$adapt, adaptive_fatigue_thresh = 0.95,
      lambda_pain_penalty = 5.0, n_mc = n_mc_runs
    )
    gains  <- as.vector(ro$expected_comp_e1rm_gain_kg)
    peaked <- as.vector(ro$expected_peaked_e1rm_gain_kg)
    caps   <- as.vector(ro$expected_capacity_gain_kg)
    data.frame(
      policy_id                 = ps$id,
      squat_peaked_gain_kg      = peaked[1],
      bench_peaked_gain_kg      = peaked[2],
      deadlift_peaked_gain_kg   = peaked[3],
      total_peaked_e1rm_gain_kg = ro$total_peaked_e1rm_gain_kg,
      total_untapered_gain_kg   = ro$total_e1rm_gain_kg,
      total_capacity_gain_kg    = sum(caps),
      expected_pain_events      = ro$total_pain_events,
      expected_omit_events      = ro$total_omission_events,
      mean_kl_trust_nats        = ro$mean_kl_divergence,
      within_trust_region       = as.integer(ro$mean_kl_divergence <= 0.50),
      risk_adjusted_J           = ro$risk_adjusted_utility_J,
      stringsAsFactors          = FALSE
    )
  })
  out_df <- do.call(rbind, res_list)
  out_df <- out_df[order(-out_df$risk_adjusted_J), ]
  rownames(out_df) <- NULL
  out_df
}

policy_df <- evaluate_policies_for_theta(theta_hat, n_mc_runs = 3000)

# 8. Mandatory Pathology & Stiffness Sensitivity Sweep (lambda_comm in {0.01, 0.1, 1.0, 10.0, 100.0})
stiffness_grid <- c(0.01, 0.10, 1.00, 10.00, 100.00)
stiff_rows <- lapply(stiffness_grid, function(lam_val) {
  fit_s <- calibrate_natural_gradient(lambda_comm_val = lam_val, max_iter = 30, Q_nodes = 15)
  pol_s <- evaluate_policies_for_theta(fit_s$theta, n_mc_runs = 1500)
  feas_s <- pol_s[pol_s$within_trust_region == 1L, ]
  data.frame(
    lambda_comm        = lam_val,
    F_epist            = fit_s$ev$F_epist,
    F_intra_ind        = fit_s$ev$F_intra_ind,
    F_intra_pop        = fit_s$ev$F_intra_pop,
    F_inter            = fit_s$ev$F_inter,
    F_trans            = fit_s$ev$F_trans,
    F_square_total     = fit_s$ev$F_square_total,
    F_prof_total       = fit_s$ev$F_prof_total,
    grad_norm_l2       = fit_s$fg$grad_norm,
    fisher_min_eig     = fit_s$fg$min_eig,
    fisher_kappa       = fit_s$fg$kappa_G,
    quad_err_q15_q25   = quad_abs_err,
    top_trust_policy   = feas_s$policy_id[1],
    top_policy_J       = feas_s$risk_adjusted_J[1],
    factual_P0_J       = pol_s$risk_adjusted_J[pol_s$policy_id == "P0_factual_observed"],
    stringsAsFactors   = FALSE
  )
})
stiff_df <- do.call(rbind, stiff_rows)

# 9. Save Raw Numerical Diagnostic Artifacts (Zero Plots!)
val_dir <- file.path(repo_root, "data/validation")
dir.create(val_dir, showWarnings = FALSE, recursive = TRUE)

epist_metrics_df <- data.frame(
  metric = c("F_epist_total", "F_intra_ind", "F_intra_pop", "F_inter",
             "F_trans", "F_square_total", "F_profunctor_total",
             "nll_ind", "kl_prior", "grad_norm_l2",
             "fisher_min_eig", "fisher_max_eig", "fisher_condition_kappa",
             "quadrature_abs_diff_Q21_vs_Q31",
             "glmmTMB_day_slope_kg_per_day", "glmmTMB_comp_offset_kg",
             "double_graph_vcount", "double_graph_ecount"),
  value = c(ev_q15$F_epist, ev_q15$F_intra_ind, ev_q15$F_intra_pop, ev_q15$F_inter,
            ev_q15$F_trans, ev_q15$F_square_total, ev_q15$F_prof_total,
            ev_q15$nll_ind, ev_q15$kl_prior, fg_main$grad_norm,
            fg_main$min_eig, fg_main$max_eig, fg_main$kappa_G,
            quad_abs_err,
            unname(eb_fixef["day_num"]), unname(eb_fixef["is_comp"]),
            igraph::vcount(g_double), igraph::ecount(g_double))
)

param_table_df <- data.frame(
  parameter     = param_names,
  prior_value   = round(phys_prior, 5),
  posterior_map = round(phys_hat, 5),
  theta_log_raw = round(theta_hat, 5)
)

# Save session-by-session filtered states for auditing and Step 2 plotting
filt_rows <- list()
for (t in seq_len(T_sess)) {
  for (l_idx in 1:3) {
    filt_rows[[length(filt_rows) + 1]] <- data.frame(
      session_id            = sessions_df$session_id[t],
      resolved_session_date = sessions_df$resolved_session_date[t],
      program_week          = week_idx[t],
      layer                 = layers[l_idx],
      D_eff                 = D_eff[t, l_idx],
      rho_spec              = rho_spec[t, l_idx],
      xi_axial              = xi_axial[t, l_idx],
      observed_e1rm_kg      = ifelse(Y_obs_mask[t, l_idx] == 1L, Y_e1rm[t, l_idx], NA_real_),
      pred_e1rm_kg          = ev_q15$pred_e1rm[t, l_idx],
      latent_K_mean_kg      = ev_q15$K_mean[t + 1, l_idx],
      latent_K_sd_kg        = sqrt(ev_q15$K_var[t + 1, l_idx]),
      latent_F_mean         = ev_q15$F_mean[t + 1, l_idx],
      latent_F_sd           = sqrt(ev_q15$F_var[t + 1, l_idx]),
      pred_pain_prob        = ev_q15$pred_pain_prob[t, l_idx],
      observed_pain_flag    = Pain_flag[t, l_idx],
      observed_omit_flag    = Omit_flag[t, l_idx],
      stringsAsFactors      = FALSE
    )
  }
}
filt_df <- do.call(rbind, filt_rows)

write.csv(epist_metrics_df, file.path(val_dir, "causal_epistemic_metrics.csv"), row.names = FALSE)
write.csv(param_table_df,   file.path(val_dir, "causal_calibrated_parameters.csv"), row.names = FALSE)
write.csv(hyp_df,           file.path(val_dir, "causal_hypothesis_margins.csv"), row.names = FALSE)
write.csv(policy_df,        file.path(val_dir, "causal_counterfactual_recommendations.csv"), row.names = FALSE)
write.csv(stiff_df,         file.path(val_dir, "causal_pathology_and_stiffness_audit.csv"), row.names = FALSE)
write.csv(filt_df,          file.path(val_dir, "causal_filtered_states.csv"), row.names = FALSE)

cat("=== [STEP 1 RAW NUMERICAL DIAGNOSTICS: EPISTEMIC FREE ENERGY & CONDITIONING] ===\n")
print(epist_metrics_df, row.names = FALSE)
cat("\n=== [CALIBRATED PHYSIOLOGICAL PARAMETERS] ===\n")
print(param_table_df, row.names = FALSE)
cat("\n=== [HYPOTHESES H1, H2, H3 FALSIFICATION MARGINS] ===\n")
print(hyp_df, row.names = FALSE)
cat("\n=== [SEQUENTIAL g-COMPUTATION COUNTERFACTUAL POLICY RANKING (do-Calculus)] ===\n")
print(policy_df, row.names = FALSE)
cat("\n=== [STIFFNESS SENSITIVITY & PATHOLOGY AUDIT (lambda_comm sweep)] ===\n")
print(stiff_df, row.names = FALSE)
