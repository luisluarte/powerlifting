#!/usr/bin/env Rscript
# Objective 2 Sufficiency & 3-Layer Multiplex Verification Script (S1-S3)
# Read-only against data/chat.txt, data/powerlifting.sqlite, data/processed/*, data/lexicon/*
# Writes: data/validation/sufficiency_report.json, figures/*.png

suppressPackageStartupMessages({
  library(DBI)
  library(RSQLite)
  library(dplyr)
  library(igraph)
  library(tidygraph)
  library(jsonlite)
  library(ggplot2)
  library(readr)
})

# Guard against stray Rplots.pdf in repository root
options(device = function(...) png(tempfile(fileext = ".png")))

EXPECTED_CHAT_SHA256 <- "403d2de003a7bae17074297418d22ffd20e1a0ea662af5af9a8db827234322cf"
EXPECTED_CHAT_LINES <- 429L
EXPECTED_CHAT_BYTES <- 18528L

REQUIRED_TABLES <- c(
  "participants",
  "messages",
  "sessions",
  "movements_lexicon",
  "lift_entries",
  "lift_sets",
  "subjective_annotations",
  "multiplex_weekly_layers",
  "multiplex_cross_layer_edges"
)

sort_keys_rec <- function(x) {
  if (is.list(x) && !is.null(names(x))) {
    nms <- sort(names(x))
    out <- lapply(x[nms], sort_keys_rec)
    names(out) <- nms
    return(out)
  }
  if (is.list(x)) {
    return(lapply(x, sort_keys_rec))
  }
  x
}

write_sorted_json <- function(obj, path) {
  dir.create(dirname(path), recursive = TRUE, showWarnings = FALSE)
  sorted <- sort_keys_rec(obj)
  txt <- toJSON(sorted, auto_unbox = TRUE, pretty = TRUE, null = "null")
  writeLines(c(txt), con = path, useBytes = TRUE)
}

run_mcp_python <- function(py_code) {
  out <- system2(
    "/usr/bin/uv",
    args = c("run", "--with", shQuote("mcp<2"), "python3", "-c", shQuote(py_code)),
    stdout = TRUE,
    stderr = TRUE
  )
  status <- attr(out, "status")
  if (!is.null(status) && status != 0L) {
    stop(paste("MCP command failed:", paste(out, collapse = "\n")))
  }
  fromJSON(paste(out, collapse = "\n"), simplifyVector = TRUE)
}

# 1. Verify data/chat.txt via MCP verify_chat_integrity
chat_res <- run_mcp_python(
  "import sys; sys.path.insert(0, '.agents/mcp'); import powerlifting_log_mcp as m; print(m.verify_chat_integrity())"
)
chat_ok <- isTRUE(chat_res$status == "PASS") &&
  identical(as.integer(chat_res$line_count), EXPECTED_CHAT_LINES) &&
  identical(as.integer(chat_res$byte_count), EXPECTED_CHAT_BYTES) &&
  identical(as.character(chat_res$sha256), EXPECTED_CHAT_SHA256)

# 2. Connect to Run A SQLite database
db_path <- "data/powerlifting.sqlite"
if (!file.exists(db_path)) {
  stop(paste("Missing SQLite database:", db_path))
}
con <- dbConnect(RSQLite::SQLite(), db_path)
on.exit(dbDisconnect(con), add = TRUE)

dbExecute(con, "PRAGMA foreign_keys = ON;")
fk_enabled <- as.integer(dbGetQuery(con, "PRAGMA foreign_keys;")[[1]][1])
integrity_check <- as.character(dbGetQuery(con, "PRAGMA integrity_check;")[[1]][1])
fk_violations_df <- dbGetQuery(con, "PRAGMA foreign_key_check;")
fk_violations <- nrow(fk_violations_df)

table_list_df <- dbGetQuery(con, "PRAGMA table_list;") %>%
  filter(type == "table", !grepl("^sqlite_", name))
