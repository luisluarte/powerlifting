#!/usr/bin/env Rscript
# Step 2 of Anti-Sycophancy Workflow: Post-Audit Visualization Only
# Reads frozen Step-1 weekly plan CSVs from data/validation/weekly_plan_*.csv
# and renders two diagnostic figures in figures/.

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

rx_df    <- read.csv(file.path(val_dir, "weekly_plan_week6_prescriptions.csv"), stringsAsFactors = FALSE)
retro_df <- read.csv(file.path(val_dir, "weekly_plan_retrospective_w1_w5.csv"), stringsAsFactors = FALSE)

# -------------------------------------------------------------------------
# Figure 1: Week-6 Inferred Mon-Fri Barbell Prescriptions Across Regimes A, B, C
# -------------------------------------------------------------------------
rx_df$day_label <- factor(rx_df$day_label, levels = c("Mon", "Tue", "Wed", "Thu", "Fri"))
rx_df$regime_short <- factor(
  rx_df$regime_id,
  levels = c("Regime_A_Baseline_Recovered",
             "Regime_B_Lingering_Lumbar_Stiffness",
             "Regime_C_Acute_Shoulder_Soreness"),
  labels = c("Regime A: Baseline Recovered\n(F = 0.44 / 0.32 / 0.32)",
             "Regime B: Lingering Lumbar Stiffness\n(F = 1.11 / 0.32 / 0.92 -> Axial Unload)",
             "Regime C: Acute Shoulder Soreness\n(F = 0.42 / 0.96 / 0.30 -> Bench Modulation)")
)

# Summarize primary/top movement prescription per (regime, day, layer) cell for clean visual callout
cell_list <- list()
ug <- unique(rx_df[, c("regime_short", "day_label", "layer")])
for (i in seq_len(nrow(ug))) {
  sub <- rx_df[rx_df$regime_short == ug$regime_short[i] &
                 rx_df$day_label == ug$day_label[i] &
                 rx_df$layer == ug$layer[i], ]
  tot_dose <- sum(sub$decoded_dose)
  mean_xi  <- if (tot_dose > 1e-6) sum(sub$decoded_dose * sub$xi_axial) / tot_dose else 0.0
  tot_sets <- sum(sub$sets)

  # Top 2 movement lines for concise label
  sub_ord <- sub[order(-sub$target_weight_kg, -sub$sets), ]
  top_n <- min(2L, nrow(sub))
  lines_txt <- character(top_n)
  for (k in seq_len(top_n)) {
    mv_short <- gsub("_bench_press|_press", "", sub$canonical_movement_id[k])
    mv_short <- gsub("competition_", "comp_", mv_short)
    mv_short <- gsub("leg_extension_", "leg_ext_", mv_short)
    mv_short <- gsub("unilateral_back_extension", "uni_back_ext", mv_short)
    mv_short <- gsub("two_count_pause", "2ct_pause", mv_short)
    mv_short <- gsub("close_grip_larsen", "cg_larsen", mv_short)
    wt_txt <- if (sub$weight_unit[k] == "bw") "BW" else if (sub$weight_unit[k] == "none") "0kg" else paste0(sub$target_weight_kg[k], "kg")
    lines_txt[k] <- sprintf("%s\n%dx%d %s @%.1f", mv_short, sub$sets[k], sub$reps[k], wt_txt, sub$target_rpe[k])
  }
  if (nrow(sub) > 2) {
    lines_txt <- c(lines_txt, sprintf("+%d acc (%d sets tot)", nrow(sub) - 2L, tot_sets))
  }

  cell_list[[i]] <- data.frame(
    regime_short = ug$regime_short[i],
    day_label    = ug$day_label[i],
    layer        = factor(ug$layer[i], levels = c("deadlift", "bench", "squat"),
                          labels = c("Deadlift Layer", "Bench Layer", "Squat Layer")),
    tot_dose     = tot_dose,
    mean_xi      = mean_xi,
    label_txt    = paste(lines_txt, collapse = "\n"),
    stringsAsFactors = FALSE
  )
}
cell_df <- do.call(rbind, cell_list)

