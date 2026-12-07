# Controlled Causal Multiplex Graph Architecture (`graph_model.md`)

## 1. Ambient Category & Measurable Database Spaces in $\mathbb{K}(\mathsf{BorelStoch})$

We formalize the multi-scale causal powerlifting knowledge graph $\mathbb{K}$ over temporal indices, 3-layer multiplex lift partitions $L_{\text{lift}} = \{\text{squat}, \text{bench}, \text{deadlift}\}$, and organizational strata $\alpha \in L = \{\text{ind}, \text{pop}\}$ as a **Controlled Lax Double Category of Statistical Bimorphic Lenses** equipped with a **Traced Symmetric Monoidal** feedback wire on the parameter manifold $U_{\Theta} \in \mathcal{M}_{\Theta} \subseteq \mathbb{R}^m$.

### 1.1 Measurable Borel State, Readiness, Action, and Outcome Spaces

1. **Micro-Session Individual Spaces ($\alpha = \text{ind}$, $t \in \{1, \dots, T\}$, $T = 21$)**:
   $$\left(\mathcal{D}_t^{(\text{ind})}, \Sigma_t^{(\text{ind})}\right) = \left(\mathcal{Z}_t^{(\text{ind})} \times \mathcal{R}_t^{(\text{ind})} \times \mathcal{Y}_t^{(\text{ind})}, \; \mathcal{B}\!\left(\mathcal{Z}_t^{(\text{ind})} \times \mathcal{R}_t^{(\text{ind})} \times \mathcal{Y}_t^{(\text{ind})}\right)\right)$$
   where across multiplex layers $\ell \in \{\text{sq}, \text{bp}, \text{dl}\}$:
   - **Latent Physiological State**: $\mathcal{Z}_t^{(\text{ind})} = \prod_{\ell} (\mathbb{R} \times \mathbb{R}_{\ge 0})$, encoding true neuromuscular strength capacity $K_{t,\ell} \in \mathbb{R}$ (in kg competition e1RM units) and tissue/nociceptive fatigue $F_{t,\ell} \in \mathbb{R}_{\ge 0}$.
   - **Pre-Session Readiness Proxy**: $\mathcal{R}_t^{(\text{ind})} = \prod_{\ell} \mathbb{R}^2$, encoding observed pre-session readiness score $R_{t,\ell}^{\text{ready}} \in [0, 10]$ and pre-session localized DOMS/pain indicator $R_{t,\ell}^{\text{pain}} \in \{0, 1\}$.
   - **Realized Performance & Censoring Outcome**: $\mathcal{Y}_t^{(\text{ind})} = \prod_{\ell} \left((\mathbb{R} \cup \{\varnothing\}) \times \{0, 1\}^2\right)$, encoding observed top-set e1RM $Y_{t,\ell}$, intra/post pain incidence $P_{t,\ell} \in \{0, 1\}$, and pain-induced omission indicator $O_{t,\ell} \in \{0, 1\}$ (`layer_status = 'omitted_pain_adaptation'`).

2. **Macro-Weekly Nomothetic Spaces ($\alpha = \text{pop}$, $w \in \{1, \dots, W\}$, $W = 5$)**:
   $$\left(\mathcal{D}_w^{(\text{pop})}, \Sigma_w^{(\text{pop})}\right) = \left(\prod_{\ell} (\mathbb{R} \times \mathbb{R}_{\ge 0} \times \mathbb{R}_{\ge 0}), \; \mathcal{B}\!\left(\mathbb{R}^9\right)\right)$$
   encoding weekly coarse-grained nomothetic capacity $\bar{K}_{w,\ell}^{(\text{pop})}$, tissue fatigue $\bar{F}_{w,\ell}^{(\text{pop})}$, and expected realized performance $\bar{Y}_{w,\ell}^{(\text{pop})}$ regularized by biomechanical/Banister physiological decay priors ($\tau_K > \tau_F$) and cross-lift hierarchical pooling.

3. **Controllable Coaching Recommendation / Action Wire ($\mathcal{A}_t$)**:
   $$\mathcal{A}_t = \prod_{\ell \in \{\text{sq, bp, dl}\}} \left(D_{t,\ell}^{\text{eff}}, \; I_{t,\ell}^{\text{peak}}, \; \rho_{t,\ell}^{\text{spec}}, \; \xi_{t,\ell}^{\text{axial}}\right) \in \prod_{\ell} \left(\mathbb{R}_{\ge 0} \times [0, 1.2] \times [0, 1] \times [0, 1]\right)$$
   - **Effective Stimulus Dose ($D_{t,\ell}^{\text{eff}}$)**: Transfer- and effort-weighted volume normalized to standard reference-session units ($20.0$ relative 1RM-rep units $= 5\text{ sets} \times 5\text{ reps} \text{ @ } 80\%\text{ 1RM}$):
     $$D_{t,\ell}^{\text{eff}} = \sum_{s \in \mathcal{S}(t,\ell)} w_{\text{role}}(s) \, w_{\text{transfer}}(s) \cdot \frac{\text{reps}_s \cdot \text{weight\_kg}_s}{20.0 \, K_{1,\ell}^{\text{anchor}}} \cdot \left(0.55 + 0.45 \, \psi_{\text{RPE}}(\text{rpe}_s)\right), \qquad \psi_{\text{RPE}}(r) = \frac{1}{1 + \exp(-(r - 7.0))}$$
   - **Specificity Share ($\rho_{t,\ell}^{\text{spec}} \in [0, 1]$)**: Fraction of working sets performed on the primary `competition_lift` versus `close_variation` or `accessory_compound`.
   - **Biomechanical Axial-Shear Coefficient ($\xi_{t,\ell}^{\text{axial}} \in [0, 1]$)**: Deterministic movement-level spinal/lumbar shear weight separating axial barbell loading from hip-belted, machine-supported, or unarched variations:
     - High axial shear: `competition_squat = 1.00`, `competition_deadlift = 1.00`, `sumo_deadlift = 0.85`, `barbell_row = 0.70`, `bulgarian_split_squat = 0.65`, `unilateral_hyperextension = 0.45`, `hack_squat = 0.40`.
     - Low/unloaded axial shear: `competition_bench_press = 0.25` (lumbar arch compression), `two_count_pause_bench_press = 0.20`, `medium_grip_bench_press = 0.20`, `close_grip_bench_press = 0.20`, `close_grip_larsen_bench_press = 0.08`, `feet_up_bench_press = 0.05`, `belt_squat = 0.05` (hip-belt loading bypasses lumbar spine), `leg_extension_* / standing_leg_curl / cable_pulldown / lateral_raise / lu_raise = 0.00–0.05`.
   - **Composite Axial Dose**: $A_t^{\text{ax}} = \sum_{\ell \in \{\text{sq, dl}\}} \xi_{t,\ell}^{\text{axial}} D_{t,\ell}^{\text{eff}}$.