missing_tables <- setdiff(REQUIRED_TABLES, table_list_df$name)
non_strict_tables <- table_list_df %>%
  filter(name %in% REQUIRED_TABLES, strict != 1L) %>%
  pull(name)

# 3. Verify 1:1 SQLite-to-CSV parity across all 9 tables
csv_parity_errors <- list()
for (tbl in REQUIRED_TABLES) {
  csv_path <- file.path("data/processed", paste0(tbl, ".csv"))
  if (!file.exists(csv_path)) {
    csv_parity_errors[[tbl]] <- "Missing CSV file"
    next
  }
  sql_df <- dbReadTable(con, tbl)
  csv_df <- readr::read_csv(
    csv_path,
    col_types = cols(.default = col_character()),
    na = character(),
    show_col_types = FALSE,
    progress = FALSE
  )
  if (!identical(colnames(sql_df), colnames(csv_df))) {
    csv_parity_errors[[tbl]] <- "Column names or order mismatch"
    next
  }
  if (nrow(sql_df) != nrow(csv_df)) {
    csv_parity_errors[[tbl]] <- sprintf("Row count mismatch: SQL=%d, CSV=%d", nrow(sql_df), nrow(csv_df))
    next
  }
  # Compare cell values (SQLite NULL -> "", numeric equality within 1e-9)
  col_mismatches <- 0L
  for (cn in colnames(sql_df)) {
    s_vec <- sql_df[[cn]]
    c_vec <- csv_df[[cn]]
    for (idx in seq_along(s_vec)) {
      sv <- s_vec[idx]
      cv <- c_vec[idx]
      if (is.na(sv)) {
        if (!identical(cv, "")) col_mismatches <- col_mismatches + 1L
      } else if (is.numeric(sv)) {
        cv_num <- suppressWarnings(as.numeric(cv))
        if (is.na(cv_num) || abs(as.numeric(sv) - cv_num) > 1e-9) {
          col_mismatches <- col_mismatches + 1L
        }
      } else {
        if (!identical(as.character(sv), as.character(cv))) {
          col_mismatches <- col_mismatches + 1L
        }
      }
    }
  }
  if (col_mismatches > 0L) {
    csv_parity_errors[[tbl]] <- sprintf("%d cell mismatches", col_mismatches)
  }
}
csv_parity_ok <- (length(csv_parity_errors) == 0L)

# 4. Gate S1: Chronology, Timestamps & FK Integrity
participants_df <- dbReadTable(con, "participants")
messages_df <- dbReadTable(con, "messages")
sessions_df <- dbReadTable(con, "sessions") %>% arrange(session_id)

pii_map <- fromJSON("data/lexicon/participant_pii_map.json")
forbidden_names <- setdiff(names(pii_map$participants), "SYSTEM")
pii_leak_participants <- any(sapply(forbidden_names, function(nm) {
  any(grepl(nm, unlist(participants_df), fixed = TRUE))
}))

athlete_bw <- participants_df %>%
  filter(participant_token == "P_ATHLETE") %>%
  pull(baseline_bodyweight_kg)

session_count <- nrow(sessions_df)
week_count <- length(unique(sessions_df$program_week))
unresolved_timestamps <- sum(is.na(sessions_df$resolved_session_date) | sessions_df$resolved_session_date == "")
dates_vec <- sessions_df$resolved_session_date
monotonic_inversions <- if (length(dates_vec) > 1L) {
  sum(dates_vec[-1] <= dates_vec[-length(dates_vec)])
} else {
  0L
}

s11 <- sessions_df %>% filter(session_id == "S_11")
s21 <- sessions_df %>% filter(session_id == "S_21")
s11_ok <- nrow(s11) == 1L &&
  identical(s11$raw_explicit_date[1], "14-10") &&
  identical(s11$resolved_session_date[1], "2026-10-21") &&
  identical(s11$date_audit_flag[1], "typo_day_corrected")
s21_ok <- nrow(s21) == 1L &&
  identical(s21$raw_explicit_date[1], "04-10") &&
  identical(s21$resolved_session_date[1], "2026-11-04") &&
  identical(s21$date_audit_flag[1], "typo_month_corrected")

