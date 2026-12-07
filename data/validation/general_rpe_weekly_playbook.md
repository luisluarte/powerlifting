# Universal Scale-Invariant RPE Weekly Powerlifting Playbook

Extracted from the calibrated Causal Multiplex Graph $\mathbb{K}(\mathsf{BorelStoch})$. Contains **zero fixed weights**: all intensities are self-scaling via **Target RPE**, **`-%` Load-Drop Backoffs**, and **4 Axial-Shear Tiers** (`round-trip dose RMSE = 
0.0306`, `KKT norm = 1.32e-05`, `scale-invariance discrepancy = 0.00e+00%` across `430..1004 kg` totals).

## 1. Base 5-Day General RPE Microcycle (Green Zone: Readiness >= 5.5/10)

| Day | Layer | Functional Archetype | Axial Tier ($\xi$) | Top-Set Prescription | Working / Backoff Prescription | Implied `%` Daily e1RM | Interchangeable Movement Options |
|---|---|---|---:|---|---|---:|---|
| `Day_1_Mon` | `squat` | **Primary Competition Squat (Technical Top Exposure)** | `Tier_1_High_Axial` (`1.00`) | `1 x 5 @ RPE 7.0` | `Transition to Tier-3 volume backoff below` | `78.9% of daily e1RM` | Competition Barbell Squat |
| `Day_1_Mon` | `squat` | **Hip-Belted / Axial-Unloaded Squat Volume** | `Tier_3_HipBelted_Unarched` (`0.05`) | `None` | `4 x 10 @ RPE 7.0` | `69.8% of exercise e1RM` | Belt Squat | Pendulum Squat | Hip-Loaded Lever Squat |
| `Day_1_Mon` | `bench` | **Primary Competition Bench Press** | `Tier_2_Supported_Moderate` (`0.25`) | `1 x 5 @ RPE 7.5` | `2 x 5 @ -12% from top set (target RPE <= 6.0)` | `80.0% top / 70.4% backoff` | Competition Paused Bench Press |
| `Day_1_Mon` | `bench` | **Triceps / Lockout Horizontal Press Variation** | `Tier_2_Supported_Moderate` (`0.20`) | `None` | `3 x 8 @ RPE 6.5` | `72.3% of variation e1RM` | Close-Grip Bench Press | JM Press | Pin Lockout Press |
| `Day_2_Tue` | `bench` | **Submaximal Grip-Modified Press Variation** | `Tier_2_Supported_Moderate` (`0.20`) | `None` | `3 x 5 @ RPE 6.5` | `77.9% of variation e1RM` | Medium-Grip Bench Press | Wide-Grip Submax Bench | Spoto Press |
| `Day_2_Tue` | `bench` | **Low-Shear Leg-Drive-Free Hypertrophy Press** | `Tier_3_HipBelted_Unarched` (`0.08`) | `None` | `1 x 8 @ RPE 7.0` | `73.2% of variation e1RM` | Close-Grip Larsen Press | Feet-Up Bench Press |
| `Day_2_Tue` | `bench` | **Vertical Pull Antagonist** | `Tier_3_HipBelted_Unarched` (`0.05`) | `None` | `3 x 8-10 @ RPE 8.0` | `71.4% of pull e1RM` | Pull-Up | Chin-Up | Neutral-Grip Lat Pulldown |
| `Day_2_Tue` | `deadlift` | **Supported Horizontal Upper-Back Pull** | `Tier_3_HipBelted_Unarched` (`0.10`) | `None` | `4 x 10-12 @ RPE 8.5` | `72.3% of row e1RM` | Seated Cable Row | Chest-Supported T-Bar Row | Seal Row |
| `Day_3_Wed` | `deadlift` | **Axial-Unloaded Posterior Chain Hinge** | `Tier_2_Supported_Moderate` (`0.45`) | `None` | `5 x 12 @ RPE 8.0` | `68.2% of exercise e1RM` | Unilateral Back Extension | 45-Deg Hip Extension | Reverse Hyper |
| `Day_3_Wed` | `squat` | **Back-Supported Machine Squat Pattern** | `Tier_2_Supported_Moderate` (`0.40`) | `None` | `6 x 10 @ RPE 7.0` | `69.8% of machine e1RM` | Hack Squat | Linear Leg Press | V-Squat Machine |
| `Day_3_Wed` | `squat` | **Zero-Axial Quad Isolation (Unilateral + Bilateral)** | `Tier_4_Zero_Axial` (`0.00`) | `None` | `3 x 10/leg @ RPE 8.0 + 3 x 10-12 @ RPE 9.5` | `71.4%-72.3% of isolation e1RM` | Single-Leg Extension + Bilateral Leg Extension |
| `Day_4_Thu` | `bench` | **Extended-Pause Specificity Bench Variation** | `Tier_2_Supported_Moderate` (`0.20`) | `None` | `2 x 4 @ RPE 7.0` | `81.1% of variation e1RM` | 2-Count Paused Bench Press | 3-Count Paused Bench | Pin Press |
| `Day_4_Thu` | `bench` | **Incline Press + Lat & Medial Delt Support** | `Tier_3_HipBelted_Unarched` (`0.08`) | `None` | `3 x 10 @ RPE 8.0 (Incline) + 2 x 10 @ RPE 8.5 (Pulldown) + 3 x 10-12 @ RPE 9.0 (Lateral Raise)` | `71.4%-71.4% of accessory e1RM` | Incline DB Press + Neutral Pulldown + Lateral Raise |
| `Day_5_Fri` | `deadlift` | **Primary Competition Deadlift** | `Tier_1_High_Axial` (`1.00`) | `1 x 5 @ RPE 6.5-7.0` | `3 x 5 @ -10% from top set (target RPE <= 6.0)` | `77.9% top / 70.1% backoff` | Competition Deadlift (Conventional or Primary Stance) |
| `Day_5_Fri` | `deadlift` | **Zero-Axial Distal Hamstring Isolation** | `Tier_4_Zero_Axial` (`0.05`) | `None` | `3 x 10-12 @ RPE 8.5-9.0` | `69.0% of isolation e1RM` | Standing Leg Curl | Seated Leg Curl |
| `Day_5_Fri` | `squat` | **Hip-Belted Axial-Unloaded Squat Volume (Post-Deadlift Slot)** | `Tier_3_HipBelted_Unarched` (`0.05`) | `None` | `5 x 10-12 @ RPE 7.0` | `68.2% of belt-squat e1RM` | Belt Squat (preferred over free-weight split squats after heavy Deadlift) |
| `Day_5_Fri` | `squat` | **Zero-Axial Bilateral Quad Finisher** | `Tier_4_Zero_Axial` (`0.00`) | `None` | `3 x 12 @ RPE 9.0` | `69.8% of isolation e1RM` | Bilateral Leg Extension | Sissy Squat Machine |