---

## 2. Four Parameterized Stochastic Morphisms (Markov Kernels)

1. **Intra-Level Individual Controlled Transition Morphism**:
   $$f_{t \to t+1}^{(\text{ind})}: \left(\mathcal{D}_t^{(\text{ind})} \otimes \mathcal{A}_t\right) \otimes U_{\Theta} \longrightarrow \mathcal{D}_{t+1}^{(\text{ind})}$$
   With inter-session elapsed days $\Delta\tau_t > 0$, decay rates $r_K(\Delta\tau_t) = e^{-\Delta\tau_t / \tau_K}$ and $r_F(\Delta\tau_t) = e^{-\Delta\tau_t / \tau_F}$ ($0 < \tau_F < \tau_K$):
   - **Concave Neuromuscular Adaptation**:
     $$K_{t+1,\ell} \mid (K_{t,\ell}, A_t; \Theta) \sim \mathcal{N}\!\left(K_{\ell}^{\text{base}} + r_K(\Delta\tau_t)\left(K_{t,\ell} - K_{\ell}^{\text{base}}\right) + g_{K,\ell} \ln\!\left(1 + D_{t,\ell}^{\text{eff}}\left[1 + \eta_{\text{var}}(1 - \rho_{t,\ell}^{\text{spec}})\right]\right), \; \sigma_{K,\ell}^2 \Delta\tau_t\right)$$
   - **Convex Coupled Multiplex Tissue Fatigue & Nociceptive Load**:
     $$F_{t+1,\ell} \mid (F_t, A_t; \Theta) \sim \mathcal{N}_{+}\!\left(r_F(\Delta\tau_t) F_{t,\ell} + g_{F,\ell} D_{t,\ell}^{\text{eff}} + \mathbb{I}_{\ell \in \{\text{sq,dl}\}} \left[c_{\text{ax}} \left(A_t^{\text{ax}}\right)^2 + c_{\text{int}} F_{t,\ell} A_t^{\text{ax}}\right] + \mathbb{I}_{\ell = \text{bp}} c_{\text{arch}} \xi_{t,\text{bp}}^{\text{axial}} F_{t,\text{dl}}, \; \sigma_{F,\ell}^2 \Delta\tau_t\right)$$
   - **Emission & Informative MNAR Pain-Omission Likelihood**:
     $$\begin{aligned}
     R_{t,\ell}^{\text{ready}} \mid F_{t,\ell} &\sim \mathcal{N}\!\left(\gamma_{0,\ell} - \gamma_{1,\ell} F_{t,\ell}, \; \sigma_R^2\right), \\
     \mathbb{P}\!\left(P_{t,\ell} = 1 \mid F_{t,\ell}, A_t\right) &= \sigma\!\left(\alpha_{0,\ell} + \alpha_1 F_{t,\ell} + \alpha_2 \xi_{t,\ell}^{\text{axial}} D_{t,\ell}^{\text{eff}}\right), \\
     \mathbb{P}\!\left(O_{t,\ell} = 1 \mid F_{t,\ell}\right) &= \sigma\!\left(\alpha_{\text{omit},0} + \alpha_1 F_{t,\ell}\right), \\
     Y_{t,\ell} \mid (K_{t,\ell}, F_{t,\ell}, A_t, O_{t,\ell}=0) &\sim \mathcal{N}\!\left(K_{t,\ell} - \beta_\ell F_{t,\ell} - \delta_{\text{var},\ell}(1 - \rho_{t,\ell}^{\text{spec}}), \; \sigma_{Y,\ell}^2\right).
     \end{aligned}$$

2. **Intra-Level Population / Nomothetic Weekly Morphism**:
   $$f_{w \to w+1}^{(\text{pop})}: \left(\mathcal{D}_w^{(\text{pop})} \otimes \bar{\mathcal{A}}_w\right) \otimes U_{\Theta} \longrightarrow \mathcal{D}_{w+1}^{(\text{pop})}$$
   Parameterized by weekly Banister nomothetic priors $\theta^{(\text{pop})} = (\tau_K^{(0)}, \tau_F^{(0)}, g_K^{(0)}, g_F^{(0)}, c_{\text{ax}}^{(0)})$ pooled across the 3 lift partitions.

3. **Bottom-Up Recognition / Coarse-Graining Lens**:
   $$\phi_{ww}^{(\text{ind} \to \text{pop})}: \mathcal{D}_{w}^{(\text{ind, micro})} \otimes U_{\Theta} \longrightarrow \mathcal{D}_w^{(\text{pop})}$$
   We compare two candidate aggregation lenses to test **Hypothesis H3**:
   - $\phi_{ww}^{\text{naive}}$: Retains only weekly mean/total stimulus $\bar{D}_{w,\ell}^{\text{eff}}$, discarding intra-week axial variance $\mathrm{Var}_w(A_t^{\text{ax}})$ and variation shear $\xi^{\text{axial}}$.
   - $\phi_{ww}^{\text{aug}}$: Retains $(\bar{D}_{w,\ell}^{\text{eff}}, \bar{A}_w^{\text{ax}}, \mathrm{Var}_w(A_t^{\text{ax}}), \bar{\rho}_{w,\ell}^{\text{spec}})$—the sufficient second-order moment statistic for the quadratic axial fatigue kernel.

