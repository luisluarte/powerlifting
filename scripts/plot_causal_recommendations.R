#!/usr/bin/env Rscript
# Step 2 of Anti-Sycophancy Workflow: Post-Audit Visualization Only
# Reads the frozen Step-1 raw numerical CSV tables from data/validation/causal_*.csv
# and renders three publication-grade diagnostic figures under figures/.

suppressPackageStartupMessages({
  library(ggplot2)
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

val_dir <- file.path(repo_root, "data/validation")
fig_dir <- file.path(repo_root, "figures")
dir.create(fig_dir, showWarnings = FALSE, recursive = TRUE)

filt_df   <- read.csv(file.path(val_dir, "causal_filtered_states.csv"), stringsAsFactors = FALSE)
policy_df <- read.csv(file.path(val_dir, "causal_counterfactual_recommendations.csv"), stringsAsFactors = FALSE)
hyp_df    <- read.csv(file.path(val_dir, "causal_hypothesis_margins.csv"), stringsAsFactors = FALSE)
stiff_df  <- read.csv(file.path(val_dir, "causal_pathology_and_stiffness_audit.csv"), stringsAsFactors = FALSE)

filt_df$date <- as.Date(filt_df$resolved_session_date)
filt_df$sess_num <- as.integer(sub("S_", "", filt_df$session_id))
filt_df$layer <- factor(filt_df$layer, levels = c("squat", "bench", "deadlift"),
                        labels = c("Squat Layer", "Bench Press Layer", "Deadlift Layer"))

# -------------------------------------------------------------------------
# Figure 1: Multi-Level Causal Double Category Architecture (78 Nodes, 238 Morphisms)
# -------------------------------------------------------------------------
sess_meta <- unique(filt_df[, c("sess_num", "program_week")])
sess_meta <- sess_meta[order(sess_meta$sess_num), ]

layer_keys <- c("squat", "bench", "deadlift")
ind_y <- c(squat = 3.0, bench = 2.0, deadlift = 1.0)
pop_y <- c(squat = 6.2, bench = 5.2, deadlift = 4.2)

ind_coords <- do.call(rbind, lapply(layer_keys, function(lk) {
  data.frame(
    name    = paste0("S_", sprintf("%02d", sess_meta$sess_num), "_", lk),
    stratum = "Individual Micro-Session (alpha = ind, T = 21)",
    layer   = lk,
    x       = sess_meta$sess_num,
    y       = ind_y[[lk]],
    week    = sess_meta$program_week,
    stringsAsFactors = FALSE
  )
}))

wk_centers <- aggregate(sess_num ~ program_week, data = sess_meta, FUN = mean)
pop_coords <- do.call(rbind, lapply(layer_keys, function(lk) {
  data.frame(
    name    = paste0("W", wk_centers$program_week, "_", lk),
    stratum = "Nomothetic Weekly Prior/Law (alpha = pop, W = 5)",
    layer   = lk,
    x       = wk_centers$sess_num,
    y       = pop_y[[lk]],
    week    = wk_centers$program_week,
    stringsAsFactors = FALSE
  )
}))
nodes_plot <- rbind(ind_coords, pop_coords)

edges_plot <- list()
# Horizontal f_ind
for (lk in layer_keys) {
  sub_n <- ind_coords[ind_coords$layer == lk, ]
  for (i in 1:(nrow(sub_n) - 1)) {
    edges_plot[[length(edges_plot) + 1]] <- data.frame(
      x = sub_n$x[i], y = sub_n$y[i], xend = sub_n$x[i + 1], yend = sub_n$y[i + 1],
      family = "f^(ind): Session Transition"
    )
  }
}
# Lumbar axial coupling bridges (Squat <-> Deadlift)
sq_n <- ind_coords[ind_coords$layer == "squat", ]
dl_n <- ind_coords[ind_coords$layer == "deadlift", ]
for (i in 1:(nrow(sq_n) - 1)) {
  edges_plot[[length(edges_plot) + 1]] <- data.frame(
    x = sq_n$x[i], y = sq_n$y[i], xend = dl_n$x[i + 1], yend = dl_n$y[i + 1],
    family = "Axial Shear Coupling (Sq <-> Dl)"
  )
  edges_plot[[length(edges_plot) + 1]] <- data.frame(
    x = dl_n$x[i], y = dl_n$y[i], xend = sq_n$x[i + 1], yend = sq_n$y[i + 1],
    family = "Axial Shear Coupling (Sq <-> Dl)"
  )
}
# Horizontal f_pop
for (lk in layer_keys) {
  sub_p <- pop_coords[pop_coords$layer == lk, ]
  for (w in 1:(nrow(sub_p) - 1)) {
    edges_plot[[length(edges_plot) + 1]] <- data.frame(
      x = sub_p$x[w], y = sub_p$y[w], xend = sub_p$x[w + 1], yend = sub_p$y[w + 1],
      family = "f^(pop)*: Nomothetic Weekly Barycenter"
    )
  }
}
# Vertical statistical lenses (phi_up / psi_down)
for (lk in layer_keys) {
  sub_n <- ind_coords[ind_coords$layer == lk, ]
  sub_p <- pop_coords[pop_coords$layer == lk, ]
  for (i in seq_len(nrow(sub_n))) {
    pw <- sub_p[sub_p$week == sub_n$week[i], ]
    edges_plot[[length(edges_plot) + 1]] <- data.frame(
      x = sub_n$x[i], y = sub_n$y[i], xend = pw$x, yend = pw$y,
      family = "Vertical Lens (phi_up / psi_down)"
    )
  }
}
edges_df <- do.call(rbind, edges_plot)

p_net <- ggplot() +
  geom_segment(data = subset(edges_df, family == "Vertical Lens (phi_up / psi_down)"),
               aes(x = x, y = y, xend = xend, yend = yend, color = family),
               alpha = 0.28, linewidth = 0.45, linetype = "dashed") +
  geom_segment(data = subset(edges_df, family == "Axial Shear Coupling (Sq <-> Dl)"),
               aes(x = x, y = y, xend = xend, yend = yend, color = family),
               alpha = 0.30, linewidth = 0.40) +
  geom_segment(data = subset(edges_df, family %in% c("f^(ind): Session Transition",
                                                     "f^(pop)*: Nomothetic Weekly Barycenter")),
               aes(x = x, y = y, xend = xend, yend = yend, color = family),
               linewidth = 0.95, arrow = arrow(length = unit(0.14, "cm"), type = "closed")) +
  geom_point(data = nodes_plot,
             aes(x = x, y = y, fill = layer, shape = stratum),
             size = 3.6, color = "#1f2937", stroke = 0.55) +
  scale_shape_manual(values = c(21, 22)) +
  scale_fill_manual(values = c(squat = "#2563eb", bench = "#16a34a", deadlift = "#dc2626"),
                    guide = guide_legend(override.aes = list(shape = 21, size = 4))) +
  scale_color_manual(values = c(
    "f^(ind): Session Transition"            = "#1e293b",
    "f^(pop)*: Nomothetic Weekly Barycenter" = "#7c3aed",
    "Axial Shear Coupling (Sq <-> Dl)"       = "#ef4444",
    "Vertical Lens (phi_up / psi_down)"      = "#64748b"
  )) +
  scale_x_continuous(breaks = 1:21, labels = paste0("S", sprintf("%02d", 1:21))) +
  scale_y_continuous(
    breaks = c(1.0, 2.0, 3.0, 4.2, 5.2, 6.2),
    labels = c("DL (ind)", "BP (ind)", "SQ (ind)", "DL (pop)", "BP (pop)", "SQ (pop)"),
    limits = c(0.6, 6.7)
  ) +
  labs(
    title = "Controlled Lax Double Category K(BorelStoch): 78 Nodes & 238 Stochastic Morphisms",
    subtitle = "Coupling T = 21 micro-session transitions (alpha = ind) to W = 5 weekly nomothetic laws (alpha = pop) via Statistical Lenses",
    x = "Chronological Session Index (S01 = 2026-10-05 to S21 = 2026-11-04)",
    y = "Stratum & Lift Layer",
    color = "Morphism Family", fill = "Multiplex Layer", shape = "Stratum"
  ) +
  theme_minimal(base_size = 11) +
  theme(
    panel.grid.minor = element_blank(),
    legend.position = "bottom",
    legend.box = "vertical",
    plot.title = element_text(face = "bold")
  )

ggsave(file.path(fig_dir, "causal_double_category_network.png"), p_net, width = 12.5, height = 6.8, dpi = 220)

# -------------------------------------------------------------------------
# Figure 2: Filtered Neuromuscular Capacity K_{t,l} vs Realized e1RM & Tissue Fatigue F_{t,l}
# -------------------------------------------------------------------------
p_cap <- ggplot(filt_df, aes(x = sess_num)) +
  geom_ribbon(aes(ymin = latent_K_mean_kg - latent_K_sd_kg,
                  ymax = latent_K_mean_kg + latent_K_sd_kg, fill = layer),
              alpha = 0.18) +
  geom_line(aes(y = latent_K_mean_kg, color = "Latent Capacity K (kg)"), linewidth = 1.05) +
  geom_line(aes(y = pred_e1rm_kg, color = "Filtered Realized Potential (K - beta*F)"),
            linewidth = 0.85, linetype = "dashed") +
  geom_point(data = subset(filt_df, !is.na(observed_e1rm_kg)),
             aes(y = observed_e1rm_kg, color = "Observed Session Top-Set e1RM"),
             size = 2.4) +
  geom_point(data = subset(filt_df, observed_pain_flag == 1 | observed_omit_flag == 1),
             aes(y = latent_K_mean_kg, shape = "Pain / Pain-Omission Event"),
             color = "#dc2626", size = 3.3, stroke = 1.1) +
  facet_wrap(~ layer, scales = "free_y", ncol = 1) +
  scale_color_manual(values = c(
    "Latent Capacity K (kg)"                  = "#1d4ed8",
    "Filtered Realized Potential (K - beta*F)"= "#0f766e",
    "Observed Session Top-Set e1RM"           = "#111827"
  )) +
  scale_fill_manual(values = c("Squat Layer" = "#3b82f6", "Bench Press Layer" = "#22c55e", "Deadlift Layer" = "#ef4444"),
                    guide = "none") +
  scale_shape_manual(values = c("Pain / Pain-Omission Event" = 4)) +
  scale_x_continuous(breaks = 1:21, labels = paste0("S", sprintf("%02d", 1:21))) +
  labs(
    title = "Gauss-Hermite Filtered Neuromuscular Capacity (K) vs. Fatigue-Masked Realized e1RM",
    subtitle = "De-confounds true physiological adaptation from Week-4 axial overload fatigue masking and Week-5 MNAR deadlift pain omission",
    x = "Session Sequence (S01..S21 across Weeks 1-5)",
    y = "Strength Scale (kg e1RM)",
    color = "Series", shape = "Clinical / Log Flag"
  ) +
  theme_minimal(base_size = 11) +
  theme(
    panel.grid.minor = element_blank(),
    strip.text = element_text(face = "bold", size = 11),
    legend.position = "bottom",
    plot.title = element_text(face = "bold")
  )

ggsave(file.path(fig_dir, "latent_capacity_vs_fatigue_trajectories.png"), p_cap, width = 11.5, height = 8.2, dpi = 220)

# -------------------------------------------------------------------------
# Figure 3: Causal Counterfactual Policy Frontier (do-Calculus Sequential g-Computation)
# -------------------------------------------------------------------------
policy_df$short_label <- c(
  P4_closed_loop_trust_optimal    = "P4: Closed-Loop Readiness + Axial-Sparing (Optimal)",
  P2_axial_sparing_variation_swap = "P2: Submax Mid-Wk Sumo + Belt Squat Swap",
  P0_factual_observed             = "P0: Factual Observed Log (Baseline)",
  P5_chronic_40pct_deload         = "P5: Chronic -40% Volume Deload (Under-Dosed)",
  P3b_concentrated_comp_bench     = "P3b: Concentrated 2x/wk Comp-Only Bench",
  P1_linear_axial_overload        = "P1: Linear Axial Barbell Escalation (Out-of-Trust)"
)[policy_df$policy_id]

feas_pol <- subset(policy_df, within_trust_region == 1)
feas_pol$hazard_index <- feas_pol$expected_pain_events + 2.0 * feas_pol$expected_omit_events

p_front <- ggplot(feas_pol, aes(x = hazard_index, y = total_peaked_e1rm_gain_kg)) +
  geom_hline(yintercept = feas_pol$total_peaked_e1rm_gain_kg[feas_pol$policy_id == "P0_factual_observed"],
             linetype = "dotted", color = "#64748b") +
  geom_vline(xintercept = feas_pol$hazard_index[feas_pol$policy_id == "P0_factual_observed"],
             linetype = "dotted", color = "#64748b") +
  geom_point(aes(size = total_capacity_gain_kg, color = risk_adjusted_J), alpha = 0.92) +
  geom_text(aes(label = short_label), vjust = -1.15, hjust = 0.5, size = 3.35, fontface = "bold", color = "#0f172a") +
  scale_color_gradient(low = "#dc2626", high = "#16a34a", name = "Risk-Adjusted\nUtility J(pi)") +
  scale_size_continuous(range = c(4.5, 9.0), name = "Neuromuscular\nCapacity Gain (kg)") +
  coord_cartesian(
    xlim = c(min(feas_pol$hazard_index) - 1.45, max(feas_pol$hazard_index) + 1.25),
    ylim = c(min(feas_pol$total_peaked_e1rm_gain_kg) - 2.0, max(feas_pol$total_peaked_e1rm_gain_kg) + 3.0)
  ) +
  labs(
    title = "Causal Counterfactual Training Policy Frontier (Positivity Trust Region: KL <= 0.50 nats)",
    subtitle = "Sequential g-computation under do(A = pi): standardized 7-day post-block peaked total gain vs. weighted pain + omission hazard",
    x = "Weighted Pain & Omission Hazard Index (E[Pain] + 2 * E[Omission])",
    y = "Expected Peaked Virtual Total Improvement (Squat + Bench + Deadlift, kg)"
  ) +
  theme_minimal(base_size = 11) +
  theme(
    panel.grid.minor = element_blank(),
    legend.position = "right",
    plot.title = element_text(face = "bold")
  )

ggsave(file.path(fig_dir, "counterfactual_recommendation_frontier.png"), p_front, width = 11.5, height = 6.8, dpi = 220)
cat("STEP2_PLOTS_RENDERED_OK\n")