## 2. State-Contingent Readiness Auto-Regulation Rules

| Rule ID | Pre-Session / Intra-Session Trigger | RPE & Backoff Modification | Axial-Shear Tier & Archetype Swap |
|---|---|---|---|
| `RULE_1_GREEN_BASELINE` | Pre-session Readiness >= 5.5/10 AND localized joint/lumbar pain == 0 | Execute base RPE caps (Primary SQ/BP @7.0-7.5 with -11% to -12% backoffs ~@6.0; Primary DL @6.5-7.0 with -10% backoffs) | Keep Fri post-DL Squat slot in Tier 3 (Belt Squat, xi=0.05) and Tue Row in Tier 3 (Supported/Cable Row, xi=0.10) permanently |
| `RULE_2_AMBER_AXIAL_MODERATION` | Pre-session Axial/Lower Readiness in [4.2, 5.4]/10 OR posterior-chain DOMS in [5, 6]/10 | Reduce Primary SQ & DL top-set cap by -0.5 RPE (to @6.5 max); widen backoff drop by +3% (to -14% ~@5.5); trim 1 backoff set | Enforce strict @6.0 ceiling on Wed Hinge (zero singles) or swap Tier 1 Hinge -> Tier 2 Unilateral Back Extension |
| `RULE_3_RED_AXIAL_LUMBAR_UNLOAD` | Pre-session Axial/Lower Readiness < 4.2/10 OR acute lumbar/hip stiffness cue == 1 | Cap Primary SQ & DL technical top set at 1x5 @ RPE 6.0; shift remaining lower sets to RPE 7.0 on Tier-3 hip-belted movements; trim slot dose -18% | Swap Mon SQ backoffs Tier 1 -> Tier 3 (Belt Squat); swap Mon Arched Bench Tier 2 -> Tier 3 (Feet-Up / Larsen Press, xi=0.05); swap Wed Hinge Tier 1 -> Tier 2 BW Hinge |
| `RULE_4_AMBER_RED_UPPER_SHOULDER_PROTECT` | Pre-session Upper/Bench Readiness < 4.5/10 OR anterior shoulder/pec discomfort == 1 (Lower >= 5.5/10) | Cap all Horizontal Press slots at RPE 6.0 straight sets (0% overshoot); keep Squat & Deadlift on full Green-Zone RPE progression (multiplex decoupling) | Prepend Tier 4 Scapulohumeral Primer (Lu Raises 2x15 @ RPE <= 6.0); swap Wide/Comp Bench -> Medium-Grip or Larsen Press; lower Incline RPE by -0.5 |
| `RULE_5_INTRA_SESSION_RPE_DRIFT_STOP` | Realized backoff RPE drifts >= +1.0 RPE above target at prescribed -% load drop during execution | Terminate backoff sets immediately (auto-stop) once RPE reaches Top-Set target RPE to prevent convex grinding fatigue (> @8.5) | No exercise addition permitted after auto-stop; log readiness drift for next-session Bayesian state update |

