#!/usr/bin/env Rscript
# Step 2 of Anti-Sycophancy Workflow: Post-Audit Visualization Only
# Reads frozen Step-1 CSV tables from data/validation/general_rpe_*.csv
# and renders two diagnostic figures under figures/.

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

tpl_df <- read.csv(file.path(val_dir, "general_rpe_weekly_template.csv"), stringsAsFactors = FALSE)
vol_df <- read.csv(file.path(val_dir, "general_rpe_vs_fixed_kg_benchmark.csv"), stringsAsFactors = FALSE)

# -------------------------------------------------------------------------
# Figure 1: Universal Zero-Weight 5-Day General RPE Blueprint
# -------------------------------------------------------------------------
day_order <- c("Day_1_Mon", "Day_2_Tue", "Day_3_Wed", "Day_4_Thu", "Day_5_Fri")
day_clean <- c("Day 1 (Mon)", "Day 2 (Tue)", "Day 3 (Wed)", "Day 4 (Thu)", "Day 5 (Fri)")
tpl_df$day_f <- factor(tpl_df$day_slot, levels = day_order, labels = day_clean)

# Build clean zero-kg cell text per (day, layer) slot
ug <- unique(tpl_df[, c("day_f", "multiplex_layer")])
cells <- list()
for (i in seq_len(nrow(ug))) {
  sub <- tpl_df[tpl_df$day_f == ug$day_f[i] & tpl_df$multiplex_layer == ug$multiplex_layer[i], ]
  tot_d <- sum(sub$decoded_dimless_dose)
  mean_xi <- sum(sub$decoded_dimless_dose * sub$tier_xi_representative) / max(tot_d, 1e-6)

  # Dominant tier badge
  dom_tier <- sub$axial_shear_tier[which.max(sub$decoded_dimless_dose)]
  lines_v <- character(nrow(sub))
  for (k in seq_len(nrow(sub))) {
    arch_short <- sub$functional_archetype[k]
    arch_short <- gsub(" \\(.*\\)", "", arch_short)
    arch_short <- gsub("Horizontal ", "", arch_short)
    arch_short <- gsub("Zero-Axial ", "0-Axial ", arch_short)
    arch_short <- gsub("Hip-Belted / Axial-Unloaded", "Tier-3 Hip-Belted", arch_short)
    arch_short <- gsub("Hip-Belted Axial-Unloaded", "Tier-3 Hip-Belted", arch_short)

    rx_line <- if (sub$top_set_prescription[k] != "None" &&
                   !grepl("Transition", sub$working_or_backoff_prescription[k])) {
      sprintf("%s\nTop: %s\nBO: %s", arch_short, sub$top_set_prescription[k],
              gsub(" from top set \\(target RPE <= 6.0\\)", " drop (<=@6)", sub$working_or_backoff_prescription[k]))
    } else if (sub$top_set_prescription[k] != "None") {
      sprintf("%s\nTop: %s", arch_short, sub$top_set_prescription[k])
    } else {
      wk_short <- gsub(" \\(Incline\\)", " Inc", sub$working_or_backoff_prescription[k])
      wk_short <- gsub(" \\(Pulldown\\)", " Pull", wk_short)
      wk_short <- gsub(" \\(Lateral Raise\\)", " Lat", wk_short)
      wk_short <- gsub(" \\+ ", "\n", wk_short)
      arch_short <- gsub("Submaximal Grip-Modified Press Variation", "Submax Grip-Mod Press", arch_short)
      arch_short <- gsub("Low-Shear Leg-Drive-Free Hypertrophy Press", "Leg-Drive-Free Larsen Press", arch_short)
      arch_short <- gsub("Extended-Pause Specificity Bench Variation", "Extended-Pause Bench", arch_short)
      sprintf("%s\n%s", arch_short, wk_short)
    }
    lines_v[k] <- rx_line
  }

  cells[[i]] <- data.frame(
    day_f       = ug$day_f[i],
    layer_f     = factor(ug$multiplex_layer[i], levels = c("deadlift", "bench", "squat"),
                         labels = c("Deadlift / Hinge Layer", "Bench / Press Layer", "Squat / Quad Layer")),
    dom_tier    = factor(dom_tier,
                         levels = c("Tier_1_High_Axial", "Tier_2_Supported_Moderate",
                                    "Tier_3_HipBelted_Unarched", "Tier_4_Zero_Axial"),
                         labels = c("Tier 1: High Axial (xi 0.85-1.00)",
                                    "Tier 2: Supported / Moderate (xi 0.20-0.45)",
                                    "Tier 3: Hip-Belted / Unarched (xi 0.05-0.12)",
                                    "Tier 4: Zero-Axial Isolation (xi 0.00)")),
    mean_xi     = mean_xi,
    cell_label  = paste(lines_v, collapse = "\n---\n"),
    stringsAsFactors = FALSE
  )
}
cells_df <- do.call(rbind, cells)