message_count <- nrow(messages_df)
s1_pass <- (
  fk_enabled == 1L &&
  integrity_check == "ok" &&
  fk_violations == 0L &&
  length(missing_tables) == 0L &&
  length(non_strict_tables) == 0L &&
  csv_parity_ok &&
  !pii_leak_participants &&
  session_count == 21L &&
  week_count == 5L &&
  unresolved_timestamps == 0L &&
  monotonic_inversions == 0L &&
  s11_ok && s21_ok &&
  message_count == 224L &&
  length(athlete_bw) == 1L && abs(athlete_bw[1] - 96.0) < 1e-9
)

# 5. Gate S2: Lexicon Coverage & Layer Assignment
movements_df <- dbReadTable(con, "movements_lexicon")
lift_entries_df <- dbReadTable(con, "lift_entries")

lexicon_count <- nrow(movements_df)
invalid_layer_entries <- lift_entries_df %>%
  filter(!(primary_multiplex_layer %in% c("squat", "bench", "deadlift")) | is.na(canonical_movement_id)) %>%
  nrow()

cov_res <- run_mcp_python(paste0(
  "import json, sqlite3, sys; sys.path.insert(0, '.agents/mcp'); ",
  "import powerlifting_log_mcp as m; ",
  "con = sqlite3.connect('data/powerlifting.sqlite'); ",
  "surfs = [r[0] for r in con.execute('SELECT DISTINCT raw_movement_text FROM lift_entries').fetchall()]; ",
  "con.close(); ",
  "tax = open('data/lexicon/movement_taxonomy.json', encoding='utf-8').read(); ",
  "alias = open('data/lexicon/alias_lookup.csv', encoding='utf-8').read(); ",
  "print(m.check_lexicon_coverage(tax, alias, surfs))"
))
unmapped_surfaces <- length(cov_res$unmapped_surfaces)

s2_pass <- (
  lexicon_count == 30L &&
  invalid_layer_entries == 0L &&
  identical(cov_res$status, "PASS") &&
  unmapped_surfaces == 0L
)

# 6. Gate S3: 3-Layer Multiplex Graph & Pain Adaptation
nodes_df <- dbReadTable(con, "multiplex_weekly_layers") %>%
  mutate(name = layer_week_id) %>%
  relocate(name) %>%
  arrange(program_week, multiplex_layer)

edges_df <- dbReadTable(con, "multiplex_cross_layer_edges") %>%
  mutate(
    from = paste0("W", program_week_from, "_", layer_from),
    to   = paste0("W", program_week_to, "_", layer_to)
  ) %>%
  relocate(from, to)

g_igraph <- graph_from_data_frame(d = edges_df, vertices = nodes_df, directed = TRUE)
g_tidy   <- as_tbl_graph(g_igraph)

vcount_val <- vcount(g_igraph)
ecount_val <- ecount(g_igraph)
intra_ecount <- sum(edges_df$edge_kind == "intra_layer_transition")
inter_ecount <- sum(edges_df$edge_kind == "inter_layer_coupling")
weak_comps <- igraph::components(g_igraph, mode = "weak")$no
isolated_vertices <- sum(igraph::degree(g_igraph, mode = "all") == 0)

w5_dl <- nodes_df %>% filter(layer_week_id == "W5_deadlift")
w5_sq <- nodes_df %>% filter(layer_week_id == "W5_squat")
w4_sq <- nodes_df %>% filter(layer_week_id == "W4_squat")
e_w5_sq_dl <- edges_df %>% filter(edge_id == "E_INTER_W5_squat_deadlift")

w5_dl_ok <- nrow(w5_dl) == 1L &&
  identical(w5_dl$layer_status[1], "omitted_pain_adaptation") &&
  is.na(w5_dl$top_set_e1rm_kg[1]) &&
  is.na(w5_dl$peak_load_kg[1]) &&
  identical(as.integer(w5_dl$intra_post_pain_flag[1]), 1L)