## 3. Paired Monte Carlo Disturbance-Rejection Benchmark (5 Weeks, Human RPE Noise $\sigma_{\text{RPE}} = 0.35$)

| Daily Readiness Volatility $\sigma_{\text{day}}$ | Control Mode | Peaked e1RM Gain (`%`) | Expected Pain Events | Expected Omissions | Grinder Slots (`RPE >= 8.8`) | Risk-Adjusted Utility (`%`) |
|---:|---|---:|---:|---:|---:|---:|
| `0.0%` | `Fixed_KG_OpenLoop` | `+8.871%` | `7.389` | `2.031` | `7.74` | `+0.0870%` |
| `0.0%` | `Static_RPE_PctBackoff` | `+9.069%` | `7.128` | `1.950` | `0.97` | `+0.6101%` |
| `0.0%` | `Autoregulated_General_RPE` | `+9.039%` | `7.093` | `1.941` | `0.96` | `+0.6205%` |
| `2.0%` | `Fixed_KG_OpenLoop` | `+8.810%` | `7.490` | `2.062` | `9.83` | `-0.0984%` |
| `2.0%` | `Static_RPE_PctBackoff` | `+9.069%` | `7.128` | `1.950` | `0.97` | `+0.6101%` |
| `2.0%` | `Autoregulated_General_RPE` | `+8.963%` | `6.974` | `1.909` | `0.87` | `+0.6851%` |
| `4.0%` | `Fixed_KG_OpenLoop` | `+8.642%` | `7.696` | `2.123` | `13.73` | `-0.5194%` |
| `4.0%` | `Static_RPE_PctBackoff` | `+9.069%` | `7.128` | `1.950` | `0.97` | `+0.6101%` |
| `4.0%` | `Autoregulated_General_RPE` | `+8.867%` | `6.848` | `1.876` | `0.75` | `+0.7364%` |
| `6.0%` | `Fixed_KG_OpenLoop` | `+8.413%` | `7.802` | `2.154` | `16.65` | `-0.8760%` |
| `6.0%` | `Static_RPE_PctBackoff` | `+9.069%` | `7.128` | `1.950` | `0.97` | `+0.6101%` |
| `6.0%` | `Autoregulated_General_RPE` | `+8.774%` | `6.750` | `1.851` | `0.67` | `+0.7578%` |
| `8.0%` | `Fixed_KG_OpenLoop` | `+8.192%` | `7.776` | `2.145` | `18.41` | `-1.0636%` |
| `8.0%` | `Static_RPE_PctBackoff` | `+9.069%` | `7.128` | `1.950` | `0.97` | `+0.6101%` |
| `8.0%` | `Autoregulated_General_RPE` | `+8.697%` | `6.676` | `1.832` | `0.64` | `+0.7653%` |