p_blue <- ggplot(cells_df, aes(x = day_f, y = layer_f)) +
  geom_tile(aes(fill = dom_tier), color = "#475569", linewidth = 0.75, width = 0.94, height = 0.90) +
  geom_text(aes(label = cell_label), size = 2.65, lineheight = 0.90, fontface = "bold", color = "#0f172a") +
  scale_fill_manual(
    values = c(
      "Tier 1: High Axial (xi 0.85-1.00)"           = "#fecaca",
      "Tier 2: Supported / Moderate (xi 0.20-0.45)" = "#fef08a",
      "Tier 3: Hip-Belted / Unarched (xi 0.05-0.12)"= "#bbf7d0",
      "Tier 4: Zero-Axial Isolation (xi 0.00)"      = "#e0f2fe"
    ),
    name = "Dominant Slot\nAxial-Shear Tier"
  ) +
  labs(
    title = "Universal Scale-Invariant 5-Day RPE & %-Backoff Powerlifting Blueprint (Zero Fixed Weights)",
    subtitle = "Auto-Regulation Rules: Amber (Readiness 4.2-5.4) -> -0.5 RPE cap & +3% drop | Red (<4.2 or Pain) -> @6.0 cap & Tier 1/2 -> Tier 3 swap",
    x = "Microcycle Day Slot (Scale-Invariant Across All Athlete 1RM Levels: 0.00e+00% Discrepancy)",
    y = "Multiplex Functional Layer"
  ) +
  theme_minimal(base_size = 11) +
  theme(
    panel.grid = element_blank(),
    plot.title = element_text(face = "bold", size = 12.5),
    plot.subtitle = element_text(size = 9.5, color = "#334155"),
    legend.position = "bottom",
    axis.text = element_text(face = "bold")
  )

ggsave(file.path(fig_dir, "general_rpe_weekly_blueprint.png"), p_blue, width = 13.5, height = 6.8, dpi = 220)

# -------------------------------------------------------------------------
# Figure 2: Paired Monte Carlo Volatility Benchmark (RPE vs Fixed-KG, sigma_RPE = 0.35)
# -------------------------------------------------------------------------
vol_long <- rbind(
  data.frame(sigma = vol_df$sigma_day_pct, mode = vol_df$mode,
             panel = "1. Risk-Adjusted Utility (% of Base Total)", val = vol_df$risk_adj_utility_pct),
  data.frame(sigma = vol_df$sigma_day_pct, mode = vol_df$mode,
             panel = "2. Peaked 5-Week Virtual Total Gain (%)", val = vol_df$peaked_gain_pct),
  data.frame(sigma = vol_df$sigma_day_pct, mode = vol_df$mode,
             panel = "3. Over-Reaching Grinder Slots (Realized RPE >= 8.8)", val = vol_df$grinder_slots_ge_8_8)
)

vol_long$mode_label <- factor(
  vol_long$mode,
  levels = c("Autoregulated_General_RPE", "Static_RPE_PctBackoff", "Fixed_KG_OpenLoop"),
  labels = c("State-Contingent General RPE (RPE + Tier Swaps)",
             "Static RPE + %-Backoff (sigma_RPE = 0.35 noise)",
             "Open-Loop Fixed-KG Plan (Pre-Calculated Weights)")
)

p_vol <- ggplot(vol_long, aes(x = sigma, y = val, color = mode_label, shape = mode_label)) +
  geom_line(linewidth = 1.1) +
  geom_point(size = 3.0) +
  facet_wrap(~ panel, scales = "free_y", ncol = 1) +
  scale_color_manual(values = c(
    "State-Contingent General RPE (RPE + Tier Swaps)" = "#16a34a",
    "Static RPE + %-Backoff (sigma_RPE = 0.35 noise)" = "#2563eb",
    "Open-Loop Fixed-KG Plan (Pre-Calculated Weights)"= "#dc2626"
  )) +
  scale_x_continuous(breaks = c(0, 2, 4, 6, 8), labels = paste0(c(0, 2, 4, 6, 8), "%")) +
  guides(color = guide_legend(nrow = 2, byrow = TRUE),
         shape = guide_legend(nrow = 2, byrow = TRUE)) +
  labs(
    title = "Paired Monte Carlo Disturbance-Rejection Benchmark: RPE Plans vs. Fixed-Kilogram Plans",
    subtitle = "3,500 common-random-number 5-week rollouts per point under realistic human RPE gauging noise (sigma_RPE = 0.35 RPE)",
    x = "Daily Biological Readiness Volatility (sigma_day, % of Available 1RM)",
    y = "Measured Outcome",
    color = "Prescription Paradigm", shape = "Prescription Paradigm"
  ) +
  theme_minimal(base_size = 11) +
  theme(
    panel.grid.minor = element_blank(),
    strip.text = element_text(face = "bold", size = 10.8),
    legend.position = "bottom",
    plot.title = element_text(face = "bold")
  )

ggsave(file.path(fig_dir, "rpe_vs_fixed_kg_volatility_benchmark.png"), p_vol, width = 11.2, height = 8.4, dpi = 220)
cat("STEP2_GENERAL_RPE_PLOTS_OK\n")