w5_sq_ok <- nrow(w5_sq) == 1L &&
  identical(as.integer(w5_sq$intra_post_pain_flag[1]), 1L) &&
  !is.na(w5_sq$pre_readiness_score[1]) &&
  w5_sq$pre_readiness_score[1] < w4_sq$pre_readiness_score[1]

e_w5_ok <- nrow(e_w5_sq_dl) == 1L &&
  identical(e_w5_sq_dl$coupling_mechanism[1], "lumbar_posterior_chain_pain")

s3_pass <- (
  vcount_val == 15L &&
  ecount_val == 27L &&
  intra_ecount == 12L &&
  inter_ecount == 15L &&
  weak_comps == 1L &&
  isolated_vertices == 0L &&
  inherits(g_tidy, "tbl_graph") &&
  w5_dl_ok &&
  w5_sq_ok &&
  e_w5_ok
)

# 7. Generate diagnostic plots under figures/ (closing all graphics devices cleanly)
dir.create("figures", recursive = TRUE, showWarnings = FALSE)

plot1_df <- nodes_df %>%
  mutate(
    layer_label = factor(multiplex_layer, levels = c("squat", "bench", "deadlift"),
                         labels = c("Squat", "Bench Press", "Deadlift")),
    status_label = ifelse(layer_status == "omitted_pain_adaptation",
                          "Omitted (Pain Adaptation)", "Observed")
  )

p1 <- ggplot(plot1_df, aes(x = program_week, y = total_tonnage_kg, fill = status_label)) +
  geom_col(alpha = 0.85, width = 0.65) +
  geom_line(
    data = plot1_df %>% filter(!is.na(top_set_e1rm_kg)),
    aes(x = program_week, y = top_set_e1rm_kg * 60, group = layer_label, color = "Top-Set e1RM (scaled x60)"),
    linewidth = 1.1,
    inherit.aes = FALSE
  ) +
  geom_point(
    data = plot1_df %>% filter(!is.na(top_set_e1rm_kg)),
    aes(x = program_week, y = top_set_e1rm_kg * 60, color = "Top-Set e1RM (scaled x60)"),
    size = 2.6,
    inherit.aes = FALSE
  ) +
  geom_text(
    data = plot1_df %>% filter(!is.na(top_set_e1rm_kg)),
    aes(x = program_week, y = top_set_e1rm_kg * 60, label = sprintf("%.1f kg", top_set_e1rm_kg)),
    vjust = -0.8, size = 3.0, color = "#1b263b", inherit.aes = FALSE
  ) +
  facet_wrap(~ layer_label, ncol = 3) +
  scale_fill_manual(values = c("Observed" = "#457b9d", "Omitted (Pain Adaptation)" = "#e63946")) +
  scale_color_manual(values = c("Top-Set e1RM (scaled x60)" = "#1d3557")) +
  scale_x_continuous(breaks = 1:5, labels = paste0("W", 1:5)) +
  scale_y_continuous(
    name = "Total Tonnage (kg)",
    sec.axis = sec_axis(~ . / 60, name = "Top-Set e1RM (kg)")
  ) +
  labs(
    title = "3-Layer Multiplex Weekly Workload & Primary Lift e1RM (Weeks 1-5)",
    subtitle = "W5_deadlift marked omitted_pain_adaptation (NULL e1RM; accessory tonnage only) with W5_squat e1RM drop",
    x = "Program Week",
    fill = "Layer Status",
    color = NULL
  ) +
  theme_minimal(base_size = 11) +
  theme(legend.position = "bottom", panel.grid.minor = element_blank())

png("figures/multiplex_weekly_e1rm_tonnage.png", width = 1200, height = 520, res = 130)
print(p1)
dev.off()

# Plot 2: 3-layer multiplex network diagram (W1..W5 x Squat/Bench/Deadlift)
node_coords <- nodes_df %>%
  mutate(
    x = as.numeric(program_week),
    y = case_when(
      multiplex_layer == "squat" ~ 3,
      multiplex_layer == "bench" ~ 2,
      multiplex_layer == "deadlift" ~ 1
    ),
    pain_ring = ifelse(intra_post_pain_flag == 1L, "Intra/Post Pain", "No Intra/Post Pain")
  )