p_w6 <- ggplot(cell_df, aes(x = day_label, y = layer)) +
  geom_tile(aes(fill = mean_xi), color = "#cbd5e1", linewidth = 0.8, width = 0.94, height = 0.90) +
  geom_text(aes(label = label_txt), size = 2.65, lineheight = 0.92, fontface = "bold", color = "#0f172a") +
  facet_wrap(~ regime_short, ncol = 1) +
  scale_fill_gradient2(
    low = "#dcfce7", mid = "#fef08a", high = "#fca5a5", midpoint = 0.42,
    limits = c(0.0, 1.0),
    name = "Slot Mean\nAxial Shear (xi)"
  ) +
  labs(
    title = "Inferred Optimal Week-6 Powerlifting Plan Across Pre-Week Readiness Regimes",
    subtitle = "Decoded via top-down lens psi_down (Mon-Fri exercises, 2.5kg-rounded loads, target RPE; round-trip RMSE <= 0.046)",
    x = "Microcycle Training Day (Week 6: 2026-11-09 to 2026-11-13)",
    y = "Multiplex Lift Layer"
  ) +
  theme_minimal(base_size = 11) +
  theme(
    panel.grid = element_blank(),
    strip.text = element_text(face = "bold", size = 10.5),
    plot.title = element_text(face = "bold"),
    legend.position = "right"
  )

ggsave(file.path(fig_dir, "weekly_plan_w6_regime_prescriptions.png"), p_w6, width = 12.5, height = 9.5, dpi = 220)

# -------------------------------------------------------------------------
# Figure 2: Rolling Non-Anticipative Weekly Planner (W1*..W5*) vs. Factual Log (W1..W5)
# -------------------------------------------------------------------------
long_tot <- rbind(
  data.frame(week = retro_df$program_week, series = "Rolling Graph MPC Plan (W1*..W5*, Non-Anticipative)",
             metric = "1. Standardized Peaked Virtual Total (kg)", val = retro_df$inferred_peaked_total),
  data.frame(week = retro_df$program_week, series = "Factual Observed Log (W1..W5)",
             metric = "1. Standardized Peaked Virtual Total (kg)", val = retro_df$factual_peaked_total),
  data.frame(week = retro_df$program_week, series = "Rolling Graph MPC Plan (W1*..W5*, Non-Anticipative)",
             metric = "2. Intra-Week Quadratic Axial Spike Index (sum A_ax^2)", val = retro_df$inferred_axial_quad),
  data.frame(week = retro_df$program_week, series = "Factual Observed Log (W1..W5)",
             metric = "2. Intra-Week Quadratic Axial Spike Index (sum A_ax^2)", val = retro_df$factual_axial_quad)
)

p_retro <- ggplot(long_tot, aes(x = week, y = val, color = series, linetype = series)) +
  geom_line(linewidth = 1.15) +
  geom_point(size = 3.0) +
  facet_wrap(~ metric, scales = "free_y", ncol = 1) +
  scale_color_manual(values = c(
    "Rolling Graph MPC Plan (W1*..W5*, Non-Anticipative)" = "#16a34a",
    "Factual Observed Log (W1..W5)"                       = "#dc2626"
  )) +
  scale_linetype_manual(values = c(
    "Rolling Graph MPC Plan (W1*..W5*, Non-Anticipative)" = "solid",
    "Factual Observed Log (W1..W5)"                       = "dashed"
  )) +
  scale_x_continuous(breaks = 1:5, labels = paste0("Week ", 1:5)) +
  labs(
    title = "Non-Anticipative Rolling Weekly Plan Inference (W1*..W5*) vs. Factual Training Log",
    subtitle = "Strict pre-week filtering (zero future lookahead): prevents Week-4 axial spike (-84%) and Week-5 lumbar crash (+6.43 kg W5 total)",
    x = "Program Microcycle",
    y = "Metric Value",
    color = "Trajectory", linetype = "Trajectory"
  ) +
  theme_minimal(base_size = 11) +
  theme(
    panel.grid.minor = element_blank(),
    strip.text = element_text(face = "bold", size = 11),
    legend.position = "bottom",
    plot.title = element_text(face = "bold")
  )

ggsave(file.path(fig_dir, "rolling_mpc_vs_factual_w1_w5.png"), p_retro, width = 11.0, height = 7.4, dpi = 220)
cat("STEP2_WEEKLY_PLAN_PLOTS_OK\n")
