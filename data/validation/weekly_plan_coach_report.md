# Inferred Optimal Weekly Powerlifting Plan (Week 6: 2026-11-09 to 2026-11-13)

## 1. Optimization, Trust-Region & Round-Trip Lens Audit

| Regime | Assimilated Fatigue (SQ / BP / DL) | Target vs Decoded Dose | Weekly Sets (SQ / BP / DL) | Axial Quad Index | W6 Pain Hazard | 3-Wk Peaked Gain (kg) | KL (<=0.50) | KKT Norm | Dose RMSE |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `Regime_A_Baseline_Recovered` | `0.44 / 0.32 / 0.32` | `5.49 / 5.37` | `25 / 23 / 18` | `0.237` | `1.138` | `+4.28` | `0.405` | `1.55e-05` | `0.0458` |
| `Regime_B_Lingering_Lumbar_Stiffness` | `1.11 / 0.32 / 0.92` | `5.37 / 5.51` | `26 / 25 / 18` | `0.152` | `1.542` | `+18.31` | `0.500` | `2.85e-04` | `0.0397` |
| `Regime_C_Acute_Shoulder_Soreness` | `0.42 / 0.96 / 0.30` | `5.36 / 5.40` | `25 / 28 / 18` | `0.238` | `1.366` | `+8.42` | `0.416` | `1.48e-05` | `0.0430` |

## 2. `Regime_A_Baseline_Recovered` — Mon–Fri Barbell Prescription
*State Context*: 5-day post-W5 recovery, readiness 6.8/10 across all layers, zero acute pain

| Day | Layer | Canonical Movement | Sets x Reps | Target Load | Target RPE | Axial Shear $\xi$ | Causal Graph Rationale |
|---|---|---|---:|---:|---:|---:|---|
| **Mon** | `squat` | `competition_squat` | `1 x 5` | `180.0 kg` | `@6.0` | `1.00` | Capped @6.0 technical exposure under elevated axial/lumbar fatigue belief |
| **Mon** | `squat` | `belt_squat` | `4 x 10` | `127.5 kg` | `@7.0` | `0.05` | Hip-belted volume substitution (xi=0.05) eliminating spinal shear while preserving quad stimulus |
| **Mon** | `bench` | `competition_bench_press` | `1 x 5` | `140.0 kg` | `@7.5` | `0.25` | Primary competition bench top set within submaximal @7.5 cap |
| **Mon** | `bench` | `competition_bench_press` | `2 x 5` | `122.5 kg` | `@6.0` | `0.25` | Distributed @6 competition bench volume |
| **Mon** | `bench` | `close_grip_bench_press` | `3 x 8` | `100.0 kg` | `@6.5` | `0.20` | Triceps/lockout variation reducing pectoral peak strain |
| **Tue** | `bench` | `medium_grip_bench_press` | `2 x 5` | `122.5 kg` | `@6.5` | `0.20` | Slot-2 distributed submaximal variation (4x/wk frequency structure) |
| **Tue** | `bench` | `close_grip_larsen_bench_press` | `1 x 8` | `97.5 kg` | `@7.0` | `0.08` | Low-shear hypertrophy press (xi=0.08) |
| **Tue** | `bench` | `pull_up` | `3 x 10` | `BW (96 kg)` | `@8.0` | `0.05` | Vertical pull antagonism supporting shoulder stability |
| **Tue** | `deadlift` | `cable_row` | `6 x 10` | `77.5 kg` | `@8.5` | `0.10` | Seated cable row (xi=0.10) providing upper-back transfer without lumbar shear |
| **Wed** | `deadlift` | `unilateral_back_extension` | `5 x 12` | `BW (96 kg)` | `@8.0` | `0.45` | Substitutes unloaded unilateral hip-extension for mid-week barbell pull to clear lumbar fatigue |
| **Wed** | `squat` | `hack_squat` | `6 x 10` | `105.0 kg` | `@7.0` | `0.40` | Back-supported Hack Squat (xi=0.40) driving quad hypertrophy at reduced spinal shear |
| **Wed** | `squat` | `leg_extension_unilateral` | `3 x 10` | `30.0 kg` | `@8.0` | `0.00` | Zero-axial unilateral quad volume (xi=0.00) |
| **Wed** | `squat` | `leg_extension_bilateral` | `3 x 11` | `95.0 kg` | `@9.5` | `0.00` | Zero-axial bilateral quad finisher (xi=0.00) |
| **Thu** | `bench` | `two_count_pause_bench_press` | `3 x 4` | `127.5 kg` | `@7.0` | `0.20` | 2-count paused specificity reinforcing chest control at controlled peak load |
| **Thu** | `bench` | `incline_dumbbell_press` | `3 x 10` | `35.0 kg_per_hand` | `@8.0` | `0.12` | Upper-pec accessory (xi=0.12) |
| **Thu** | `bench` | `lat_pulldown_neutral` | `2 x 10` | `80.0 kg` | `@8.5` | `0.05` | Neutral-grip lats recovery support |
| **Thu** | `bench` | `lateral_raise` | `3 x 10` | `12.5 kg_per_hand` | `@9.0` | `0.00` | Zero-axial medial deltoid isolation |
| **Fri** | `deadlift` | `competition_deadlift` | `1 x 5` | `237.5 kg` | `@6.0` | `1.00` | Primary conventional deadlift top set anchored to filtered Friday pulling readiness |
| **Fri** | `deadlift` | `competition_deadlift` | `3 x 5` | `210.0 kg` | `@6.0` | `1.00` | Submaximal @6 conventional backoff volume |
| **Fri** | `deadlift` | `standing_leg_curl` | `3 x 12` | `25.0 kg_per_leg` | `@8.5` | `0.05` | Distal hamstring hypertrophy with zero lumbar compression (xi=0.05) |
| **Fri** | `squat` | `belt_squat` | `5 x 11` | `122.5 kg` | `@7.0` | `0.05` | Causal key swap: hip-belted Belt Squat (xi=0.05) avoids W4 axial stacking after heavy Conve DL |
| **Fri** | `squat` | `leg_extension_bilateral` | `3 x 12` | `95.0 kg` | `@9.0` | `0.00` | Zero-axial quad isolation completing weekly lower volume |

