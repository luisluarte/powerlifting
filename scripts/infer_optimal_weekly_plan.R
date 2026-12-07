#!/usr/bin/env Rscript
# Step 1 of Anti-Sycophancy Workflow: STRICTLY PLOT-FREE Weekly Plan Inference & Barbell Decoding
# Infers optimal weekly powerlifting plans from the calibrated Causal Multiplex Graph K(BorelStoch)
# via Receding-Horizon Expected Free Energy minimization + Top-Down Decoder Lens psi_{ww}^(pop->ind).

suppressPackageStartupMessages({
  library(DBI)
  library(RSQLite)
  library(Rcpp)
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

Rcpp::sourceCpp(file.path(repo_root, "src/epistemic_causal_kernels.cpp"))

val_dir <- file.path(repo_root, "data/validation")
db_path <- file.path(repo_root, "data/powerlifting.sqlite")

param_df <- read.csv(file.path(val_dir, "causal_calibrated_parameters.csv"), stringsAsFactors = FALSE)
filt_df  <- read.csv(file.path(val_dir, "causal_filtered_states.csv"), stringsAsFactors = FALSE)
theta_hat <- as.numeric(param_df$theta_log_raw)

layers <- c("squat", "bench", "deadlift")
K_base <- c(236.0, 169.0, 312.0)
names(K_base) <- layers

# 1. Empirical Habit Control Vector u_hab (18D across 9 active Mon-Fri microcycle slots)
# Active slots:
# 1:(Mon,SQ), 2:(Mon,BP), 3:(Tue,BP), 4:(Tue,DL_pull), 5:(Wed,DL),
# 6:(Wed,SQ), 7:(Thu,BP), 8:(Fri,DL), 9:(Fri,SQ)
slot_names <- c("Mon_SQ", "Mon_BP", "Tue_BP", "Tue_DL_pull", "Wed_DL",
                "Wed_SQ", "Thu_BP", "Fri_DL", "Fri_SQ")
slot_day_idx <- c(1L, 1L, 2L, 2L, 3L, 3L, 4L, 5L, 5L)
slot_lay_idx <- c(1L, 2L, 2L, 3L, 3L, 1L, 2L, 3L, 1L)
day_labels   <- c("Mon", "Tue", "Wed", "Thu", "Fri")

# Calibrated directly to discrete 3-6 set slot doses across productive Weeks 1-4
u_hab_D  <- c(0.48, 0.88, 0.85, 0.14, 0.34, 0.56, 0.64, 0.52, 0.48)
u_hab_xi <- c(0.88, 0.22, 0.14, 0.20, 0.80, 0.24, 0.14, 0.92, 0.15)
u_hab_mean <- c(u_hab_D, u_hab_xi)
u_hab_sd   <- c(0.16, 0.20, 0.18, 0.06, 0.14, 0.16, 0.16, 0.16, 0.15,
                0.26, 0.09, 0.07, 0.14, 0.26, 0.12, 0.07, 0.20, 0.20)

u_low  <- c(0.18, 0.30, 0.28, 0.05, 0.08, 0.22, 0.22, 0.18, 0.18,
            0.22, 0.05, 0.05, 0.05, 0.35, 0.08, 0.05, 0.45, 0.04)
u_high <- c(0.82, 1.32, 1.25, 0.26, 0.62, 0.92, 1.00, 0.84, 0.78,
            1.00, 0.25, 0.22, 0.60, 0.85, 0.40, 0.20, 1.00, 0.65)

# 2. Biomechanical Lexicon & Top-Down Barbell Decoder Lens psi_{ww}^(pop->ind)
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
  belt_squat                     = 0.05,
  feet_up_bench_press            = 0.05,
  standing_leg_curl              = 0.05,
  leg_extension_bilateral        = 0.00,
  leg_extension_unilateral       = 0.00,
  lateral_raise                  = 0.00,
  face_pull                      = 0.00,
  biceps_curl                    = 0.00,
  lu_raise                       = 0.00
)

role_map <- c(
  competition_squat              = 1.00,
  competition_deadlift           = 1.00,
  sumo_deadlift                  = 0.90,
  barbell_row                    = 0.50 * 0.35, # secondary transfer to DL
  bulgarian_split_squat          = 0.50,
  unilateral_back_extension      = 0.50,
  hack_squat                     = 0.50,
  competition_bench_press        = 1.00,
  two_count_pause_bench_press    = 0.90,
  medium_grip_bench_press        = 0.90,
  close_grip_bench_press         = 0.90,
  incline_dumbbell_press         = 0.50,
  close_grip_larsen_bench_press  = 0.90,
  cable_row                      = 0.50,
  pull_up                        = 0.50,
  lat_pulldown_neutral           = 0.50,
  belt_squat                     = 0.50,
  feet_up_bench_press            = 0.90,
  standing_leg_curl              = 0.22,
  leg_extension_bilateral        = 0.22,
  leg_extension_unilateral       = 0.22,
  lateral_raise                  = 0.22,
  face_pull                      = 0.22,
  biceps_curl                    = 0.22,
  lu_raise                       = 0.05
)

round_plate <- function(w, step = 2.5) {
  pmax(step, step * round(w / step))
}

inv_epley_weight <- function(avail_e1rm, gamma_ratio, reps, rpe, step = 2.5) {
  raw_w <- (avail_e1rm * gamma_ratio) / (1.0 + (reps + (10.0 - rpe)) / 30.0)
  round_plate(raw_w, step)
}

single_set_dose <- function(mv_id, lay_idx, weight_kg, reps, rpe, transfer_mult = 1.0) {
  rpe_fac <- 1.0 / (1.0 + exp(-(rpe - 7.0)))
  rw <- role_map[[mv_id]] * transfer_mult
  rw * (weight_kg * reps / (20.0 * K_base[lay_idx])) * (0.55 + 0.45 * rpe_fac)
}

# Synthesize discrete Mon-Fri exercises & 2.5kg loads from optimal u_opt and daily available e1RM
decode_weekly_plan_barbell <- function(regime_id, u_opt, ev_opt, b_F_init) {
  D_mat  <- ev_opt$D_w0
  xi_mat <- ev_opt$xi_w0
  Y_day  <- ev_opt$week1_Y_avail_day
  P_day  <- ev_opt$week1_pain_prob_day
  lum_elevated <- (0.5 * (b_F_init[1] + b_F_init[3])) > 0.80
  sh_elevated  <- b_F_init[2] > 0.80

  rows <- list()
  add_rx <- function(d_idx, lay_idx, slot_id, mv_id, sets, reps, wt_kg, unit, rpe, rationale, transfer_mult = 1.0) {
    s_dose <- if (wt_kg > 0) sets * single_set_dose(mv_id, lay_idx, wt_kg, reps, rpe, transfer_mult) else 0.0
    rows[[length(rows) + 1]] <<- data.frame(
      regime_id             = regime_id,
      day_index             = d_idx,
      day_label             = day_labels[d_idx],
      slot_id               = slot_id,
      layer                 = layers[lay_idx],
      canonical_movement_id = mv_id,
      sets                  = as.integer(sets),
      reps                  = as.integer(reps),
      target_weight_kg      = wt_kg,
      weight_unit           = unit,
      target_rpe            = rpe,
      xi_axial              = xi_map[[mv_id]],
      decoded_dose          = s_dose,
      day_layer_pain_prob   = round(P_day[d_idx, lay_idx], 4),
      causal_rationale      = rationale,
      stringsAsFactors      = FALSE
    )
  }

  # Helper to choose integer backoff sets matching target slot dose closely
  fit_sets <- function(rem_dose, unit_dose, min_s = 1L, max_s = 6L) {
    if (unit_dose <= 1e-6) return(min_s)
    as.integer(max(min_s, min(max_s, round(rem_dose / unit_dose))))
  }

  # --- Slot 1: Monday Squat (d=1, l=1) ---
  d_t <- D_mat[1, 1]; xi_t <- xi_mat[1, 1]; y_sq <- Y_day[1, 1]
  if (!lum_elevated && xi_t >= 0.60) {
    w_top <- inv_epley_weight(y_sq, 1.00, 5, 7.5, 2.5)
    d_top <- single_set_dose("competition_squat", 1, w_top, 5, 7.5)
    w_bo  <- round_plate(0.88 * w_top, 2.5)
    u_bo  <- single_set_dose("competition_squat", 1, w_bo, 5, 6.0)
    n_bo  <- fit_sets(d_t - d_top, u_bo, 2L, 6L)
    add_rx(1, 1, "Mon_SQ", "competition_squat", 1, 5, w_top, "kg", 7.5,
           "Primary top set calibrated to filtered Monday Squat readiness")
    add_rx(1, 1, "Mon_SQ", "competition_squat", n_bo, 5, w_bo, "kg", 6.0,
           "Submaximal @6 competition backoffs preserving specificity without RPE spike")
  } else {
    w_top <- inv_epley_weight(y_sq, 0.95, 5, 6.0, 2.5)
    d_top <- single_set_dose("competition_squat", 1, w_top, 5, 6.0)
    w_bs  <- inv_epley_weight(y_sq, 0.74, 10, 7.0, 2.5)
    u_bs  <- single_set_dose("belt_squat", 1, w_bs, 10, 7.0)
    n_bs  <- fit_sets(d_t - d_top, u_bs, 2L, 6L)
    add_rx(1, 1, "Mon_SQ", "competition_squat", 1, 5, w_top, "kg", 6.0,
           "Capped @6.0 technical exposure under elevated axial/lumbar fatigue belief")
    add_rx(1, 1, "Mon_SQ", "belt_squat", n_bs, 10, w_bs, "kg", 7.0,
           "Hip-belted volume substitution (xi=0.05) eliminating spinal shear while preserving quad stimulus")
  }

  # --- Slot 2: Monday Bench (d=1, l=2) ---
  d_t <- D_mat[1, 2]; xi_t <- xi_mat[1, 2]; y_bp <- Y_day[1, 2]
  if (!lum_elevated && !sh_elevated && xi_t >= 0.14) {
    w_top <- inv_epley_weight(y_bp, 1.00, 5, 7.5, 2.5)
    d_top <- single_set_dose("competition_bench_press", 2, w_top, 5, 7.5)
    w_bo  <- round_plate(0.87 * w_top, 2.5)
    u_bo  <- single_set_dose("competition_bench_press", 2, w_bo, 5, 6.0)
    w_cg  <- inv_epley_weight(y_bp, 0.80, 8, 6.5, 2.5)
    u_cg  <- single_set_dose("close_grip_bench_press", 2, w_cg, 8, 6.5)
    n_cg  <- 3L
    n_bo  <- fit_sets(d_t - d_top - n_cg * u_cg, u_bo, 2L, 6L)
    add_rx(1, 2, "Mon_BP", "competition_bench_press", 1, 5, w_top, "kg", 7.5,
           "Primary competition bench top set within submaximal @7.5 cap")
    add_rx(1, 2, "Mon_BP", "competition_bench_press", n_bo, 5, w_bo, "kg", 6.0,
           "Distributed @6 competition bench volume")
    add_rx(1, 2, "Mon_BP", "close_grip_bench_press", n_cg, 8, w_cg, "kg", 6.5,
           "Triceps/lockout variation reducing pectoral peak strain")
  } else if (lum_elevated) {
    w_fu <- inv_epley_weight(y_bp, 0.85, 5, 6.5, 2.5)
    u_fu <- single_set_dose("feet_up_bench_press", 2, w_fu, 5, 6.5)
    n_fu <- fit_sets(0.58 * d_t, u_fu, 2L, 6L)
    w_lr <- inv_epley_weight(y_bp, 0.78, 8, 6.5, 2.5)
    u_lr <- single_set_dose("close_grip_larsen_bench_press", 2, w_lr, 8, 6.5)
    n_lr <- fit_sets(d_t - n_fu * u_fu, u_lr, 2L, 5L)
    add_rx(1, 2, "Mon_BP", "feet_up_bench_press", n_fu, 5, w_fu, "kg", 6.5,
           "Unarched feet-up bench (xi=0.05) eliminating lumbar extension compression")
    add_rx(1, 2, "Mon_BP", "close_grip_larsen_bench_press", n_lr, 8, w_lr, "kg", 6.5,
           "Leg-drive-free Larsen press maintaining horizontal push stimulus")
  } else {
    add_rx(1, 2, "Mon_BP", "lu_raise", 2, 15, 0.0, "none", 6.0,
           "Scapulohumeral mobility primer (resolved W1 shoulder pain in historical graph)")
    w_mg <- inv_epley_weight(y_bp, 0.90, 5, 6.0, 2.5)
    u_mg <- single_set_dose("medium_grip_bench_press", 2, w_mg, 5, 6.0)
    n_mg <- fit_sets(0.58 * d_t, u_mg, 2L, 6L)
    w_lr <- inv_epley_weight(y_bp, 0.78, 8, 6.5, 2.5)
    u_lr <- single_set_dose("close_grip_larsen_bench_press", 2, w_lr, 8, 6.5)
    n_lr <- fit_sets(d_t - n_mg * u_mg, u_lr, 2L, 5L)
    add_rx(1, 2, "Mon_BP", "medium_grip_bench_press", n_mg, 5, w_mg, "kg", 6.0,
           "Narrower grip @6 reducing anterior shoulder torque under acute shoulder soreness")
    add_rx(1, 2, "Mon_BP", "close_grip_larsen_bench_press", n_lr, 8, w_lr, "kg", 6.5,
           "Submaximal close-grip volume preserving pressing adaptation")
  }

  # --- Slot 3 & 4: Tuesday Bench + Upper-Back Pull Transfer (d=2, l=2 & l=3) ---
  d_bp2 <- D_mat[2, 2]; y_bp2 <- Y_day[2, 2]
  w_mg  <- inv_epley_weight(y_bp2, 0.91, 5, 6.5, 2.5)
  u_mg  <- single_set_dose("medium_grip_bench_press", 2, w_mg, 5, 6.5)
  w_lar <- inv_epley_weight(y_bp2, 0.78, 8, 7.0, 2.5)
  u_lar <- single_set_dose("close_grip_larsen_bench_press", 2, w_lar, 8, 7.0)
  u_pu  <- single_set_dose("pull_up", 2, 96.0, 10, 8.0)
  w_cr  <- 77.5
  u_cr_bp <- single_set_dose("cable_row", 2, w_cr, 10, 8.5)
  n_pu  <- 3L
  n_cr  <- 3L
  rem_bp2 <- max(0.15, d_bp2 - n_pu * u_pu)
  n_mg  <- fit_sets(0.58 * rem_bp2, u_mg, 2L, 6L)
  n_lar <- fit_sets(rem_bp2 - n_mg * u_mg, u_lar, 1L, 5L)

  add_rx(2, 2, "Tue_BP", "medium_grip_bench_press", n_mg, 5, w_mg, "kg", 6.5,
         "Slot-2 distributed submaximal variation (4x/wk frequency structure)")
  add_rx(2, 2, "Tue_BP", "close_grip_larsen_bench_press", n_lar, 8, w_lar, "kg", 7.0,
         "Low-shear hypertrophy press (xi=0.08)")
  add_rx(2, 2, "Tue_BP", "pull_up", n_pu, 10, 96.0, "bw", 8.0,
         "Vertical pull antagonism supporting shoulder stability")

  # Tuesday DL secondary transfer (cable_row vs barbell_row based on inferred xi_mat[2, 3])
  d_dl2 <- D_mat[2, 3]
  if (!lum_elevated && xi_mat[2, 3] >= 0.45) {
    u_br <- single_set_dose("barbell_row", 3, 90.0, 10, 8.5, 1.0)
    n_br <- fit_sets(d_dl2, u_br, 2L, 5L)
    add_rx(2, 3, "Tue_DL_pull", "barbell_row", n_br, 10, 90.0, "kg", 8.5,
           "Free-weight hinge row when lumbar axial tolerance is high", transfer_mult = 1.0)
  } else {
    u_cr_dl <- single_set_dose("cable_row", 3, w_cr, 10, 8.5, 0.55)
    n_cr_dl <- fit_sets(d_dl2, u_cr_dl, 2L, 6L)
    add_rx(2, 3, "Tue_DL_pull", "cable_row", n_cr_dl, 10, w_cr, "kg", 8.5,
           "Seated cable row (xi=0.10) providing upper-back transfer without lumbar shear", transfer_mult = 0.55)
  }

  # --- Slot 5: Wednesday Deadlift Secondary (d=3, l=3) ---
  d_dl3 <- D_mat[3, 3]; xi_dl3 <- xi_mat[3, 3]; y_dl3 <- Y_day[3, 3]
  if (!lum_elevated && xi_dl3 >= 0.55 && d_dl3 >= 0.18) {
    w_sumo <- inv_epley_weight(y_dl3, 0.88, 5, 6.0, 2.5)
    u_sumo <- single_set_dose("sumo_deadlift", 3, w_sumo, 5, 6.0)
    n_sumo <- fit_sets(d_dl3, u_sumo, 2L, 5L)
    add_rx(3, 3, "Wed_DL", "sumo_deadlift", n_sumo, 5, w_sumo, "kg", 6.0,
           "Strictly submaximal @6 beltless Sumo technique slot (avoids W4 heavy single axial spike)")
  } else {
    u_be <- single_set_dose("unilateral_back_extension", 3, 96.0, 12, 8.0)
    n_be <- fit_sets(d_dl3, u_be, 2L, 5L)
    add_rx(3, 3, "Wed_DL", "unilateral_back_extension", n_be, 12, 96.0, "bw", 8.0,
           "Substitutes unloaded unilateral hip-extension for mid-week barbell pull to clear lumbar fatigue")
  }

  # --- Slot 6: Wednesday Squat / Quad Secondary (d=3, l=1) ---
  d_sq3 <- D_mat[3, 1]; y_sq3 <- Y_day[3, 1]
  w_hk  <- inv_epley_weight(y_sq3, 0.62, 10, 7.0, 2.5)
  u_hk  <- single_set_dose("hack_squat", 1, w_hk, 10, 7.0)
  u_leu <- single_set_dose("leg_extension_unilateral", 1, 30.0, 10, 8.0)
  u_leb <- single_set_dose("leg_extension_bilateral", 1, 95.0, 11, 9.5)
  n_hk  <- fit_sets(d_sq3 - 3 * u_leu - 3 * u_leb, u_hk, 2L, 6L)
  add_rx(3, 1, "Wed_SQ", "hack_squat", n_hk, 10, w_hk, "kg", 7.0,
         "Back-supported Hack Squat (xi=0.40) driving quad hypertrophy at reduced spinal shear")
  add_rx(3, 1, "Wed_SQ", "leg_extension_unilateral", 3, 10, 30.0, "kg", 8.0,
         "Zero-axial unilateral quad volume (xi=0.00)")
  add_rx(3, 1, "Wed_SQ", "leg_extension_bilateral", 3, 11, 95.0, "kg", 9.5,
         "Zero-axial bilateral quad finisher (xi=0.00)")

  # --- Slot 7: Thursday Bench Paused + Upper Accessory (d=4, l=2) ---
  d_bp4 <- D_mat[4, 2]; y_bp4 <- Y_day[4, 2]
  rpe_2ct <- if (sh_elevated || P_day[4, 2] > 0.22) 6.0 else 7.0
  w_2ct <- inv_epley_weight(y_bp4, 0.92, 4, rpe_2ct, 2.5)
  u_2ct <- single_set_dose("two_count_pause_bench_press", 2, w_2ct, 4, rpe_2ct)
  w_inc <- if (sh_elevated || P_day[4, 2] > 0.22) 30.0 else 35.0
  u_inc <- single_set_dose("incline_dumbbell_press", 2, w_inc, 10, 8.0)
  u_lpd <- single_set_dose("lat_pulldown_neutral", 2, 80.0, 10, 8.5)
  u_lat <- single_set_dose("lateral_raise", 2, 12.5, 10, 9.0)
  n_2ct <- fit_sets(d_bp4 - 3 * u_inc - 2 * u_lpd - 3 * u_lat, u_2ct, 2L, 6L)
  add_rx(4, 2, "Thu_BP", "two_count_pause_bench_press", n_2ct, 4, w_2ct, "kg", rpe_2ct,
         "2-count paused specificity reinforcing chest control at controlled peak load")
  add_rx(4, 2, "Thu_BP", "incline_dumbbell_press", 3, 10, w_inc, "kg_per_hand", 8.0,
         "Upper-pec accessory (xi=0.12)")
  add_rx(4, 2, "Thu_BP", "lat_pulldown_neutral", 2, 10, 80.0, "kg", 8.5,
         "Neutral-grip lats recovery support")
  add_rx(4, 2, "Thu_BP", "lateral_raise", 3, 10, 12.5, "kg_per_hand", 9.0,
         "Zero-axial medial deltoid isolation")

  # --- Slot 8: Friday Primary Deadlift (d=5, l=3) ---
  d_dl5 <- D_mat[5, 3]; xi_dl5 <- xi_mat[5, 3]; y_dl5 <- Y_day[5, 3]
  rpe_dl_top <- if (!lum_elevated && xi_dl5 >= 0.80 && P_day[5, 3] < 0.22) 7.0 else 6.0
  w_dl_top <- inv_epley_weight(y_dl5, 1.00, 5, rpe_dl_top, 2.5)
  d_dl_top <- single_set_dose("competition_deadlift", 3, w_dl_top, 5, rpe_dl_top)
  w_dl_bo  <- round_plate(0.88 * w_dl_top, 2.5)
  u_dl_bo  <- single_set_dose("competition_deadlift", 3, w_dl_bo, 5, 6.0)
  u_slc    <- single_set_dose("standing_leg_curl", 3, 25.0, 12, 8.5)
  n_dl_bo  <- fit_sets(d_dl5 - d_dl_top - 3 * u_slc, u_dl_bo, 1L, 5L)
  add_rx(5, 3, "Fri_DL", "competition_deadlift", 1, 5, w_dl_top, "kg", rpe_dl_top,
         "Primary conventional deadlift top set anchored to filtered Friday pulling readiness")
  add_rx(5, 3, "Fri_DL", "competition_deadlift", n_dl_bo, 5, w_dl_bo, "kg", 6.0,
         "Submaximal @6 conventional backoff volume")
  add_rx(5, 3, "Fri_DL", "standing_leg_curl", 3, 12, 25.0, "kg_per_leg", 8.5,
         "Distal hamstring hypertrophy with zero lumbar compression (xi=0.05)")

  # --- Slot 9: Friday Lower Squat Accessory (d=5, l=1) ---
  d_sq5 <- D_mat[5, 1]; xi_sq5 <- xi_mat[5, 1]; y_sq5 <- Y_day[5, 1]
  u_leb5 <- single_set_dose("leg_extension_bilateral", 1, 95.0, 12, 9.0)
  if (lum_elevated || xi_sq5 <= 0.35) {
    w_bs5 <- inv_epley_weight(y_sq5, 0.74, 11, 7.0, 2.5)
    u_bs5 <- single_set_dose("belt_squat", 1, w_bs5, 11, 7.0)
    n_bs5 <- fit_sets(d_sq5 - 3 * u_leb5, u_bs5, 2L, 6L)
    add_rx(5, 1, "Fri_SQ", "belt_squat", n_bs5, 11, w_bs5, "kg", 7.0,
           "Causal key swap: hip-belted Belt Squat (xi=0.05) avoids W4 axial stacking after heavy Conve DL")
  } else {
    w_bss <- 75.0
    u_bss <- single_set_dose("bulgarian_split_squat", 1, w_bss, 10, 7.5)
    n_bss <- fit_sets(d_sq5 - 3 * u_leb5, u_bss, 2L, 5L)
    add_rx(5, 1, "Fri_SQ", "bulgarian_split_squat", n_bss, 10, w_bss, "kg_per_leg", 7.5,
           "Unilateral split squat permitted only when posterior-chain axial reserve is high")
  }
  add_rx(5, 1, "Fri_SQ", "leg_extension_bilateral", 3, 12, 95.0, "kg", 9.0,
         "Zero-axial quad isolation completing weekly lower volume")

  rx_df <- do.call(rbind, rows)

  # Round-trip bottom-up re-encoding phi_{ww}(psi_{ww}(u*)) across the 9 active slots
  dec_D <- numeric(9)
  dec_xi <- numeric(9)
  target_D <- u_opt[1:9]
  target_xi <- u_opt[10:18]
  for (s in 1:9) {
    sname <- slot_names[s]
    sub_r <- rx_df[rx_df$slot_id == sname, , drop = FALSE]
    dec_D[s] <- sum(sub_r$decoded_dose)
    dec_xi[s] <- if (dec_D[s] > 1e-6) sum(sub_r$decoded_dose * sub_r$xi_axial) / dec_D[s] else 0.0
  }
  rmse_D  <- sqrt(mean((dec_D - target_D)^2))
  rmse_xi <- sqrt(mean((dec_xi - target_xi)^2))

  list(rx_df = rx_df, rmse_D = rmse_D, rmse_xi = rmse_xi, dec_D = dec_D, target_D = target_D)
}

# 3. Prepare End-of-Week-5 -> Monday Week-6 Baseline Belief (5-day decay Thu Nov 5 .. Mon Nov 9)
s21_rows <- filt_df[filt_df$session_id == "S_21", ]
s21_rows <- s21_rows[match(layers, s21_rows$layer), ]
tau_K <- exp(theta_hat[1]); tau_F <- exp(theta_hat[2])
K_detrain <- 0.955 * K_base
rK_5d <- exp(-5.0 / tau_K); rF_5d <- exp(-5.0 / tau_F)

K_w6_prior <- K_detrain + rK_5d * (s21_rows$latent_K_mean_kg - K_detrain)
V_K_w6     <- (rK_5d^2) * (s21_rows$latent_K_sd_kg^2) + (1.25^2) * 5.0
F_w6_prior <- pmax(0.05, rF_5d * s21_rows$latent_F_mean)
V_F_w6     <- (rF_5d^2) * (s21_rows$latent_F_sd^2) + (0.10^2) * 5.0

# 4. Horizon Sensitivity Audit (H = 1 untapered vs H = 1, 2, 3, 4 tapered)
b_base <- assimilate_pre_week_readiness_cpp(
  K_w6_prior, V_K_w6, F_w6_prior, V_F_w6,
  c(6.8, 6.8, 6.8), c(1L, 1L, 1L), c(0L, 0L, 0L), theta_hat, 21L
)

horiz_configs <- list(
  list(label = "H1_greedy_untapered", H = 1L, tap = FALSE),
  list(label = "H1_tapered",          H = 1L, tap = TRUE),
  list(label = "H2_receding_tapered", H = 2L, tap = TRUE),
  list(label = "H3_receding_tapered", H = 3L, tap = TRUE),
  list(label = "H4_receding_tapered", H = 4L, tap = TRUE)
)

horiz_rows <- lapply(horiz_configs, function(hc) {
  set.seed(20261207L)
  opt_h <- optimize_weekly_plan_mpc_cpp(
    b_base$K_post_mean, b_base$F_post_mean, u_hab_mean, u_hab_sd, u_low, u_high,
    theta_hat, K_base, H_weeks = hc$H, use_post_horizon_taper = hc$tap
  )
  u_h <- as.vector(opt_h$u_opt)
  data.frame(
    horizon_config       = hc$label,
    H_weeks              = hc$H,
    post_taper           = as.integer(hc$tap),
    total_weekly_dose    = sum(u_h[1:9]),
    mean_lower_xi_axial  = mean(u_h[c(10, 14, 15, 17, 18)]),
    week1_cap_gain_kg    = sum(opt_h$eval$week1_capacity_gain_kg),
    horizon_total_gain_kg= opt_h$eval$total_horizon_gain_kg,
    week1_pain_hazard    = opt_h$eval$week1_pain_hazard,
    kl_divergence_nats   = opt_h$eval$kl_divergence_nats,
    kkt_projected_norm   = opt_h$kkt_projected_norm,
    G_U_min_eig          = opt_h$G_U_min_eig,
    G_U_kappa            = opt_h$G_U_kappa,
    stringsAsFactors     = FALSE
  )
})
horiz_df <- do.call(rbind, horiz_rows)

# 5. Non-Anticipative Rolling Retrospective Re-Planning (W1*..W5* vs Factual W1..W5)
# Uses strictly pre-week state belief at each week w = 1..5 (zero future leakage)
K_roll <- K_base
F_roll <- c(0.45, 0.90, 0.45)

con <- dbConnect(RSQLite::SQLite(), db_path, flags = RSQLite::SQLITE_RO)
wk_factual <- dbGetQuery(con, "SELECT * FROM multiplex_weekly_layers ORDER BY program_week, multiplex_layer;")
dbDisconnect(con)

retro_rows <- list()
K_fact_curr <- K_base
F_fact_curr <- c(0.45, 0.90, 0.45)

for (w in 1:5) {
  sub_fw <- filt_df[filt_df$program_week == w, ]
  # Pre-week readiness cue from first session of week w only (observed Monday morning BEFORE week w starts)
  first_sid <- unique(sub_fw$session_id)[1]
  s1_w <- sub_fw[sub_fw$session_id == first_sid, ]
  s1_w <- s1_w[match(layers, s1_w$layer), ]

  # Infer optimal plan Pi_w* from current rolling belief (K_roll, F_roll)
  set.seed(20261200L + w)
  opt_w <- optimize_weekly_plan_mpc_cpp(
    K_roll, F_roll, u_hab_mean, u_hab_sd, u_low, u_high,
    theta_hat, K_base, H_weeks = 3L, use_post_horizon_taper = TRUE
  )
  ev_w <- opt_w$eval

  # Factual week w aggregated metrics from causal_filtered_states.csv
  fact_dose_w <- sum(sub_fw$D_eff)
  # Compute factual week quadratic axial index across sessions in week w
  sids_w <- unique(sub_fw$session_id)
  fact_ax_quad <- 0.0
  for (sid in sids_w) {
    sw <- sub_fw[sub_fw$session_id == sid, ]
    sw <- sw[match(layers, sw$layer), ]
    a_ax_s <- sw$xi_axial[1] * sw$D_eff[1] + sw$xi_axial[3] * sw$D_eff[3]
    fact_ax_quad <- fact_ax_quad + a_ax_s^2
  }
  fact_pain_exp <- sum(sub_fw$pred_pain_prob)
  fact_pain_obs <- sum(sub_fw$observed_pain_flag) + sum(sub_fw$observed_omit_flag)
  last_sid <- tail(sids_w, 1)
  sl_w <- sub_fw[sub_fw$session_id == last_sid, ]
  sl_w <- sl_w[match(layers, sl_w$layer), ]

  # Compute standardized 7-day tapered virtual total at end of week w for both trajectories
  rK_t <- exp(-7.0 / tau_K); rF_t <- exp(-7.0 / tau_F)
  scale_vec <- K_base / 200.0
  beta_F <- exp(theta_hat[8])

  K_mpc_end <- as.vector(ev_w$week1_end_K)
  F_mpc_end <- as.vector(ev_w$week1_end_F)
  mpc_peaked_tot <- sum((K_detrain + rK_t * (K_mpc_end - K_detrain)) - (beta_F * scale_vec) * (rF_t * F_mpc_end))

  K_fac_end <- sl_w$latent_K_mean_kg
  F_fac_end <- sl_w$latent_F_mean
  fac_peaked_tot <- sum((K_detrain + rK_t * (K_fac_end - K_detrain)) - (beta_F * scale_vec) * (rF_t * F_fac_end))

  retro_rows[[w]] <- data.frame(
    program_week          = w,
    factual_weekly_dose   = round(fact_dose_w, 4),
    inferred_weekly_dose  = round(sum(as.vector(opt_w$u_opt)[1:9]), 4),
    factual_axial_quad    = round(fact_ax_quad, 4),
    inferred_axial_quad   = round(ev_w$week1_axial_quad_index, 4),
    factual_pain_hazard   = round(fact_pain_exp, 4),
    inferred_pain_hazard  = round(ev_w$week1_pain_hazard, 4),
    factual_obs_pain_cnt  = fact_pain_obs,
    factual_peaked_total  = round(fac_peaked_tot, 2),
    inferred_peaked_total = round(mpc_peaked_tot, 2),
    peaked_total_delta_kg = round(mpc_peaked_tot - fac_peaked_tot, 2),
    kl_trust_nats         = round(ev_w$kl_divergence_nats, 4),
    kkt_proj_norm         = opt_w$kkt_projected_norm,
    stringsAsFactors      = FALSE
  )

  # Advance rolling non-anticipative MPC belief into week w+1
  K_roll <- K_mpc_end
  F_roll <- F_mpc_end
}
retro_df <- do.call(rbind, retro_rows)

# 6. Prospective Week-6 Optimal Weekly Plan Across 3 Pre-Week Readiness Regimes
regimes <- list(
  list(id = "Regime_A_Baseline_Recovered",
       desc = "5-day post-W5 recovery, readiness 6.8/10 across all layers, zero acute pain",
       R_pre = c(6.8, 6.8, 6.8), Pain_pre = c(0L, 0L, 0L)),
  list(id = "Regime_B_Lingering_Lumbar_Stiffness",
       desc = "Lingering lumbar/hip stiffness (SQ/DL readiness 3.0/10 + pre-week lumbar pain cue; BP 6.8/10)",
       R_pre = c(3.0, 6.8, 3.0), Pain_pre = c(1L, 0L, 1L)),
  list(id = "Regime_C_Acute_Shoulder_Soreness",
       desc = "Acute anterior shoulder/pec soreness (BP readiness 2.8/10 + pain cue; SQ/DL recovered 7.0/10)",
       R_pre = c(7.0, 2.8, 7.0), Pain_pre = c(0L, 1L, 0L))
)

w6_rx_all <- list()
w6_sum_rows <- list()

for (rg in regimes) {
  b_rg <- assimilate_pre_week_readiness_cpp(
    K_w6_prior, V_K_w6, F_w6_prior, V_F_w6,
    rg$R_pre, c(1L, 1L, 1L), rg$Pain_pre, theta_hat, 21L
  )
  set.seed(20261207L)
  opt_rg <- optimize_weekly_plan_mpc_cpp(
    b_rg$K_post_mean, b_rg$F_post_mean, u_hab_mean, u_hab_sd, u_low, u_high,
    theta_hat, K_base, H_weeks = 3L, use_post_horizon_taper = TRUE
  )
  u_rg <- as.vector(opt_rg$u_opt)
  dec  <- decode_weekly_plan_barbell(rg$id, u_rg, opt_rg$eval, b_rg$F_post_mean)

  w6_rx_all[[length(w6_rx_all) + 1]] <- dec$rx_df
  w6_sum_rows[[length(w6_sum_rows) + 1]] <- data.frame(
    regime_id             = rg$id,
    assimilated_F_sq      = round(b_rg$F_post_mean[1], 4),
    assimilated_F_bp      = round(b_rg$F_post_mean[2], 4),
    assimilated_F_dl      = round(b_rg$F_post_mean[3], 4),
    total_target_dose     = round(sum(u_rg[1:9]), 4),
    total_decoded_dose    = round(sum(dec$dec_D), 4),
    sq_weekly_sets        = sum(dec$rx_df$sets[dec$rx_df$layer == "squat"]),
    bp_weekly_sets        = sum(dec$rx_df$sets[dec$rx_df$layer == "bench"]),
    dl_weekly_sets        = sum(dec$rx_df$sets[dec$rx_df$layer == "deadlift"]),
    axial_quad_spike_idx  = round(opt_rg$eval$week1_axial_quad_index, 4),
    week6_pain_hazard     = round(opt_rg$eval$week1_pain_hazard, 4),
    horizon_3wk_gain_kg   = round(opt_rg$eval$total_horizon_gain_kg, 2),
    kl_trust_nats         = round(opt_rg$eval$kl_divergence_nats, 4),
    kkt_projected_norm    = opt_rg$kkt_projected_norm,
    G_U_kappa             = round(opt_rg$G_U_kappa, 2),
    roundtrip_dose_rmse   = round(dec$rmse_D, 4),
    roundtrip_xi_rmse     = round(dec$rmse_xi, 4),
    stringsAsFactors      = FALSE
  )
}

w6_rx_df  <- do.call(rbind, w6_rx_all)
w6_sum_df <- do.call(rbind, w6_sum_rows)

write.csv(horiz_df,  file.path(val_dir, "weekly_plan_horizon_and_kkt_audit.csv"), row.names = FALSE)
write.csv(retro_df,  file.path(val_dir, "weekly_plan_retrospective_w1_w5.csv"), row.names = FALSE)
write.csv(w6_sum_df, file.path(val_dir, "weekly_plan_regime_summary.csv"), row.names = FALSE)
write.csv(w6_rx_df,  file.path(val_dir, "weekly_plan_week6_prescriptions.csv"), row.names = FALSE)

# Write structured Data-First Coach Weekly Plan Report Markdown
report_lines <- c(
  "# Inferred Optimal Weekly Powerlifting Plan (Week 6: 2026-11-09 to 2026-11-13)",
  "",
  "## 1. Optimization, Trust-Region & Round-Trip Lens Audit",
  "",
  "| Regime | Assimilated Fatigue (SQ / BP / DL) | Target vs Decoded Dose | Weekly Sets (SQ / BP / DL) | Axial Quad Index | W6 Pain Hazard | 3-Wk Peaked Gain (kg) | KL (<=0.50) | KKT Norm | Dose RMSE |",
  "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"
)
for (i in seq_len(nrow(w6_sum_df))) {
  r <- w6_sum_df[i, ]
  report_lines <- c(report_lines, sprintf(
    "| `%s` | `%.2f / %.2f / %.2f` | `%.2f / %.2f` | `%d / %d / %d` | `%.3f` | `%.3f` | `%+.2f` | `%.3f` | `%.2e` | `%.4f` |",
    r$regime_id, r$assimilated_F_sq, r$assimilated_F_bp, r$assimilated_F_dl,
    r$total_target_dose, r$total_decoded_dose,
    r$sq_weekly_sets, r$bp_weekly_sets, r$dl_weekly_sets,
    r$axial_quad_spike_idx, r$week6_pain_hazard, r$horizon_3wk_gain_kg,
    r$kl_trust_nats, r$kkt_projected_norm, r$roundtrip_dose_rmse
  ))
}

for (rg in regimes) {
  report_lines <- c(report_lines, "", sprintf("## 2. `%s` — Mon–Fri Barbell Prescription", rg$id),
                    sprintf("*State Context*: %s", rg$desc), "",
                    "| Day | Layer | Canonical Movement | Sets x Reps | Target Load | Target RPE | Axial Shear $\\xi$ | Causal Graph Rationale |",
                    "|---|---|---|---:|---:|---:|---:|---|")
  sub_rx <- w6_rx_df[w6_rx_df$regime_id == rg$id, ]
  for (k in seq_len(nrow(sub_rx))) {
    rk <- sub_rx[k, ]
    wt_str <- if (rk$weight_unit == "bw") "BW (96 kg)" else if (rk$weight_unit == "none") "Unloaded" else sprintf("%.1f %s", rk$target_weight_kg, rk$weight_unit)
    report_lines <- c(report_lines, sprintf(
      "| **%s** | `%s` | `%s` | `%d x %d` | `%s` | `@%.1f` | `%.2f` | %s |",
      rk$day_label, rk$layer, rk$canonical_movement_id, rk$sets, rk$reps, wt_str, rk$target_rpe, rk$xi_axial, rk$causal_rationale
    ))
  }
}
writeLines(report_lines, file.path(val_dir, "weekly_plan_coach_report.md"))

cat("=== [1. HORIZON SENSITIVITY & KKT STATIONARITY AUDIT] ===\n")
print(horiz_df, row.names = FALSE)
cat("\n=== [2. NON-ANTICIPATIVE ROLLING RE-PLANNING (W1*..W5* vs FACTUAL W1..W5)] ===\n")
print(retro_df, row.names = FALSE)
cat("\n=== [3. PROSPECTIVE WEEK-6 REGIME SUMMARY & ROUND-TRIP LENS COHERENCE] ===\n")
print(w6_sum_df, row.names = FALSE)
cat("\n=== [4. WEEK-6 REGIME A (RECOVERED) & REGIME B (LUMBAR STIFFNESS) BARBELL PRESCRIPTIONS] ===\n")
print(w6_rx_df[w6_rx_df$regime_id %in% c("Regime_A_Baseline_Recovered", "Regime_B_Lingering_Lumbar_Stiffness"),
               c("regime_id", "day_label", "layer", "canonical_movement_id", "sets", "reps", "target_weight_kg", "target_rpe", "xi_axial")],
      row.names = FALSE)
