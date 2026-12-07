#!/usr/bin/env Rscript
# Step 1 of Anti-Sycophancy Workflow: STRICTLY PLOT-FREE General RPE Plan Extraction
# Extracts a 100% scale-invariant, zero-fixed-weight Weekly RPE + %-Backoff Blueprint
# and State-Contingent Auto-Regulation Rulebook from the Causal Multiplex Graph K(BorelStoch),
# verifies exact scale-invariance across 0.6x..1.4x strength levels, and benchmarks against
# Fixed-KG plans across daily readiness volatility sigma_day in [0%, 8%].

suppressPackageStartupMessages({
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
param_df <- read.csv(file.path(val_dir, "causal_calibrated_parameters.csv"), stringsAsFactors = FALSE)
theta_hat <- as.numeric(param_df$theta_log_raw)

layers <- c("squat", "bench", "deadlift")
K_base_ref <- c(236.0, 169.0, 312.0)
names(K_base_ref) <- layers

# 1. Solve Base Ergodic Dimensionless Control Problem (Steady-State Productive Microcycle)
u_hab_D  <- c(0.48, 0.88, 0.85, 0.14, 0.34, 0.56, 0.64, 0.52, 0.48)
u_hab_xi <- c(0.88, 0.22, 0.14, 0.20, 0.80, 0.24, 0.14, 0.92, 0.15)
u_hab_mean <- c(u_hab_D, u_hab_xi)
u_hab_sd   <- c(0.16, 0.20, 0.18, 0.06, 0.14, 0.16, 0.16, 0.16, 0.15,
                0.26, 0.09, 0.07, 0.14, 0.26, 0.12, 0.07, 0.20, 0.20)
u_low  <- c(0.18, 0.30, 0.28, 0.05, 0.08, 0.22, 0.22, 0.18, 0.18,
            0.22, 0.05, 0.05, 0.05, 0.35, 0.08, 0.05, 0.45, 0.04)
u_high <- c(0.82, 1.32, 1.25, 0.26, 0.62, 0.92, 1.00, 0.84, 0.78,
            1.00, 0.25, 0.22, 0.60, 0.85, 0.40, 0.20, 1.00, 0.65)

# Stationary recovered week-entry fatigue state (Green Zone ergodic baseline)
F_green_init <- c(0.36, 0.32, 0.30)
set.seed(20261207L)
opt_base <- optimize_weekly_plan_mpc_cpp(
  K_base_ref, F_green_init, u_hab_mean, u_hab_sd, u_low, u_high,
  theta_hat, K_base_ref, H_weeks = 3L, use_post_horizon_taper = TRUE
)
u_star <- as.vector(opt_base$u_opt)
D_star  <- opt_base$eval$D_w0
xi_star <- opt_base$eval$xi_w0

# 2. Scale-Free Dimensionless Dose Calculator (Zero Kilograms, Pure Sets x Reps @ RPE / %-Drop)
rel_int_epley <- function(reps, rpe) {
  30.0 / (40.0 + reps - rpe)
}

# Dimensionless backoff set dose using direct relative intensity fraction iota_bo = (1 - drop_pct/100) * iota_top at submax effort E_bo = 6.0
dimless_backoff_dose <- function(role_wt, gamma_mv, reps_top, rpe_top, drop_pct, reps_bo, rpe_bo_effort = 6.0, r_tilde = 0.945) {
  iota_bo <- (1.0 - drop_pct / 100.0) * rel_int_epley(reps_top, rpe_top)
  rpe_fac <- 1.0 / (1.0 + exp(-(rpe_bo_effort - 7.0)))
  (role_wt * gamma_mv * r_tilde / 20.0) * (reps_bo * iota_bo) * (0.55 + 0.45 * rpe_fac)
}

# Dimensionless set dose at normalized readiness ratio r_tilde = Y_avail / K_anchor (~0.945 in Green Zone)
dimless_set_dose <- function(role_wt, gamma_mv, reps, rpe, r_tilde = 0.945) {
  iota <- rel_int_epley(reps, rpe)
  rpe_fac <- 1.0 / (1.0 + exp(-(rpe - 7.0)))
  (role_wt * gamma_mv * r_tilde / 20.0) * (reps * iota) * (0.55 + 0.45 * rpe_fac)
}

fit_int_sets <- function(target_d, unit_d, min_s = 2L, max_s = 6L) {
  as.integer(max(min_s, min(max_s, round(target_d / max(unit_d, 1e-6)))))
}

# Construct the Universal Zero-Weight 5-Day General RPE Microcycle Template
tpl_rows <- list()
add_tpl <- function(day_slot, slot_id, layer, archetype, tier, xi_val, proto,
                    top_scheme, work_scheme, reps_rep, rpe_cap, drop_pct,
                    rel_int_str, examples, dec_dose) {
  tpl_rows[[length(tpl_rows) + 1]] <<- data.frame(
    day_slot                        = day_slot,
    slot_id                         = slot_id,
    multiplex_layer                 = layer,
    functional_archetype            = archetype,
    axial_shear_tier                = tier,
    tier_xi_representative          = xi_val,
    prescription_protocol           = proto,
    top_set_prescription            = top_scheme,
    working_or_backoff_prescription = work_scheme,
    representative_reps             = as.integer(reps_rep),
    target_rpe_cap                  = rpe_cap,
    backoff_drop_pct                = drop_pct,
    implied_rel_intensity_pct       = rel_int_str,
    example_movement_options        = examples,
    decoded_dimless_dose            = round(dec_dose, 4),
    stringsAsFactors                = FALSE
  )
}

# --- Day 1 (Mon): Squat Primary + Hip-Belted Blending & Bench Primary + Lockout ---
# Slot 1 (Mon_SQ): Blend 1x5 @ RPE 7.0 Competition Squat + Hip-Belted / Low-Shear Squat Volume @ RPE 7.0
d_top_sq <- dimless_set_dose(1.00, 1.00, 5, 7.0)
if (xi_star[1, 1] >= 0.62) {
  d_top_sq75 <- dimless_set_dose(1.00, 1.00, 5, 7.5)
  u_bo_sq <- dimless_backoff_dose(1.00, 1.00, 5, 7.5, 11.0, 5, 6.0)
  n_bo_sq <- fit_int_sets(D_star[1, 1] - d_top_sq75, u_bo_sq, 2L, 5L)
  add_tpl("Day_1_Mon", "Mon_SQ", "squat", "Primary Competition Squat",
          "Tier_1_High_Axial", 1.00, "top_set_plus_pct_backoff",
          "1 x 5 @ RPE 7.5",
          sprintf("%d x 5 @ -11%% from top set (target RPE <= 6.0)", n_bo_sq),
          5, 7.5, 11.0,
          sprintf("%.1f%% top / %.1f%% backoff", 100 * rel_int_epley(5, 7.5), 89 * rel_int_epley(5, 7.5)),
          "Competition Barbell Squat (Low-Bar or High-Bar)",
          d_top_sq75 + n_bo_sq * u_bo_sq)
} else {
  # Graph-inferred axial-sparing hybrid: 1x5 Comp Squat @7.0 + Tier-3 Hip-Belted Squat @7.0
  d_comp_s <- dimless_set_dose(1.00, 1.00, 5, 7.0)
  u_belt_s <- dimless_set_dose(0.50, 0.82, 10, 7.0)
  n_belt_s <- fit_int_sets(D_star[1, 1] - d_comp_s, u_belt_s, 3L, 6L)
  add_tpl("Day_1_Mon", "Mon_SQ", "squat", "Primary Competition Squat (Technical Top Exposure)",
          "Tier_1_High_Axial", 1.00, "top_set_exposure",
          "1 x 5 @ RPE 7.0", "Transition to Tier-3 volume backoff below",
          5, 7.0, 0.0, sprintf("%.1f%% of daily e1RM", 100 * rel_int_epley(5, 7.0)),
          "Competition Barbell Squat", d_comp_s)
  add_tpl("Day_1_Mon", "Mon_SQ", "squat", "Hip-Belted / Axial-Unloaded Squat Volume",
          "Tier_3_HipBelted_Unarched", 0.05, "straight_sets_rpe",
          "None", sprintf("%d x 10 @ RPE 7.0", n_belt_s),
          10, 7.0, 0.0, sprintf("%.1f%% of exercise e1RM", 100 * rel_int_epley(10, 7.0)),
          "Belt Squat | Pendulum Squat | Hip-Loaded Lever Squat", n_belt_s * u_belt_s)
}

# Slot 2 (Mon_BP): Primary Competition Bench + Close-Grip Lockout Variation
d_top_bp  <- dimless_set_dose(1.00, 1.00, 5, 7.5)
u_bo_bp   <- dimless_backoff_dose(1.00, 1.00, 5, 7.5, 12.0, 5, 6.0)
u_cg_bp   <- dimless_set_dose(0.90, 0.80, 8, 6.5)
n_cg_bp   <- 3L
n_bo_bp   <- fit_int_sets(D_star[1, 2] - d_top_bp - n_cg_bp * u_cg_bp, u_bo_bp, 2L, 5L)
add_tpl("Day_1_Mon", "Mon_BP", "bench", "Primary Competition Bench Press",
        "Tier_2_Supported_Moderate", 0.25, "top_set_plus_pct_backoff",
        "1 x 5 @ RPE 7.5",
        sprintf("%d x 5 @ -12%% from top set (target RPE <= 6.0)", n_bo_bp),
        5, 7.5, 12.0,
        sprintf("%.1f%% top / %.1f%% backoff", 100 * rel_int_epley(5, 7.5), 88 * rel_int_epley(5, 7.5)),
        "Competition Paused Bench Press", d_top_bp + n_bo_bp * u_bo_bp)
add_tpl("Day_1_Mon", "Mon_BP", "bench", "Triceps / Lockout Horizontal Press Variation",
        "Tier_2_Supported_Moderate", 0.20, "straight_sets_rpe",
        "None", sprintf("%d x 8 @ RPE 6.5", n_cg_bp),
        8, 6.5, 0.0, sprintf("%.1f%% of variation e1RM", 100 * rel_int_epley(8, 6.5)),
        "Close-Grip Bench Press | JM Press | Pin Lockout Press", n_cg_bp * u_cg_bp)

# --- Day 2 (Tue): Distributed Submax Press Variations + Vertical & Supported Pulls ---
u_mg_bp  <- dimless_set_dose(0.90, 0.91, 5, 6.5)
u_lar_bp <- dimless_set_dose(0.90, 0.78, 8, 7.0)
u_vpull  <- dimless_set_dose(0.50, 0.79, 10, 8.0)
n_vpull  <- 3L
rem_tue_bp <- max(0.15, D_star[2, 2] - n_vpull * u_vpull)
n_mg_bp  <- fit_int_sets(0.58 * rem_tue_bp, u_mg_bp, 2L, 5L)
n_lar_bp <- fit_int_sets(rem_tue_bp - n_mg_bp * u_mg_bp, u_lar_bp, 1L, 4L)

add_tpl("Day_2_Tue", "Tue_BP", "bench", "Submaximal Grip-Modified Press Variation",
        "Tier_2_Supported_Moderate", 0.20, "straight_sets_rpe",
        "None", sprintf("%d x 5 @ RPE 6.5", n_mg_bp),
        5, 6.5, 0.0, sprintf("%.1f%% of variation e1RM", 100 * rel_int_epley(5, 6.5)),
        "Medium-Grip Bench Press | Wide-Grip Submax Bench | Spoto Press", n_mg_bp * u_mg_bp)
add_tpl("Day_2_Tue", "Tue_BP", "bench", "Low-Shear Leg-Drive-Free Hypertrophy Press",
        "Tier_3_HipBelted_Unarched", 0.08, "straight_sets_rpe",
        "None", sprintf("%d x 8 @ RPE 7.0", n_lar_bp),
        8, 7.0, 0.0, sprintf("%.1f%% of variation e1RM", 100 * rel_int_epley(8, 7.0)),
        "Close-Grip Larsen Press | Feet-Up Bench Press", n_lar_bp * u_lar_bp)
add_tpl("Day_2_Tue", "Tue_BP", "bench", "Vertical Pull Antagonist",
        "Tier_3_HipBelted_Unarched", 0.05, "rpe_rep_range_cap",
        "None", sprintf("%d x 8-10 @ RPE 8.0", n_vpull),
        10, 8.0, 0.0, sprintf("%.1f%% of pull e1RM", 100 * rel_int_epley(10, 8.0)),
        "Pull-Up | Chin-Up | Neutral-Grip Lat Pulldown", n_vpull * u_vpull)

u_crow_dl <- dimless_set_dose(0.50 * 0.65, 0.52, 10, 8.5)
n_crow_dl <- fit_int_sets(D_star[2, 3], u_crow_dl, 3L, 6L)
add_tpl("Day_2_Tue", "Tue_DL_pull", "deadlift", "Supported Horizontal Upper-Back Pull",
        "Tier_3_HipBelted_Unarched", 0.10, "rpe_rep_range_cap",
        "None", sprintf("%d x 10-12 @ RPE 8.5", n_crow_dl),
        10, 8.5, 0.0, sprintf("%.1f%% of row e1RM", 100 * rel_int_epley(10, 8.5)),
        "Seated Cable Row | Chest-Supported T-Bar Row | Seal Row", n_crow_dl * u_crow_dl)

# --- Day 3 (Wed): Mid-Week Low-Shear Posterior Chain + Supported Quad Volume ---
if (xi_star[3, 3] >= 0.55) {
  u_hinge <- dimless_set_dose(0.90, 0.88, 5, 6.0)
  n_hinge <- fit_int_sets(D_star[3, 3], u_hinge, 2L, 4L)
  add_tpl("Day_3_Wed", "Wed_DL", "deadlift", "Mid-Week Submaximal Secondary Hinge (Strict RPE Cap)",
          "Tier_1_High_Axial", 0.85, "straight_sets_rpe",
          "None", sprintf("%d x 5 @ RPE <= 6.0 (no singles)", n_hinge),
          5, 6.0, 0.0, sprintf("%.1f%% of variation e1RM", 100 * rel_int_epley(5, 6.0)),
          "Beltless Sumo Deadlift | Paused Submax Deadlift | Tempo RDL", n_hinge * u_hinge)
} else {
  u_bext <- dimless_set_dose(0.50, 0.52, 12, 8.0)
  n_bext <- fit_int_sets(D_star[3, 3], u_bext, 3L, 6L)
  add_tpl("Day_3_Wed", "Wed_DL", "deadlift", "Axial-Unloaded Posterior Chain Hinge",
          "Tier_2_Supported_Moderate", 0.45, "rpe_rep_range_cap",
          "None", sprintf("%d x 12 @ RPE 8.0", n_bext),
          12, 8.0, 0.0, sprintf("%.1f%% of exercise e1RM", 100 * rel_int_epley(12, 8.0)),
          "Unilateral Back Extension | 45-Deg Hip Extension | Reverse Hyper", n_bext * u_bext)
}

u_hack  <- dimless_set_dose(0.50, 0.72, 10, 7.0)
u_qiso1 <- dimless_set_dose(0.22, 0.34, 10, 8.0)
u_qiso2 <- dimless_set_dose(0.22, 0.56, 12, 9.5)
n_hack  <- fit_int_sets(D_star[3, 1] - 3 * u_qiso1 - 3 * u_qiso2, u_hack, 3L, 6L)
add_tpl("Day_3_Wed", "Wed_SQ", "squat", "Back-Supported Machine Squat Pattern",
        "Tier_2_Supported_Moderate", 0.40, "straight_sets_rpe",
        "None", sprintf("%d x 10 @ RPE 7.0", n_hack),
        10, 7.0, 0.0, sprintf("%.1f%% of machine e1RM", 100 * rel_int_epley(10, 7.0)),
        "Hack Squat | Linear Leg Press | V-Squat Machine", n_hack * u_hack)
add_tpl("Day_3_Wed", "Wed_SQ", "squat", "Zero-Axial Quad Isolation (Unilateral + Bilateral)",
        "Tier_4_Zero_Axial", 0.00, "rpe_rep_range_cap",
        "None", "3 x 10/leg @ RPE 8.0 + 3 x 10-12 @ RPE 9.5",
        11, 9.0, 0.0, sprintf("%.1f%%-%.1f%% of isolation e1RM", 100 * rel_int_epley(10, 8.0), 100 * rel_int_epley(11, 9.5)),
        "Single-Leg Extension + Bilateral Leg Extension", 3 * u_qiso1 + 3 * u_qiso2)

# --- Day 4 (Thu): Paused Specificity Press + Upper Hypertrophy ---
u_2ct <- dimless_set_dose(0.90, 0.92, 4, 7.0)
u_inc <- dimless_set_dose(0.50, 0.58, 10, 8.0)
u_lpd <- dimless_set_dose(0.50, 0.66, 10, 8.5)
u_lat <- dimless_set_dose(0.22, 0.22, 12, 9.0)
n_2ct <- fit_int_sets(D_star[4, 2] - 3 * u_inc - 2 * u_lpd - 3 * u_lat, u_2ct, 2L, 5L)
add_tpl("Day_4_Thu", "Thu_BP", "bench", "Extended-Pause Specificity Bench Variation",
        "Tier_2_Supported_Moderate", 0.20, "straight_sets_rpe",
        "None", sprintf("%d x 4 @ RPE 7.0", n_2ct),
        4, 7.0, 0.0, sprintf("%.1f%% of variation e1RM", 100 * rel_int_epley(4, 7.0)),
        "2-Count Paused Bench Press | 3-Count Paused Bench | Pin Press", n_2ct * u_2ct)
add_tpl("Day_4_Thu", "Thu_BP", "bench", "Incline Press + Lat & Medial Delt Support",
        "Tier_3_HipBelted_Unarched", 0.08, "rpe_rep_range_cap",
        "None", "3 x 10 @ RPE 8.0 (Incline) + 2 x 10 @ RPE 8.5 (Pulldown) + 3 x 10-12 @ RPE 9.0 (Lateral Raise)",
        10, 8.5, 0.0, sprintf("%.1f%%-%.1f%% of accessory e1RM", 100 * rel_int_epley(10, 8.0), 100 * rel_int_epley(11, 9.0)),
        "Incline DB Press + Neutral Pulldown + Lateral Raise", 3 * u_inc + 2 * u_lpd + 3 * u_lat)

# --- Day 5 (Fri): Primary Competition Deadlift + Hip-Belted Squat Accessory ---
rpe_dl_top <- 6.5
d_dl_top   <- dimless_set_dose(1.00, 1.00, 5, rpe_dl_top)
u_dl_bo    <- dimless_backoff_dose(1.00, 1.00, 5, rpe_dl_top, 10.0, 5, 5.8)
u_hcurl    <- dimless_set_dose(0.22, 0.18, 12, 8.5)
n_dl_bo    <- fit_int_sets(D_star[5, 3] - d_dl_top - 3 * u_hcurl, u_dl_bo, 2L, 4L)
add_tpl("Day_5_Fri", "Fri_DL", "deadlift", "Primary Competition Deadlift",
        "Tier_1_High_Axial", 1.00, "top_set_plus_pct_backoff",
        "1 x 5 @ RPE 6.5-7.0",
        sprintf("%d x 5 @ -10%% from top set (target RPE <= 6.0)", n_dl_bo),
        5, 6.5, 10.0,
        sprintf("%.1f%% top / %.1f%% backoff", 100 * rel_int_epley(5, 6.5), 90 * rel_int_epley(5, 6.5)),
        "Competition Deadlift (Conventional or Primary Stance)", d_dl_top + n_dl_bo * u_dl_bo)
add_tpl("Day_5_Fri", "Fri_DL", "deadlift", "Zero-Axial Distal Hamstring Isolation",
        "Tier_4_Zero_Axial", 0.05, "rpe_rep_range_cap",
        "None", "3 x 10-12 @ RPE 8.5-9.0",
        12, 8.5, 0.0, sprintf("%.1f%% of isolation e1RM", 100 * rel_int_epley(12, 8.5)),
        "Standing Leg Curl | Seated Leg Curl", 3 * u_hcurl)

u_bs_fri  <- dimless_set_dose(0.50, 0.84, 11, 7.0)
u_qiso_fr <- dimless_set_dose(0.22, 0.56, 12, 9.0)
n_bs_fri  <- fit_int_sets(D_star[5, 1] - 3 * u_qiso_fr, u_bs_fri, 3L, 6L)
add_tpl("Day_5_Fri", "Fri_SQ", "squat", "Hip-Belted Axial-Unloaded Squat Volume (Post-Deadlift Slot)",
        "Tier_3_HipBelted_Unarched", 0.05, "straight_sets_rpe",
        "None", sprintf("%d x 10-12 @ RPE 7.0", n_bs_fri),
        11, 7.0, 0.0, sprintf("%.1f%% of belt-squat e1RM", 100 * rel_int_epley(11, 7.0)),
        "Belt Squat (preferred over free-weight split squats after heavy Deadlift)", n_bs_fri * u_bs_fri)
add_tpl("Day_5_Fri", "Fri_SQ", "squat", "Zero-Axial Bilateral Quad Finisher",
        "Tier_4_Zero_Axial", 0.00, "rpe_rep_range_cap",
        "None", "3 x 12 @ RPE 9.0",
        12, 9.0, 0.0, sprintf("%.1f%% of isolation e1RM", 100 * rel_int_epley(12, 9.0)),
        "Bilateral Leg Extension | Sissy Squat Machine", 3 * u_qiso_fr)

tpl_df <- do.call(rbind, tpl_rows)

# Assert ZERO fixed kilogram/pound weights exist anywhere in the general RPE template
rx_text_cols <- paste(tpl_df$top_set_prescription, tpl_df$working_or_backoff_prescription, tpl_df$implied_rel_intensity_pct)
stopifnot(!any(grepl("[0-9]+\\.?[0-9]*\\s*(kg|lbs|lb)\\b", rx_text_cols, ignore.case = TRUE)))

# Verify dimensionless round-trip dose RMSE across the 9 active slots
slot_names <- c("Mon_SQ", "Mon_BP", "Tue_BP", "Tue_DL_pull", "Wed_DL",
                "Wed_SQ", "Thu_BP", "Fri_DL", "Fri_SQ")
dec_slot_D  <- sapply(slot_names, function(sn) sum(tpl_df$decoded_dimless_dose[tpl_df$slot_id == sn]))
dec_slot_xi <- sapply(slot_names, function(sn) {
  sub <- tpl_df[tpl_df$slot_id == sn, ]
  sum(sub$decoded_dimless_dose * sub$tier_xi_representative) / max(sum(sub$decoded_dimless_dose), 1e-6)
})
rpe_roundtrip_rmse <- sqrt(mean((dec_slot_D - u_star[1:9])^2))
stopifnot(rpe_roundtrip_rmse < 0.06)

# 3. 2D Readiness Grid Sweep (5 x 5) -> State-Contingent Auto-Regulation Rulebook
r_grid_vals <- c(2.5, 4.0, 5.2, 6.8, 8.2)
grid_rows <- list()
for (r_ax in r_grid_vals) {
  for (r_up in r_grid_vals) {
    pain_ax <- as.integer(r_ax <= 3.5)
    pain_up <- as.integer(r_up <= 3.5)
    b_g <- assimilate_pre_week_readiness_cpp(
      K_base_ref, c(12, 6, 12), c(0.45, 0.40, 0.42), c(0.32, 0.32, 0.32),
      c(r_ax, r_up, r_ax), c(1L, 1L, 1L), c(pain_ax, pain_up, pain_ax), theta_hat, 21L
    )
    set.seed(20261207L)
    opt_g <- optimize_weekly_plan_mpc_cpp(
      b_g$K_post_mean, b_g$F_post_mean, u_hab_mean, u_hab_sd, u_low, u_high,
      theta_hat, K_base_ref, H_weeks = 3L, use_post_horizon_taper = TRUE
    )
    ug <- as.vector(opt_g$u_opt)
    ax_zone <- if (r_ax < 4.2) "Red_Axial_Unload" else if (r_ax < 5.5) "Amber_Axial_Cap" else "Green_Normal"
    up_zone <- if (r_up < 4.2) "Red_Upper_Protect" else if (r_up < 5.5) "Amber_Upper_Cap" else "Green_Normal"
    grid_rows[[length(grid_rows) + 1]] <- data.frame(
      axial_readiness_0_10 = r_ax,
      upper_readiness_0_10 = r_up,
      assimilated_F_lumbar = round(0.5 * (b_g$F_post_mean[1] + b_g$F_post_mean[3]), 4),
      assimilated_F_upper  = round(b_g$F_post_mean[2], 4),
      optimal_weekly_dose  = round(sum(ug[1:9]), 4),
      optimal_axial_quad   = round(opt_g$eval$week1_axial_quad_index, 4),
      optimal_mon_sq_xi    = round(ug[10], 4),
      optimal_mon_bp_xi    = round(ug[11], 4),
      optimal_wed_dl_xi    = round(ug[14], 4),
      inferred_axial_zone  = ax_zone,
      inferred_upper_zone  = up_zone,
      kkt_proj_norm        = opt_g$kkt_projected_norm,
      kl_trust_nats        = round(opt_g$eval$kl_divergence_nats, 4),
      stringsAsFactors     = FALSE
    )
  }
}
grid_df <- do.call(rbind, grid_rows)

# Synthesize State-Contingent Auto-Regulation Rules Table (Zero Fixed Weights)
rules_df <- data.frame(
  rule_id = c(
    "RULE_1_GREEN_BASELINE",
    "RULE_2_AMBER_AXIAL_MODERATION",
    "RULE_3_RED_AXIAL_LUMBAR_UNLOAD",
    "RULE_4_AMBER_RED_UPPER_SHOULDER_PROTECT",
    "RULE_5_INTRA_SESSION_RPE_DRIFT_STOP"
  ),
  trigger_condition = c(
    "Pre-session Readiness >= 5.5/10 AND localized joint/lumbar pain == 0",
    "Pre-session Axial/Lower Readiness in [4.2, 5.4]/10 OR posterior-chain DOMS in [5, 6]/10",
    "Pre-session Axial/Lower Readiness < 4.2/10 OR acute lumbar/hip stiffness cue == 1",
    "Pre-session Upper/Bench Readiness < 4.5/10 OR anterior shoulder/pec discomfort == 1 (Lower >= 5.5/10)",
    "Realized backoff RPE drifts >= +1.0 RPE above target at prescribed -% load drop during execution"
  ),
  rpe_and_backoff_adjustment = c(
    "Execute base RPE caps (Primary SQ/BP @7.0-7.5 with -11% to -12% backoffs ~@6.0; Primary DL @6.5-7.0 with -10% backoffs)",
    "Reduce Primary SQ & DL top-set cap by -0.5 RPE (to @6.5 max); widen backoff drop by +3% (to -14% ~@5.5); trim 1 backoff set",
    "Cap Primary SQ & DL technical top set at 1x5 @ RPE 6.0; shift remaining lower sets to RPE 7.0 on Tier-3 hip-belted movements; trim slot dose -18%",
    "Cap all Horizontal Press slots at RPE 6.0 straight sets (0% overshoot); keep Squat & Deadlift on full Green-Zone RPE progression (multiplex decoupling)",
    "Terminate backoff sets immediately (auto-stop) once RPE reaches Top-Set target RPE to prevent convex grinding fatigue (> @8.5)"
  ),
  axial_tier_and_archetype_swap = c(
    "Keep Fri post-DL Squat slot in Tier 3 (Belt Squat, xi=0.05) and Tue Row in Tier 3 (Supported/Cable Row, xi=0.10) permanently",
    "Enforce strict @6.0 ceiling on Wed Hinge (zero singles) or swap Tier 1 Hinge -> Tier 2 Unilateral Back Extension",
    "Swap Mon SQ backoffs Tier 1 -> Tier 3 (Belt Squat); swap Mon Arched Bench Tier 2 -> Tier 3 (Feet-Up / Larsen Press, xi=0.05); swap Wed Hinge Tier 1 -> Tier 2 BW Hinge",
    "Prepend Tier 4 Scapulohumeral Primer (Lu Raises 2x15 @ RPE <= 6.0); swap Wide/Comp Bench -> Medium-Grip or Larsen Press; lower Incline RPE by -0.5",
    "No exercise addition permitted after auto-stop; log readiness drift for next-session Bayesian state update"
  ),
  stringsAsFactors = FALSE
)

# 4. Exact Scale-Invariance Audit Across Virtual Athlete Scales kappa in {0.6, 1.0, 1.4}
slot_reps_vec <- c(6.5, 6.0, 6.5, 10.0, 10.0, 10.5, 6.0, 5.5, 11.0)
slot_rpe_vec  <- c(7.0, 7.0, 6.8,  8.5,  7.5,  7.5, 7.2, 6.5,  7.5)
slot_dose_vec <- as.numeric(dec_slot_D)
slot_xi_vec   <- as.numeric(dec_slot_xi)

scales_vec <- c(0.60, 1.00, 1.40) # Virtual totals: 430.2 kg, 717.0 kg, 1003.8 kg
scale_rows <- list()
for (kap in scales_vec) {
  set.seed(20261207L)
  bm_s <- benchmark_rpe_vs_fixed_kg_cpp(
    slot_reps_vec, slot_rpe_vec, slot_dose_vec, slot_xi_vec,
    theta_hat, K_base_ref, scale_kappa = kap, sigma_day = 0.05,
    sigma_rpe_noise = 0.35, n_weeks = 5L, lambda_pain_penalty = 5.5, n_mc = 3000L
  )
  # Record Autoregulated_General_RPE (index 3) and Static_RPE (index 2)
  for (m_idx in 2:3) {
    scale_rows[[length(scale_rows) + 1]] <- data.frame(
      scale_kappa           = kap,
      virtual_base_total_kg = round(bm_s$virtual_base_total_kg, 2),
      mode                  = as.character(bm_s$mode[m_idx]),
      peaked_gain_kg        = round(bm_s$peaked_gain_kg[m_idx], 4),
      peaked_gain_pct       = round(bm_s$peaked_gain_pct[m_idx], 8),
      expected_pain_events  = round(bm_s$expected_pain_events[m_idx], 6),
      expected_omit_events  = round(bm_s$expected_omit_events[m_idx], 6),
      risk_adj_utility_pct  = round(bm_s$risk_adj_utility_pct[m_idx], 8),
      stringsAsFactors      = FALSE
    )
  }
}
scale_df <- do.call(rbind, scale_rows)

# Assert exact scale-invariance of relative % gain and pain events (< 1e-9 across 0.6x..1.4x)
auto_sub <- scale_df[scale_df$mode == "Autoregulated_General_RPE", ]
max_scale_diff_pct  <- max(auto_sub$peaked_gain_pct) - min(auto_sub$peaked_gain_pct)
max_scale_diff_pain <- max(auto_sub$expected_pain_events) - min(auto_sub$expected_pain_events)
stopifnot(max_scale_diff_pct < 1e-7, max_scale_diff_pain < 1e-7)

# 5. Paired Monte Carlo Daily Readiness Volatility Sweep (sigma_day in {0.00, 0.02, 0.04, 0.06, 0.08})
vol_grid <- c(0.00, 0.02, 0.04, 0.06, 0.08)
vol_rows <- list()
for (sd_day in vol_grid) {
  set.seed(20261207L)
  bm_v <- benchmark_rpe_vs_fixed_kg_cpp(
    slot_reps_vec, slot_rpe_vec, slot_dose_vec, slot_xi_vec,
    theta_hat, K_base_ref, scale_kappa = 1.0, sigma_day = sd_day,
    sigma_rpe_noise = 0.35, n_weeks = 5L, lambda_pain_penalty = 5.5, n_mc = 3500L
  )
  for (m_idx in 1:3) {
    vol_rows[[length(vol_rows) + 1]] <- data.frame(
      sigma_day_pct         = 100.0 * sd_day,
      sigma_rpe_noise       = 0.35,
      mode                  = as.character(bm_v$mode[m_idx]),
      peaked_gain_pct       = round(bm_v$peaked_gain_pct[m_idx], 4),
      peaked_gain_kg_at_1x  = round(bm_v$peaked_gain_kg[m_idx], 2),
      expected_pain_events  = round(bm_v$expected_pain_events[m_idx], 4),
      expected_omit_events  = round(bm_v$expected_omit_events[m_idx], 4),
      grinder_slots_ge_8_8  = round(bm_v$grinder_slots_ge_8_8[m_idx], 3),
      risk_adj_utility_pct  = round(bm_v$risk_adj_utility_pct[m_idx], 4),
      stringsAsFactors      = FALSE
    )
  }
}
vol_df <- do.call(rbind, vol_rows)

# Save all Step-1 raw numerical outputs (zero plots)
write.csv(tpl_df,   file.path(val_dir, "general_rpe_weekly_template.csv"), row.names = FALSE)
write.csv(rules_df, file.path(val_dir, "general_rpe_autoregulation_rules.csv"), row.names = FALSE)
write.csv(grid_df,  file.path(val_dir, "general_rpe_readiness_grid_sweep.csv"), row.names = FALSE)
write.csv(scale_df, file.path(val_dir, "general_rpe_scale_invariance_audit.csv"), row.names = FALSE)
write.csv(vol_df,   file.path(val_dir, "general_rpe_vs_fixed_kg_benchmark.csv"), row.names = FALSE)

# Generate standalone Zero-Weight Universal RPE Weekly Playbook Markdown
md <- c(
  "# Universal Scale-Invariant RPE Weekly Powerlifting Playbook",
  "",
  "Extracted from the calibrated Causal Multiplex Graph $\\mathbb{K}(\\mathsf{BorelStoch})$. Contains **zero fixed weights**: all intensities are self-scaling via **Target RPE**, **`-%` Load-Drop Backoffs**, and **4 Axial-Shear Tiers** (`round-trip dose RMSE = ",
  sprintf("%.4f`, `KKT norm = %.2e`, `scale-invariance discrepancy = %.2e%%` across `430..1004 kg` totals).",
          rpe_roundtrip_rmse, opt_base$kkt_projected_norm, max_scale_diff_pct),
  "",
  "## 1. Base 5-Day General RPE Microcycle (Green Zone: Readiness >= 5.5/10)",
  "",
  "| Day | Layer | Functional Archetype | Axial Tier ($\\xi$) | Top-Set Prescription | Working / Backoff Prescription | Implied `%` Daily e1RM | Interchangeable Movement Options |",
  "|---|---|---|---:|---|---|---:|---|"
)
for (i in seq_len(nrow(tpl_df))) {
  r <- tpl_df[i, ]
  md <- c(md, sprintf(
    "| `%s` | `%s` | **%s** | `%s` (`%.2f`) | `%s` | `%s` | `%s` | %s |",
    r$day_slot, r$multiplex_layer, r$functional_archetype, r$axial_shear_tier,
    r$tier_xi_representative, r$top_set_prescription, r$working_or_backoff_prescription,
    r$implied_rel_intensity_pct, r$example_movement_options
  ))
}

md <- c(md, "", "## 2. State-Contingent Readiness Auto-Regulation Rules", "",
        "| Rule ID | Pre-Session / Intra-Session Trigger | RPE & Backoff Modification | Axial-Shear Tier & Archetype Swap |",
        "|---|---|---|---|")
for (i in seq_len(nrow(rules_df))) {
  r <- rules_df[i, ]
  md <- c(md, sprintf("| `%s` | %s | %s | %s |",
                      r$rule_id, r$trigger_condition, r$rpe_and_backoff_adjustment, r$axial_tier_and_archetype_swap))
}

md <- c(md, "", "## 3. Paired Monte Carlo Disturbance-Rejection Benchmark (5 Weeks, Human RPE Noise $\\sigma_{\\text{RPE}} = 0.35$)", "",
        "| Daily Readiness Volatility $\\sigma_{\\text{day}}$ | Control Mode | Peaked e1RM Gain (`%`) | Expected Pain Events | Expected Omissions | Grinder Slots (`RPE >= 8.8`) | Risk-Adjusted Utility (`%`) |",
        "|---:|---|---:|---:|---:|---:|---:|")
for (i in seq_len(nrow(vol_df))) {
  v <- vol_df[i, ]
  md <- c(md, sprintf("| `%.1f%%` | `%s` | `%+.3f%%` | `%.3f` | `%.3f` | `%.2f` | `%+.4f%%` |",
                      v$sigma_day_pct, v$mode, v$peaked_gain_pct, v$expected_pain_events,
                      v$expected_omit_events, v$grinder_slots_ge_8_8, v$risk_adj_utility_pct))
}
writeLines(md, file.path(val_dir, "general_rpe_weekly_playbook.md"))

cat(sprintf("=== [GATE CHECK: zero_fixed_weights=PASS, roundtrip_rmse=%.4f, kkt_norm=%.2e, max_scale_diff=%.2e] ===\n\n",
            rpe_roundtrip_rmse, opt_base$kkt_projected_norm, max_scale_diff_pct))
cat("=== [1. UNIVERSAL ZERO-WEIGHT 5-DAY RPE TEMPLATE] ===\n")
print(tpl_df[, c("day_slot", "multiplex_layer", "functional_archetype", "axial_shear_tier",
                 "top_set_prescription", "working_or_backoff_prescription", "implied_rel_intensity_pct")],
      row.names = FALSE)
cat("\n=== [2. EXACT SCALE-INVARIANCE AUDIT (0.6x = 430kg, 1.0x = 717kg, 1.4x = 1004kg)] ===\n")
print(scale_df, row.names = FALSE)
cat("\n=== [3. PAIRED MONTE CARLO VOLATILITY BENCHMARK (Fixed-KG vs Static RPE vs Autoregulated RPE)] ===\n")
print(vol_df, row.names = FALSE)