## 2. `Regime_B_Lingering_Lumbar_Stiffness` — Mon–Fri Barbell Prescription
*State Context*: Lingering lumbar/hip stiffness (SQ/DL readiness 3.0/10 + pre-week lumbar pain cue; BP 6.8/10)

| Day | Layer | Canonical Movement | Sets x Reps | Target Load | Target RPE | Axial Shear $\xi$ | Causal Graph Rationale |
|---|---|---|---:|---:|---:|---:|---|
| **Mon** | `squat` | `competition_squat` | `1 x 5` | `162.5 kg` | `@6.0` | `1.00` | Capped @6.0 technical exposure under elevated axial/lumbar fatigue belief |
| **Mon** | `squat` | `belt_squat` | `5 x 10` | `115.0 kg` | `@7.0` | `0.05` | Hip-belted volume substitution (xi=0.05) eliminating spinal shear while preserving quad stimulus |
| **Mon** | `bench` | `feet_up_bench_press` | `4 x 5` | `115.0 kg` | `@6.5` | `0.05` | Unarched feet-up bench (xi=0.05) eliminating lumbar extension compression |
| **Mon** | `bench` | `close_grip_larsen_bench_press` | `3 x 8` | `97.5 kg` | `@6.5` | `0.08` | Leg-drive-free Larsen press maintaining horizontal push stimulus |
| **Tue** | `bench` | `medium_grip_bench_press` | `2 x 5` | `120.0 kg` | `@6.5` | `0.20` | Slot-2 distributed submaximal variation (4x/wk frequency structure) |
| **Tue** | `bench` | `close_grip_larsen_bench_press` | `2 x 8` | `97.5 kg` | `@7.0` | `0.08` | Low-shear hypertrophy press (xi=0.08) |
| **Tue** | `bench` | `pull_up` | `3 x 10` | `BW (96 kg)` | `@8.0` | `0.05` | Vertical pull antagonism supporting shoulder stability |
| **Tue** | `deadlift` | `cable_row` | `6 x 10` | `77.5 kg` | `@8.5` | `0.10` | Seated cable row (xi=0.10) providing upper-back transfer without lumbar shear |
| **Wed** | `deadlift` | `unilateral_back_extension` | `5 x 12` | `BW (96 kg)` | `@8.0` | `0.45` | Substitutes unloaded unilateral hip-extension for mid-week barbell pull to clear lumbar fatigue |
| **Wed** | `squat` | `hack_squat` | `6 x 10` | `100.0 kg` | `@7.0` | `0.40` | Back-supported Hack Squat (xi=0.40) driving quad hypertrophy at reduced spinal shear |
| **Wed** | `squat` | `leg_extension_unilateral` | `3 x 10` | `30.0 kg` | `@8.0` | `0.00` | Zero-axial unilateral quad volume (xi=0.00) |
| **Wed** | `squat` | `leg_extension_bilateral` | `3 x 11` | `95.0 kg` | `@9.5` | `0.00` | Zero-axial bilateral quad finisher (xi=0.00) |
| **Thu** | `bench` | `two_count_pause_bench_press` | `3 x 4` | `127.5 kg` | `@7.0` | `0.20` | 2-count paused specificity reinforcing chest control at controlled peak load |
| **Thu** | `bench` | `incline_dumbbell_press` | `3 x 10` | `35.0 kg_per_hand` | `@8.0` | `0.12` | Upper-pec accessory (xi=0.12) |
| **Thu** | `bench` | `lat_pulldown_neutral` | `2 x 10` | `80.0 kg` | `@8.5` | `0.05` | Neutral-grip lats recovery support |
| **Thu** | `bench` | `lateral_raise` | `3 x 10` | `12.5 kg_per_hand` | `@9.0` | `0.00` | Zero-axial medial deltoid isolation |
| **Fri** | `deadlift` | `competition_deadlift` | `1 x 5` | `225.0 kg` | `@6.0` | `1.00` | Primary conventional deadlift top set anchored to filtered Friday pulling readiness |
| **Fri** | `deadlift` | `competition_deadlift` | `3 x 5` | `197.5 kg` | `@6.0` | `1.00` | Submaximal @6 conventional backoff volume |
| **Fri** | `deadlift` | `standing_leg_curl` | `3 x 12` | `25.0 kg_per_leg` | `@8.5` | `0.05` | Distal hamstring hypertrophy with zero lumbar compression (xi=0.05) |
| **Fri** | `squat` | `belt_squat` | `5 x 11` | `117.5 kg` | `@7.0` | `0.05` | Causal key swap: hip-belted Belt Squat (xi=0.05) avoids W4 axial stacking after heavy Conve DL |
| **Fri** | `squat` | `leg_extension_bilateral` | `3 x 12` | `95.0 kg` | `@9.0` | `0.00` | Zero-axial quad isolation completing weekly lower volume |