4. **Top-Down Generative / Hierarchical Shrinkage Lens**:
   $$\psi_{ww}^{(\text{pop} \to \text{ind})}: \mathcal{D}_w^{(\text{pop})} \otimes U_{\Theta} \longrightarrow \mathcal{D}_w^{(\text{ind, micro})}$$
   Induces Empirical Bayes shrinkage regularizing single-athlete ($N = 1, T = 21$) parameter estimation so $\mathbf{G}_{\text{Fisher}}(\Theta)$ remains strictly positive-definite.

---

## 3. Master Equation: Total Epistemic Free Energy & Natural Gradient Flow

$$\mathcal{F}_{\text{epist}}(\mathbb{K}) = \mathcal{F}_{\text{intra}}^{(\text{ind})} + \mathcal{F}_{\text{intra}}^{(\text{pop})} + \mathcal{F}_{\text{inter}}(\mathbf{\Phi}, \mathbf{\Psi}) + \underbrace{\mathcal{F}_{\text{trans}} + \mathcal{F}_{\text{square}} + \mathcal{F}_{\text{profunctor}}}_{\mathcal{F}_{\text{comm}}}$$

Parameter calibration evolves on $(\mathcal{M}_{\Theta}, \mathbf{G}_{\text{Fisher}})$ via Levenberg-Marquardt damped Natural Gradient descent:
$$\Theta^{(k+1)} = \Theta^{(k)} - \eta_k \left(\mathbf{G}_{\text{Fisher}}\!\left(\Theta^{(k)}\right) + \epsilon \mathbf{I}_m\right)^{-1} \nabla_{\Theta} \mathcal{F}_{\text{epist}}\!\left(\Theta^{(k)}\right), \qquad \epsilon > 0.$$

---

## 4. Verified 11-Slice Controlled Causal Foliar String Diagram $\mathcal{E}_{w, w+1}^{\text{do}(\pi)}$

Every wire duplication uses an explicit comonoid copy $\Delta_X: X \to X \otimes X$, every marginalization uses $!_X: X \to I$, and **comonoid duplication never slides left of a noisy Markov kernel or stochastic policy** ($\Delta_Y \circ k \neq (k \otimes k) \circ \Delta_X$):

$$\mathcal{E}_{w, w+1}^{\text{do}(\pi)} = \mathrm{Tr}^{U_{\Theta}}_{\mathcal{D}_w^{(\text{ind})} \otimes \mathcal{D}_w^{(\text{pop})}, \, \mathbb{R}_{\ge 0}} \Big( \mathcal{F}_{\text{local, causal}}^{(w,w+1)} \circ \sigma_{\text{collect}} \circ \mathcal{M}_{\text{stage2}} \circ \sigma_{\text{stage2}} \circ \Delta_{\text{post1}} \circ \mathcal{M}_{\text{stage1}} \circ \mathcal{W}_{\text{route}} \circ \Delta_{A_w}^{(3)} \circ \mathrm{do}_{\pi} \circ \mathcal{W}_{\text{policy}} \circ \Delta_{\text{init}} \Big)$$

Verified via `verify_foliar_diagram` (`epistemic-graph-mcp`) across all 11 sequential slices (`Check 1`–`Check 4` = `PASS`, `0` errors):
- **Slices 1–4**: Duplicate $\mathcal{D}_w^{(\text{ind})}$ and $U_{\Theta}$, apply interventional policy surgery $\mathrm{do}_{\pi}: \mathcal{D}_w^{(\text{ind})} \otimes U_{\Theta} \to \mathcal{A}_w$, and duplicate the realized action wire $\Delta_{\mathcal{A}_w}^{(3)}$ *downstream* of $\mathrm{do}_{\pi}$.
- **Slices 5–7**: Route wires into parallel Stage-1 morphisms $\phi_{ww}^{(\text{ind}\to\text{pop})} \otimes f_{w\to w+1}^{(\text{ind})} \otimes f_{w\to w+1}^{(\text{pop})}$, then duplicate $\Delta_{\mathcal{D}_{w+1}^{(\text{ind})}}$ and $\Delta_{\mathcal{D}_{w+1}^{(\text{pop})}}$ *downstream* of Stage-1 stochastic transitions.
- **Slices 8–11**: Execute Stage-2 commutation paths $f_{w\to w+1}^{(\text{pop})} \circ \phi_{ww}$ vs. $\phi_{w+1,w+1} \circ f_{w\to w+1}^{(\text{ind})}$ and top-down decoder $\psi_{w+1,w+1}$, collect wires into $\mathcal{F}_{\text{local, causal}}^{(w,w+1)}$, and close the trace on $U_{\Theta}$.

---

## 5. Five-Stage Analytical Derivations

### Stage 1: Formal Problem Statement
Given micro-state vector $X = (K, F, A_{\text{ax}})^\top \in \mathbb{R}^3$ with intra-week covariance $\Sigma_w^{(\text{ind})} = \mathrm{diag}(\mathrm{Var}_K, \mathrm{Var}_F, \mathrm{Var}_A) \succ 0$ and nonlinear individual drift $\mu(X) = (\mu_1(X), \mu_2(X))^\top$:
$$\mu_1(K, F, A_{\text{ax}}) = r_K K + g_K \ln(1 + A_{\text{ax}}), \qquad \mu_2(K, F, A_{\text{ax}}) = r_F F + g_F A_{\text{ax}} + c_{\text{ax}} A_{\text{ax}}^2 + c_{\text{int}} F A_{\text{ax}}$$
with conditional transition covariance $\Sigma_{w+1 \mid w} = \mathrm{diag}(\sigma_K^2, \sigma_F^2) \succ 0$:
1. Derive the stationary Euler-Lagrange optimal nomothetic law $f_{w\to w+1}^{(\text{pop})*}$ minimizing $w_{w}^{(\text{pop})} D_{\mathrm{KL}}(p_{w+1\mid w}^{(\text{pop})} \Vert f_{w\to w+1}^{(\text{pop})}) + \lambda_w D_{\mathrm{KL}}(\mathrm{Lan}_{\phi_{ww}}(\phi_{w+1} \circ f_{w\to w+1}^{(\text{ind})}) \Vert f_{w\to w+1}^{(\text{pop})})$.
2. Derive the exact second-order Hypothesis **H2** Fisher-Rao curvature lower bound on $\mathcal{F}_{\text{square}}^{(w, w+1)}$ under mean-only coarse-graining $\phi_{ww}^{\text{naive}}(X) = \bar{X}$.