edge_coords <- edges_df %>%
  left_join(node_coords %>% select(name, x_from = x, y_from = y), by = c("from" = "name")) %>%
  left_join(node_coords %>% select(name, x_to = x, y_to = y), by = c("to" = "name")) %>%
  mutate(
    mech_label = case_when(
      coupling_mechanism == "weekly_plan_progression" ~ "Intra-Layer Progression",
      coupling_mechanism == "lumbar_posterior_chain_pain" ~ "Lumbar / Posterior Chain Pain",
      coupling_mechanism == "shoulder_pec_coupling" ~ "Shoulder / Pec Coupling",
      coupling_mechanism == "shared_systemic_fatigue" ~ "Shared Systemic Fatigue",
      TRUE ~ coupling_mechanism
    ),
    is_curved_inter = (edge_kind == "inter_layer_coupling" & abs(y_to - y_from) == 2)
  )

p2 <- ggplot() +
  geom_segment(
    data = edge_coords %>% filter(!is_curved_inter),
    aes(x = x_from, y = y_from, xend = x_to, yend = y_to, color = mech_label, linetype = edge_kind),
    linewidth = 0.9, alpha = 0.85
  ) +
  geom_curve(
    data = edge_coords %>% filter(is_curved_inter),
    aes(x = x_from, y = y_from, xend = x_to, yend = y_to, color = mech_label),
    curvature = 0.25, linewidth = 1.0, alpha = 0.9
  ) +
  geom_point(
    data = node_coords,
    aes(x = x, y = y, fill = layer_status, color = pain_ring),
    shape = 21, size = 11, stroke = 1.6
  ) +
  geom_text(
    data = node_coords,
    aes(x = x, y = y, label = ifelse(is.na(top_set_e1rm_kg), "OMIT\n(pain)", sprintf("%.0f", top_set_e1rm_kg))),
    size = 2.8, fontface = "bold", color = "#111111"
  ) +
  scale_x_continuous(breaks = 1:5, labels = paste0("Week ", 1:5), limits = c(0.6, 5.4)) +
  scale_y_continuous(breaks = c(1, 2, 3), labels = c("Deadlift", "Bench", "Squat"), limits = c(0.5, 3.5)) +
  scale_fill_manual(values = c("observed" = "#a8dadc", "omitted_pain_adaptation" = "#ffb4a2")) +
  scale_color_manual(values = c(
    "Intra-Layer Progression" = "#457b9d",
    "Lumbar / Posterior Chain Pain" = "#d62828",
    "Shoulder / Pec Coupling" = "#f77f00",
    "Shared Systemic Fatigue" = "#6c757d",
    "Intra/Post Pain" = "#d62828",
    "No Intra/Post Pain" = "#1d3557"
  )) +
  labs(
    title = "3-Layer Multiplex Network Projection (15 Layer-Week Nodes, 27 Edges)",
    subtitle = "Node labels show Top-Set e1RM (kg); red ring indicates intra_post_pain_flag = 1",
    x = "Program Week", y = "Multiplex Layer",
    fill = "Node Status", color = "Coupling / Pain Flag", linetype = "Edge Kind"
  ) +
  theme_minimal(base_size = 11) +
  theme(panel.grid.minor = element_blank(), legend.position = "right")

png("figures/multiplex_graph_w1_w5.png", width = 1150, height = 620, res = 130)
print(p2)
dev.off()

if (file.exists("Rplots.pdf")) {
  unlink("Rplots.pdf")
  stop("Unexpected Rplots.pdf was created in repository root")
}

# 8. Build and write deterministic sufficiency_report.json
overall_pass <- chat_ok && s1_pass && s2_pass && s3_pass
ts_utc <- format(Sys.time(), "%Y-%m-%dT%H:%M:%SZ", tz = "UTC")