## 2. `Regime_C_Acute_Shoulder_Soreness` — Mon–Fri Barbell Prescription
*State Context*: Acute anterior shoulder/pec soreness (BP readiness 2.8/10 + pain cue; SQ/DL recovered 7.0/10)

| Day | Layer | Canonical Movement | Sets x Reps | Target Load | Target RPE | Axial Shear $\xi$ | Causal Graph Rationale |
|---|---|---|---:|---:|---:|---:|---|
| **Mon** | `squat` | `competition_squat` | `1 x 5` | `180.0 kg` | `@6.0` | `1.00` | Capped @6.0 technical exposure under elevated axial/lumbar fatigue belief |
| **Mon** | `squat` | `belt_squat` | `4 x 10` | `127.5 kg` | `@7.0` | `0.05` | Hip-belted volume substitution (xi=0.05) eliminating spinal shear while preserving quad stimulus |
| **Mon** | `bench` | `lu_raise` | `2 x 15` | `Unloaded` | `@6.0` | `0.00` | Scapulohumeral mobility primer (resolved W1 shoulder pain in historical graph) |
| **Mon** | `bench` | `medium_grip_bench_press` | `5 x 5` | `110.0 kg` | `@6.0` | `0.20` | Narrower grip @6 reducing anterior shoulder torque under acute shoulder soreness |
| **Mon** | `bench` | `close_grip_larsen_bench_press` | `2 x 8` | `90.0 kg` | `@6.5` | `0.08` | Submaximal close-grip volume preserving pressing adaptation |
| **Tue** | `bench` | `medium_grip_bench_press` | `2 x 5` | `112.5 kg` | `@6.5` | `0.20` | Slot-2 distributed submaximal variation (4x/wk frequency structure) |
| **Tue** | `bench` | `close_grip_larsen_bench_press` | `2 x 8` | `90.0 kg` | `@7.0` | `0.08` | Low-shear hypertrophy press (xi=0.08) |
| **Tue** | `bench` | `pull_up` | `3 x 10` | `BW (96 kg)` | `@8.0` | `0.05` | Vertical pull antagonism supporting shoulder stability |
| **Tue** | `deadlift` | `cable_row` | `6 x 10` | `77.5 kg` | `@8.5` | `0.10` | Seated cable row (xi=0.10) providing upper-back transfer without lumbar shear |
| **Wed** | `deadlift` | `unilateral_back_extension` | `5 x 12` | `BW (96 kg)` | `@8.0` | `0.45` | Substitutes unloaded unilateral hip-extension for mid-week barbell pull to clear lumbar fatigue |
| **Wed** | `squat` | `hack_squat` | `6 x 10` | `107.5 kg` | `@7.0` | `0.40` | Back-supported Hack Squat (xi=0.40) driving quad hypertrophy at reduced spinal shear |
| **Wed** | `squat` | `leg_extension_unilateral` | `3 x 10` | `30.0 kg` | `@8.0` | `0.00` | Zero-axial unilateral quad volume (xi=0.00) |
| **Wed** | `squat` | `leg_extension_bilateral` | `3 x 11` | `95.0 kg` | `@9.5` | `0.00` | Zero-axial bilateral quad finisher (xi=0.00) |
| **Thu** | `bench` | `two_count_pause_bench_press` | `4 x 4` | `117.5 kg` | `@6.0` | `0.20` | 2-count paused specificity reinforcing chest control at controlled peak load |
| **Thu** | `bench` | `incline_dumbbell_press` | `3 x 10` | `30.0 kg_per_hand` | `@8.0` | `0.12` | Upper-pec accessory (xi=0.12) |
| **Thu** | `bench` | `lat_pulldown_neutral` | `2 x 10` | `80.0 kg` | `@8.5` | `0.05` | Neutral-grip lats recovery support |
| **Thu** | `bench` | `lateral_raise` | `3 x 10` | `12.5 kg_per_hand` | `@9.0` | `0.00` | Zero-axial medial deltoid isolation |
| **Fri** | `deadlift` | `competition_deadlift` | `1 x 5` | `237.5 kg` | `@6.0` | `1.00` | Primary conventional deadlift top set anchored to filtered Friday pulling readiness |
| **Fri** | `deadlift` | `competition_deadlift` | `3 x 5` | `210.0 kg` | `@6.0` | `1.00` | Submaximal @6 conventional backoff volume |
| **Fri** | `deadlift` | `standing_leg_curl` | `3 x 12` | `25.0 kg_per_leg` | `@8.5` | `0.05` | Distal hamstring hypertrophy with zero lumbar compression (xi=0.05) |
| **Fri** | `squat` | `belt_squat` | `5 x 11` | `122.5 kg` | `@7.0` | `0.05` | Causal key swap: hip-belted Belt Squat (xi=0.05) avoids W4 axial stacking after heavy Conve DL |
| **Fri** | `squat` | `leg_extension_bilateral` | `3 x 12` | `95.0 kg` | `@9.0` | `0.00` | Zero-axial quad isolation completing weekly lower volume |