### Stage 2: Explicit Assumption Register
- **(A1) Common Measure Support**: All conditional transition densities are mutually absolutely continuous wrt Lebesgue measure on $\mathbb{R}^2$ ($D_{\mathrm{KL}} < \infty$).
- **(A2) Strict Positive-Definiteness**: $\Sigma_w^{(\text{ind})} \succ 0$, $\Sigma_{w+1\mid w} \succ 0$, and regularized Fisher matrix $\mathbf{G}_{\text{Fisher}}(\Theta) + \epsilon \mathbf{I} \succ 0$, with $A_{\text{ax}} \ge 0$.
- **(A3) Smoothness**: $\mu \in C^\infty(\mathbb{R} \times \mathbb{R} \times (-1, \infty); \mathbb{R}^2)$.

### Stage 3: Step-by-Step Variational & Tensor Contraction Derivation

**Part A — Left Kan Extension Nomothetic Barycenter**:
Introducing normalization Lagrange multiplier $\zeta(x_w)$ for $\int f^{(\text{pop})}(y \mid x_w)\,dy = 1$, the functional derivative of $\mathcal{L}[f^{(\text{pop})}]$ wrt $f^{(\text{pop})}(y \mid x_w)$ is:
$$\frac{\delta \mathcal{L}}{\delta f^{(\text{pop})}(y \mid x_w)} = -\frac{w_w^{(\text{pop})} p^{(\text{pop})}(y \mid x_w) + \lambda_w \, q_{\text{Lan}}(y \mid x_w)}{f^{(\text{pop})}(y \mid x_w)} \quad \text{(forward KL)} \quad \text{or logarithmic pool under reverse/natural parameter projection.}$$
In exponential-family natural coordinates (minimizing weighted reverse-KL / M-projection of natural parameters as specified in `categorical-epistemic-architecture` §3):
$$f_{w\to w+1}^{(\text{pop})*}(y \mid x_w) \propto \left[p_{w+1\mid w}^{(\text{pop})}(y \mid x_w)\right]^{\alpha_w} \left[\mathrm{Lan}_{\phi_{ww}}\!\left(\phi_{w+1} \circ f_{w\to w+1}^{(\text{ind})}\right)(y \mid x_w)\right]^{1 - \alpha_w}, \qquad \alpha_w = \frac{w_w^{(\text{pop})}}{w_w^{(\text{pop})} + \lambda_w}.$$
For Gaussian laws $\mathcal{N}(\mu_{\text{macro}}, \Sigma_{\text{macro}})$ and $\mathcal{N}(\mu_{\text{Lan}}, \Sigma_{\text{Lan}})$:
$$\Sigma_*^{-1} = \alpha_w \Sigma_{\text{macro}}^{-1} + (1 - \alpha_w)\Sigma_{\text{Lan}}^{-1}, \qquad \mu_* = \Sigma_*\left(\alpha_w \Sigma_{\text{macro}}^{-1}\mu_{\text{macro}} + (1 - \alpha_w)\Sigma_{\text{Lan}}^{-1}\mu_{\text{Lan}}\right).$$

**Part B — Second-Order Fisher-Rao Curvature Lower Bound (Hypothesis H2)**:
Computing Jacobian $J_\mu(\bar{X})$ and component Hessians $H_{\mu_1}(\bar{X}), H_{\mu_2}(\bar{X})$:
$$J_\mu(\bar{X}) = \begin{bmatrix} r_K & 0 & \frac{g_K}{\bar{A}_{\text{ax}} + 1} \\ 0 & r_F + c_{\text{int}}\bar{A}_{\text{ax}} & g_F + 2c_{\text{ax}}\bar{A}_{\text{ax}} + c_{\text{int}}\bar{F} \end{bmatrix}, \quad H_{\mu_1} = \mathrm{diag}\!\left(0, 0, -\frac{g_K}{(\bar{A}_{\text{ax}} + 1)^2}\right), \quad H_{\mu_2} = \begin{bmatrix} 0 & 0 & 0 \\ 0 & 0 & c_{\text{int}} \\ 0 & c_{\text{int}} & 2c_{\text{ax}} \end{bmatrix}.$$
Contracting against $\Sigma_w^{(\text{ind})} = \mathrm{diag}(\mathrm{Var}_K, \mathrm{Var}_F, \mathrm{Var}_A)$ and $\Sigma_{w+1\mid w}^{-1} = \mathrm{diag}(\sigma_K^{-2}, \sigma_F^{-2})$:
1. **First-order Jacobian variance propagation**:
   $$\frac{1}{2}\mathrm{Tr}\!\left(\Sigma_{w+1\mid w}^{-1} J_\mu \Sigma_w^{(\text{ind})} J_\mu^\top\right) = \frac{r_K^2 \mathrm{Var}_K}{2\sigma_K^2} + \frac{g_K^2 \mathrm{Var}_A}{2\sigma_K^2(\bar{A}_{\text{ax}} + 1)^2} + \frac{(r_F + c_{\text{int}}\bar{A}_{\text{ax}})^2 \mathrm{Var}_F}{2\sigma_F^2} + \frac{(g_F + 2c_{\text{ax}}\bar{A}_{\text{ax}} + c_{\text{int}}\bar{F})^2 \mathrm{Var}_A}{2\sigma_F^2}.$$