report <- list(
  overall_status = ifelse(overall_pass, "PASS", "FAIL"),
  chat_sha256 = as.character(chat_res$sha256),
  chat_integrity_status = as.character(chat_res$status),
  generated_at_utc = ts_utc,
  sqlite_checks = list(
    foreign_keys_enabled = (fk_enabled == 1L),
    integrity_check = integrity_check,
    foreign_key_violations = fk_violations,
    missing_tables = as.list(missing_tables),
    non_strict_tables = as.list(non_strict_tables),
    csv_1to1_parity = csv_parity_ok,
    csv_parity_errors = csv_parity_errors,
    pii_leak_in_participants = pii_leak_participants
  ),
  gates = list(
    S1 = list(
      status = ifelse(s1_pass, "PASS", "FAIL"),
      checked_at_utc = ts_utc,
      session_count = session_count,
      week_count = week_count,
      message_count = message_count,
      athlete_baseline_bodyweight_kg = athlete_bw[1],
      unresolved_timestamps = unresolved_timestamps,
      monotonic_inversions = monotonic_inversions,
      fk_violations = fk_violations,
      s11_typo_day_corrected = s11_ok,
      s21_typo_month_corrected = s21_ok,
      csv_1to1_parity = csv_parity_ok
    ),
    S2 = list(
      status = ifelse(s2_pass, "PASS", "FAIL"),
      checked_at_utc = ts_utc,
      movements_lexicon_count = lexicon_count,
      lift_entries_count = nrow(lift_entries_df),
      invalid_layer_entries = invalid_layer_entries,
      unmapped_surfaces = unmapped_surfaces,
      mcp_lexicon_coverage_status = as.character(cov_res$status),
      coverage_pct = as.numeric(cov_res$coverage_pct)
    ),
    S3 = list(
      status = ifelse(s3_pass, "PASS", "FAIL"),
      checked_at_utc = ts_utc,
      igraph_vcount = vcount_val,
      igraph_ecount = ecount_val,
      intra_layer_edges = intra_ecount,
      inter_layer_edges = inter_ecount,
      weak_components = weak_comps,
      isolated_vertices = isolated_vertices,
      tidygraph_valid = inherits(g_tidy, "tbl_graph"),
      w5_deadlift_status = as.character(w5_dl$layer_status[1]),
      w5_deadlift_top_set_e1rm_kg = ifelse(is.na(w5_dl$top_set_e1rm_kg[1]), NA, w5_dl$top_set_e1rm_kg[1]),
      w5_deadlift_peak_load_kg = ifelse(is.na(w5_dl$peak_load_kg[1]), NA, w5_dl$peak_load_kg[1]),
      w5_deadlift_intra_post_pain_flag = as.integer(w5_dl$intra_post_pain_flag[1]),
      w5_squat_intra_post_pain_flag = as.integer(w5_sq$intra_post_pain_flag[1]),
      w5_squat_pre_readiness_score = as.numeric(w5_sq$pre_readiness_score[1]),
      w5_squat_top_set_e1rm_kg = as.numeric(w5_sq$top_set_e1rm_kg[1]),
      e_inter_w5_sq_dl_mechanism = as.character(e_w5_sq_dl$coupling_mechanism[1])
    )
  ),
  figures = list(
    "figures/multiplex_weekly_e1rm_tonnage.png",
    "figures/multiplex_graph_w1_w5.png"
  )
)

write_sorted_json(report, "data/validation/sufficiency_report.json")

cat(sprintf(
  "SUFFICIENCY AUDIT: overall=%s | S1=%s (sessions=%d, weeks=%d, msgs=%d, fk=%d) | S2=%s (lexicon=%d, unmapped=%d) | S3=%s (V=%d, E=%d, W5_dl=%s)\n",
  report$overall_status,
  report$gates$S1$status, session_count, week_count, message_count, fk_violations,
  report$gates$S2$status, lexicon_count, unmapped_surfaces,
  report$gates$S3$status, vcount_val, ecount_val, report$gates$S3$w5_deadlift_status
))

if (!overall_pass) {
  quit(status = 1L)
}