2. **Second-order Jensen/Hessian curvature defect**:
   $$\mathrm{Tr}\!\left(H_{\mu_1}\Sigma_w^{(\text{ind})}\right) = -\frac{g_K \mathrm{Var}_A}{(\bar{A}_{\text{ax}} + 1)^2}, \qquad \mathrm{Tr}\!\left(H_{\mu_2}\Sigma_w^{(\text{ind})}\right) = 2 c_{\text{ax}} \mathrm{Var}_A,$$
   $$\frac{1}{8}\left\|\mathrm{Tr}\!\left(\nabla^2 \mu(\bar{X})\Sigma_w^{(\text{ind})}\right)\right\|_{\Sigma_{w+1\mid w}^{-1}}^2 = \frac{g_K^2 \, \mathrm{Var}_A^2}{8 \sigma_K^2 (\bar{A}_{\text{ax}} + 1)^4} + \frac{c_{\text{ax}}^2 \, \mathrm{Var}_A^2}{2 \sigma_F^2}.$$
Summing both terms yields the exact closed-form **H2** lower bound $\mathcal{B}_{\text{FR}}^{(w,w+1)} \le \mathcal{F}_{\text{square}}^{(w,w+1)}$.

### Stage 4: Asymptotic & Boundary Limit Checks
1. **Decoupled limit ($\lambda_w \to 0^+$)**: $\alpha_w \to 1 \implies (\mu_*, \Sigma_*) \to (\mu_{\text{macro}}, \Sigma_{\text{macro}})$.
2. **Rigid commutation limit ($\lambda_w \to \infty$)**: $\alpha_w \to 0 \implies (\mu_*, \Sigma_*) \to (\mu_{\text{Lan}}, \Sigma_{\text{Lan}})$.
3. **Deterministic / uniform intra-week dose limit ($\Sigma_w^{(\text{ind})} \to \mathbf{0}$)**: $\mathrm{Var}_K, \mathrm{Var}_F, \mathrm{Var}_A \to 0 \implies \mathcal{B}_{\text{FR}}^{(w,w+1)} = 0$.

### Stage 5: Symbolic Verification Parity
Verified identically via `epistemic-graph-mcp` (`derive_fisher_rao_bound` and `compute_nomothetic_barycenter_gaussian`) and [`scripts/verify_causal_derivations.py`](../scripts/verify_causal_derivations.py) (`exit 0`).

---

## 6. Causal Identification ($do$-Calculus / Sequential $g$-Computation) & Optimal Policy

### 6.1 Confounding Structure & Interventional Identification
In observational training logs, latent tissue fatigue $F_t$ drives pre-session readiness/pain symptoms $R_t$, which directly modify the athlete's chosen session prescription $A_t$ (`R_t -> A_t`, auto-regulation) while $F_t$ simultaneously suppresses realized e1RM $Y_t$ and elevates omission probability $O_t$:
$$A_{t-1} \longrightarrow \mathcal{Z}_t \longrightarrow R_t \longrightarrow A_t \longrightarrow \mathcal{Z}_{t+1} \longrightarrow Y_{t+1}, \qquad \mathcal{Z}_t \longrightarrow Y_t.$$
Conditioning naively on future readiness or regressing $Y_t$ on contemporaneous $A_t$ induces confounding by indication and collider/over-control bias. Under sequential exchangeability given filtered state belief $b_t(\mathcal{Z}_t) = p(\mathcal{Z}_t \mid H_t)$ ($H_t = (R_{1:t}, A_{1:t-1}, Y_{1:t-1}, P_{1:t-1}, O_{1:t-1})$) and positivity within an empirical dose trust region $\Pi_\delta$, the interventional distribution under candidate coaching policy $\pi = (\pi_1, \dots, \pi_T)$ is identified by **Robins' Sequential $g$-Computation Formula**:
$$p\!\left(\mathcal{Z}_{1:T+1}, Y_{1:T}, P_{1:T}, O_{1:T} \;\middle|\; \mathrm{do}(A_{1:T} = \pi), \Theta\right) = p(\mathcal{Z}_1 \mid \Theta) \prod_{t=1}^{T} p(R_t \mid \mathcal{Z}_t; \Theta) \, \pi_t(A_t \mid R_t) \, p(Y_t, P_t, O_t \mid \mathcal{Z}_t, A_t; \Theta) \, f_{t\to t+1}^{(\text{ind})}(\mathcal{Z}_{t+1} \mid \mathcal{Z}_t, A_t; \Theta).$$

### 6.2 Risk-Adjusted Counterfactual Utility & Positivity Trust Region
We rank candidate recommendations $\pi \in \Pi_\delta$ by expected terminal competition e1RM gain across Squat, Bench, and Deadlift minus cumulative pain/omission hazard:
$$\mathcal{J}(\pi) = \mathbb{E}_{p(\cdot \mid \mathrm{do}(\pi), \hat{\Theta})} \left[ \sum_{\ell \in \{\text{sq, bp, dl}\}} \left( \hat{Y}_{T+1,\ell}^{\text{comp}} - Y_{1,\ell}^{\text{comp}} \right) - \lambda_{\text{pain}} \sum_{t=1}^{T} \sum_{\ell} \mathbb{P}\!\left(P_{t,\ell} = 1 \lor O_{t,\ell} = 1\right) \right]$$
subject to the **Positivity Trust-Region Constraint**:
$$\bar{D}_{\mathrm{KL}}\!\left(\pi \;\middle\Vert{}\; \pi_{\text{obs}}\right) = \frac{1}{T}\sum_{t=1}^{T} D_{\mathrm{KL}}\!\left(\pi_t(\cdot \mid R_t) \;\middle\Vert{}\; \pi_{\text{obs}}(\cdot \mid R_t)\right) \le \delta, \qquad A_{t,\ell} \in \mathrm{conv}\!\left(\{A_{\tau,\ell}^{\text{obs}}\}_{\tau=1}^T\right).$$

### 6.3 Evaluated Counterfactual Coaching Regimes (`P0`–`P4`)
- **`P0_factual_observed`**: Actual 21-session trajectory recorded in `data/powerlifting.sqlite`.
- **`P1_naive_linear_axial_overload`**: Negative control continuing monotonic axial barbell load/set escalation without variation unloading ($\xi^{\text{axial}} \to 0.95+$ on lower body).
- **`P2_axial_sparing_variation_swap`**: Matches `P0` lower-body effective hypertrophy/strength dose $D_{t,\ell}^{\text{eff}}$ while (i) keeping Wednesday `sumo_deadlift` strictly submaximal (`RPE <= 6`, avoiding `W4`'s `250 kg` single spike ahead of Friday `255 kg x 5` `competition_deadlift`) and (ii) retaining hip-loaded `belt_squat` ($\xi^{\text{axial}} = 0.05$) in place of high-shear `100 kg` `bulgarian_split_squat` ($\xi^{\text{axial}} = 0.65$).
- **`P3a_distributed_submax_bench` vs. `P3b_concentrated_high_rpe_bench`**: Compares `P_ATHLETE`'s actual 4x/week distributed submaximal variation mix (`Comp` + `Medium Grip` + `2ct Pause` + `Close Grip Larsen` at `@6–7.5` + shoulder primer) against equal weekly stimulus concentrated into 2 high-RPE (`@9+`) competition-bench sessions.
- **`P4_closed_loop_trust_region_optimal`**: Readiness-adaptive policy $\pi^*(R_t)$ optimizing $\mathcal{J}(\pi)$ within $\bar{D}_{\mathrm{KL}}(\pi \Vert \pi_{\text{obs}}) \le \delta$, modulating axial shear $\xi_{t}^{\text{axial}}$ and volume dose automatically whenever pre-session lumbar/joint readiness drops below threshold.

---

## 7. Hypotheses H1–H3 & Mandatory Pathology Audit Gates

1. **H1 (Double-Category Pasting Law)**: $\sqrt{\mathcal{F}_{\text{square}}^{(w_1, w_3)}} \le \sqrt{\mathcal{F}_{\text{square}}^{(w_1, w_2)}} + \sqrt{\mathcal{F}_{\text{square}}^{(w_2, w_3)}}$ tested across multi-week blocks $(1,3,5)$ and $(1,2,4)$.
2. **H2 (Fisher-Rao Curvature Floor)**: Empirical quadrature 2-cell defect $\mathcal{F}_{\text{square}}^{(w, w+1)} \ge \mathcal{B}_{\text{FR}}^{(w,w+1)}$ (exact symbolic RHS from Stage 3B).
3. **H3 (Profunctor Sufficiency)**: $\mathcal{F}_{\text{profunctor}}(\phi^{\text{aug}}) < \mathcal{F}_{\text{profunctor}}(\phi^{\text{naive}})$, quantifying the reduction in conditional mutual information defect when intra-week axial spike variance $\mathrm{Var}_w(A_t^{\text{ax}})$ is added to the weekly planning summary.
4. **Mandatory Numerical Pathology Checks**:
   - Fisher conditioning $\kappa(\mathbf{G}_{\text{Fisher}}(\hat{\Theta}))$ and minimum eigenvalue $\lambda_{\min}(\mathbf{G}_{\text{Fisher}})$.
   - Gauss-Hermite quadrature error $|\mathcal{F}_{\text{epist}}(Q=31) - \mathcal{F}_{\text{epist}}(Q=15)|$.
   - Stiffness sensitivity sweep $\lambda_w \in \{0.01, 0.1, 1.0, 10.0, 100.0\}$ testing invariance of policy ranking `P0`–`P4`.


---

## 8. Receding-Horizon Weekly Plan Inference & Top-Down Lens Synthesis ($\psi_{ww}^{(\text{pop}\to\text{ind})}$)

### 8.1 Pre-Week Bayesian Readiness Assimilation
At the Monday entry boundary of target week $w$, given filtered belief $b_{w,0}(\mathcal{Z}_{w,0}) = \prod_{\ell} \mathcal{N}(K_{w,0,\ell}; \mu_{K,0,\ell}, \sigma_{K,0,\ell}^2)\,\mathcal{N}_+(F_{w,0,\ell}; \mu_{F,0,\ell}, \sigma_{F,0,\ell}^2)$ and optional pre-week readiness report $R_{w,\text{pre}} = \{(R_{w,\ell}^{\text{ready}}, P_{w,\ell}^{\text{pre}})\}_{\ell}$, Bayesian assimilation updates the belief via 2D Gauss-Hermite quadrature prior to planning:
$$b_{w,0}^+(K_{w,0}, F_{w,0}) \propto b_{w,0}(K_{w,0}, F_{w,0}) \prod_{\ell \in \{\text{sq,bp,dl}\}} \mathcal{N}\!\left(R_{w,\ell}^{\text{ready}}; \; \gamma_0 - \gamma_1 F_{w,0,\ell}, \sigma_R^2\right) \, \mathbb{P}\!\left(P_{w,\ell}^{\text{pre}} \;\middle|\; F_{w,0,\ell}; \hat{\Theta}\right).$$

### 8.2 Variational Control-as-Inference (Receding-Horizon Expected Free Energy)
Let a 5-day powerlifting microcycle (`Mon..Fri`, inter-session elapsed intervals $\Delta\tau = (1, 1, 1, 1, 3)\text{ days}$) be parameterized over the empirically active slot set $\mathcal{S}_{\text{active}} \subset \{1..5\} \times \{\text{sq, bp, dl}\}$ (`Mon: SQ+BP`, `Tue: BP+DL_pull`, `Wed: DL+SQ`, `Thu: BP+DL_pull`, `Fri: DL+SQ`) by continuous slot vector $\mathbf{u}_w = \{(D_{w,d,\ell}^{\text{eff}}, \rho_{w,d,\ell}^{\text{spec}}, \xi_{w,d,\ell}^{\text{axial}})\}_{(d,\ell) \in \mathcal{S}_{\text{active}}} \in \mathcal{M}_{\mathcal{U}}$.

Because $\tau_F < \tau_K$, greedy $H = 1$ untapered maximization degenerates toward acute deloading. Introducing binary optimality variable $\mathcal{O}_H = 1$ over an $H$-week receding horizon ($H = 3$ training weeks followed by an identical 7-day post-horizon evaluation taper $U_{\text{taper}} = 0$) and empirical habit prior $p_{\text{hab}}(\mathbf{u}) = \mathcal{N}(\mathbf{u}_{\text{hab}}, \Sigma_{\text{hab}})$, minimizing $D_{\mathrm{KL}}(q(\mathbf{u}_w, \mathcal{Z}) \Vert p(\mathbf{u}_w, \mathcal{Z} \mid \mathcal{O}_H = 1, b_{w,0}^+))$ yields the **Expected Causal Free Energy**:
$$\mathcal{G}_H\!\left(\mathbf{u}_w \;\middle|\; b_{w,0}^+, \hat{\Theta}\right) = -\mathbb{E}_{p(\mathcal{Z} \mid b_{w,0}^+, \mathrm{do}(\mathbf{u}_w, \mathbf{u}_{\text{cont}}^{(1:H-1)}), \hat{\Theta})}\!\left[\sum_{\ell} \Delta Y_{w+H,\ell}^{\text{peaked}} - \lambda_{\text{pain}} \sum_{h=0}^{H-1}\sum_{d=1}^{5}\sum_{\ell}\left(p_{\text{pain}}(Z_{h,d,\ell}, u_{h,d,\ell}) + 2 p_{\text{omit}}(Z_{h,d,\ell})\right)\right] + \tau_{\text{KL}} D_{\mathrm{KL}}\!\left(\mathbf{u}_w \;\middle\Vert{}\; \mathbf{u}_{\text{hab}}\right)$$
minimized via Cross-Entropy Method (CEM) trust-region warm-start followed by damped Riemannian Natural Policy Gradient ($\mathbf{G}_{\mathcal{U}}(\mathbf{u}) = \Sigma_{\text{hab}}^{-1} + J_{\text{traj}}^\top W J_{\text{traj}}$) and projected L-BFGS-B/BFGS subject to the positivity trust-region constraint:
$$D_{\mathrm{KL}}\!\left(\mathbf{u}_w \;\middle\Vert{}\; \mathbf{u}_{\text{hab}}\right) = \frac{1}{2|\mathcal{S}_{\text{active}}|}\left(\mathbf{u}_w - \mathbf{u}_{\text{hab}}\right)^\top \Sigma_{\text{hab}}^{-1}\left(\mathbf{u}_w - \mathbf{u}_{\text{hab}}\right) \le \delta_{\text{trust}} = 0.50\text{ nats}.$$

### 8.3 Top-Down Decoder Lens $\psi_{ww}^{(\text{pop}\to\text{ind})}$ & Barbell Prescription Synthesis
Given optimal daily slot targets $u_{w,d,\ell}^* = (D_{w,d,\ell}^{\text{eff}*}, \rho_{w,d,\ell}^{\text{spec}*}, \xi_{w,d,\ell}^{\text{axial}*})$ and predicted day-$d$ available layer strength $\hat{Y}_{w,d,\ell}^{\text{comp}} = \hat{K}_{w,d,\ell} - \hat{\beta}_\ell \hat{F}_{w,d,\ell}$, the top-down generative lens $\psi_{ww}^{(\text{pop}\to\text{ind})}$ synthesizes concrete exercises $m \in \mathcal{L}_{\text{movements}}(d, \ell)$:
1. **Axial-Shear & Specificity Selection**: Selects movement combinations $\{m_k\}$ matching $(\rho_{w,d,\ell}^{\text{spec}*}, \xi_{w,d,\ell}^{\text{axial}*})$ (e.g., shifting Friday lower accessory to `belt_squat` when $\xi_{5,\text{sq}}^* < 0.35$, Monday bench to `feet_up_bench_press` under elevated lumbar fatigue, or Bench primary slots toward `two_count_pause_bench_press` / `medium_grip_bench_press` + `lu_raise` under elevated shoulder fatigue).
2. **Inverse Epley-RPE Load Rounding**: Using empirical exercise-to-competition strength ratio $\gamma_{\text{mv}}(m)$ calibrated from `powerlifting.sqlite` and equipment rounding quantum $\Delta w_m \in \{2.5\text{ kg}, 2.0\text{ kg}, \text{bw}\}$:
   $$W_{w,d,m}^* = \Delta w_m \cdot \mathrm{round}\!\left(\frac{\gamma_{\text{mv}}(m)\,\hat{Y}_{w,d,\ell}^{\text{comp}}}{\Delta w_m \left(1 + \frac{R_m + (10 - E_{w,d,m}^*)}{30}\right)}\right).$$
3. **Integer Set Allocation & Round-Trip Coherence Audit**: Solves integer set counts $S_{w,d,m}^* \in \{1..6\}$ minimizing dose reconstruction loss and verifies round-trip lens coherence:
   $$\mathcal{D}_{\text{lens}}\!\left(\mathbf{u}_w^*\right) = \mathrm{RMSE}\!\left(\phi_{ww}\!\left(\psi_{ww}(\mathbf{u}_w^*)\right), \; \mathbf{u}_w^*\right) < 0.08\text{ reference-session units}.$$


---

## 9. Scale-Invariant Nomothetic RPE Policy Extraction & Stochastic Disturbance Rejection

### 9.1 Analytical Scale-Invariance Theorem ($\alpha = \text{pop}$ Lift)
Let any athlete at scale $\kappa > 0$ possess day-$d$ available layer competition 1RM $Y_{d,\ell}^{\text{avail}}(\kappa) = \kappa Y_{d,\ell}^{(0)}$ and anchor capacity $K_{1,\ell}(\kappa) = \kappa K_{1,\ell}^{(0)}$, with movement-to-competition ratio $\gamma_{\text{mv}}(a) > 0$. Under an **RPE + `-%` Load-Drop Prescription** $\pi_{\text{RPE}} = (a, S_{\text{top}}, R_{\text{top}}, E_{\text{top}}, S_{\text{bo}}, R_{\text{bo}}, \delta_{\text{drop}})$ containing **zero fixed kilogram loads**:
1. **Top-Set Relative Intensity**:
   $$\iota_{\text{top}}(R_{\text{top}}, E_{\text{top}}) = \frac{W_{\text{top}}(\kappa)}{\gamma_{\text{mv}}(a) Y_{d,\ell}^{\text{avail}}(\kappa)} = \frac{30}{40 + R_{\text{top}} - E_{\text{top}}}.$$
2. **Backoff Relative Intensity & Valid Epley Domain ($E \in [6.0, 10.0]$)**:
   $$\iota_{\text{bo}}(R_{\text{top}}, E_{\text{top}}, \delta_{\text{drop}}) = (1 - \delta_{\text{drop}})\,\iota_{\text{top}}(R_{\text{top}}, E_{\text{top}}).$$
   Because the linear Epley slope ($1/30$ per RIR) is calibrated for $E \in [6.0, 10.0]$ and under-represents curvilinear bar-speed reserve below `@6.5`, empirical powerlifting `-10%` to `-12%` load drops off a `5 @ 7.0–7.5` top set (e.g., `255 kg x 5 @ 7 -> 225 kg 3x5 @ 6`, `-11.8%` in `S_18`) map to sub-threshold effort $E_{\text{bo}} \in [5.5, 6.0]$ (`@<=6.0`).
3. **Dimensionless Scale-Free Stimulus Dose**:
   Let $\tilde{r}_{d,\ell} = Y_{d,\ell}^{\text{avail}}(\kappa) / K_{1,\ell}(\kappa) = Y_{d,\ell}^{(0)} / K_{1,\ell}^{(0)}$ denote dimensionless relative readiness (independent of $\kappa$). Then every set's normalized stimulus dose:
   $$d_{\text{set}}(a, R, E; \tilde{r}_{d,\ell}) = \frac{w_{\text{role}}(a)\,\gamma_{\text{mv}}(a)\,\tilde{r}_{d,\ell}}{20.0} \cdot R \cdot \iota(R, E) \cdot \left(0.55 + 0.45\,\sigma(E - 7.0)\right)$$
   is **identically invariant to $\kappa$** ($\frac{\partial d_{\text{set}}}{\partial \kappa} \equiv 0$). Consequently, when capacity gain parameters scale homologously with baseline strength ($g_{K,\ell}(\kappa) = \kappa g_{K,\ell}^{(0)}$, $\beta_\ell(\kappa) = \kappa \beta_\ell^{(0)}$ as already parameterized by `scale_l = K_base[l] / 200.0`), both **relative percentage strength gain $\Delta Y^{\text{peaked}}(\kappa) / K_{1,\ell}(\kappa)$** and **fatigue/pain trajectories $F_{t,\ell}, \mathbb{P}(\text{Pain}_{t,\ell})$** are strictly invariant across all athlete strength scales $\kappa > 0$.

### 9.2 Four-Tier Biomechanical Axial-Shear Taxonomy
To decouple the weekly plan from athlete-specific exercise names while preserving causal lumbar and joint mechanics, every functional slot maps to one of four scale-free Axial-Shear Tiers:
- **`Tier 1 (High Axial, xi in [0.85, 1.00])`**: Free-weight axial barbell squats, competition deadlifts, and free-weight hinge variations (`Sumo / RDL / Good Morning`).
- **`Tier 2 (Supported / Moderate Axial, xi in [0.20, 0.45])`**: Arched barbell bench press (`Competition / 2ct Pause / Medium-Grip / Close-Grip`), back-supported `Hack Squat`, and bodyweight `Unilateral Back Extension`.
- **`Tier 3 (Hip-Belted / Unarched Low-Shear, xi in [0.05, 0.12])`**: Hip-loaded `Belt Squat`, unarched `Feet-Up Bench`, leg-drive-free `Larsen Press`, `Incline DB Press`, `Seated/Chest-Supported Row`, and `Vertical Pulls`.
- **`Tier 4 (Zero-Axial Isolation & Mobility Primer, xi in [0.00, 0.05])`**: `Leg Extensions`, `Leg Curls`, `Lateral/Rear-Delt Raises`, `Arm Isolation`, and scapulohumeral primers (`Lu Raises / External Rotations`).

### 9.3 Stochastic Disturbance Rejection vs. Fixed-Kilogram Plans
Suppose daily biological readiness fluctuates around forecast available strength via $Y_{d,\ell}^{\text{true}} = \hat{Y}_{d,\ell}\exp(\zeta_{d,\ell} - \frac{1}{2}\sigma_{\text{day}}^2)$, $\zeta_{d,\ell} \sim \mathcal{N}(0, \sigma_{\text{day}}^2)$.
- **Open-Loop Fixed-Weight Plan ($\Pi_{\text{kg}}$)**: Prescribes pre-calculated load $W_{\text{fixed}} = \iota(R, E^*)\hat{Y}_{d,\ell}$. Realized effort shifts randomly to:
  $$\tilde{E}_{\text{kg}}(\zeta_{d,\ell}) = \mathrm{clamp}\!\left(10 + R - 30\left(\frac{Y_{d,\ell}^{\text{true}}}{W_{\text{fixed}}} - 1\right), \; 4.0, \; 10.5\right).$$
  On negative readiness shocks ($\zeta_{d,\ell} < 0$), $\tilde{E}_{\text{kg}} \to 10+$, inflating convex effort cost $\sigma(\tilde{E} - 7.0)$, rep failure/stall risk, and quadratic fatigue curvature $c_{\text{ax}}(A^{\text{ax}})^2$ via Jensen's inequality.
- **Closed-Loop Auto-Regulated RPE Plan ($\Pi_{\text{RPE}}$)**: Even under realistic human RPE gauging noise $\eta_{\text{RPE}} \sim \mathcal{N}(0, \sigma_{\text{RPE}}^2)$ ($\sigma_{\text{RPE}} = 0.35$), realized effort $\tilde{E}_{\text{RPE}} = E^* + \eta_{\text{RPE}}$ has bounded, state-independent variance ($\sigma_{\text{RPE}}/30 \approx 1.17\%$ relative intensity SD vs. $\sigma_{\text{day}} = 4\%\text{–}8\%$), strictly reducing variance-induced overload when $\sigma_{\text{day}} > \frac{\sigma_{\text{RPE}}}{30\,\iota(R, E^*)}$, while state-contingent **Green / Amber / Red** readiness triggers further cap $E^*$ and swap `Tier 1/2` slots to `Tier 3` low-shear archetypes on low-readiness days.
