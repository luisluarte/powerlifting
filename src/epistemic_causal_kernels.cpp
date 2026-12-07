// [[Rcpp::depends(RcppArmadillo)]]
#include <RcppArmadillo.h>
#include <cmath>
#include <algorithm>
#include <vector>

using namespace Rcpp;

namespace {

inline double logistic_sigmoid(double z) {
  if (z >= 0.0) {
    double ez = std::exp(-z);
    return 1.0 / (1.0 + ez);
  } else {
    double ez = std::exp(z);
    return ez / (1.0 + ez);
  }
}

// Smooth C^infinity positive projection so Gauss-Hermite quadrature converges exponentially
inline double smooth_pos(double x, double sharpness = 10.0) {
  double sx = sharpness * x;
  if (sx > 30.0) return x;
  if (sx < -30.0) return std::exp(sx) / sharpness;
  return std::log1p(std::exp(sx)) / sharpness;
}

inline double log_sum_exp(const arma::vec& lv) {
  double mx = lv.max();
  if (!std::isfinite(mx)) return -1e30;
  double s = 0.0;
  for (arma::uword i = 0; i < lv.n_elem; ++i) {
    s += std::exp(lv[i] - mx);
  }
  return mx + std::log(s);
}

inline double gaussian_logpdf(double y, double mu, double sd) {
  double z = (y - mu) / sd;
  return -0.5 * std::log(2.0 * M_PI) - std::log(sd) - 0.5 * z * z;
}

// Golub-Welsch Gauss-Hermite nodes & weights for Z ~ N(0, 1)
void standard_normal_gh_rule(int Q, arma::vec& nodes, arma::vec& weights) {
  arma::mat J(Q, Q, arma::fill::zeros);
  for (int i = 0; i < Q - 1; ++i) {
    double b = std::sqrt(static_cast<double>(i + 1));
    J(i, i + 1) = b;
    J(i + 1, i) = b;
  }
  arma::vec eigval;
  arma::mat eigvec;
  arma::eig_sym(eigval, eigvec, J);
  nodes = eigval;
  weights.set_size(Q);
  for (int i = 0; i < Q; ++i) {
    weights[i] = eigvec(0, i) * eigvec(0, i);
  }
}

struct PhysParams {
  double tau_K;
  double tau_F;
  double g_K_lower;
  double g_K_bench;
  double g_F;
  double c_ax;
  double c_int;
  double beta_F;
  double alpha_0;
  double alpha_1;
};

PhysParams unpack_theta(const arma::vec& theta) {
  PhysParams p;
  p.tau_K     = std::exp(theta[0]);
  p.tau_F     = std::exp(theta[1]);
  p.g_K_lower = std::exp(theta[2]);
  p.g_K_bench = std::exp(theta[3]);
  p.g_F       = std::exp(theta[4]);
  p.c_ax      = std::exp(theta[5]);
  p.c_int     = std::exp(theta[6]);
  p.beta_F    = std::exp(theta[7]);
  p.alpha_0   = theta[8];
  p.alpha_1   = std::exp(theta[9]);
  return p;
}

} // namespace

// Exact Hypothesis H2 Symbolic Fisher-Rao Lower Bound (verified via epistemic-graph-mcp & SymPy)
// [[Rcpp::export]]
double fisher_rao_lower_bound_2d_cpp(
    double K_bar,
    double F_bar,
    double A_ax,
    double r_K,
    double g_K,
    double r_F,
    double g_F,
    double c_ax,
    double c_int,
    double var_K,
    double var_F,
    double var_A,
    double sig_K,
    double sig_F) {
  (void)K_bar;
  double term_hess =
      0.5 * std::pow(c_ax, 2) * std::pow(var_A, 2) / sig_F +
      0.125 * std::pow(g_K, 2) * std::pow(var_A, 2) / (sig_K * std::pow(A_ax + 1.0, 4));
  double term_jac =
      0.5 * std::pow(g_K, 2) * var_A / (sig_K * std::pow(A_ax + 1.0, 2)) +
      0.5 * std::pow(r_K, 2) * var_K / sig_K +
      0.5 * var_A * std::pow(2.0 * A_ax * c_ax + F_bar * c_int + g_F, 2) / sig_F +
      0.5 * var_F * std::pow(A_ax * c_int + r_F, 2) / sig_F;
  return term_hess + term_jac;
}

// Smooth C^infinity Gauss-Hermite State-Space Filter & Total Epistemic Free Energy Evaluator
// [[Rcpp::export]]
List evaluate_epistemic_free_energy_cpp(
    const arma::vec& theta,
    const arma::vec& prior_mean,
    const arma::vec& prior_sd,
    const arma::vec& dt_days,
    const arma::ivec& week_idx,
    const arma::mat& D_eff,          // T x 3 (sq, bp, dl) in standard-session units
    const arma::mat& rho_spec,       // T x 3
    const arma::mat& xi_axial,       // T x 3
    const arma::mat& Y_e1rm,         // T x 3
    const arma::imat& Y_obs_mask,    // T x 3
    const arma::mat& R_ready,        // T x 3
    const arma::imat& R_obs_mask,    // T x 3
    const arma::imat& Pain_flag,     // T x 3
    const arma::imat& Omit_flag,     // T x 3
    const arma::vec& K_base,         // 3: anchor baseline capacity (sq=236, bp=169, dl=312)
    double lambda_comm = 1.0,
    double kappa_inter = 0.5,
    double gamma_trans = 0.25,
    int Q = 15) {

  const int T = D_eff.n_rows;
  const int L = 3; // 0: squat, 1: bench, 2: deadlift
  PhysParams p = unpack_theta(theta);

  arma::vec gh_z, gh_w;
  standard_normal_gh_rule(Q, gh_z, gh_w);

  arma::mat K_mean(T + 1, L, arma::fill::zeros);
  arma::mat K_var(T + 1, L, arma::fill::zeros);
  arma::mat F_mean(T + 1, L, arma::fill::zeros);
  arma::mat F_var(T + 1, L, arma::fill::zeros);

  // Detraining floor 4.5% below active block baseline so chronic under-dosing detrains realistically
  arma::vec K_detrain = 0.955 * K_base;

  for (int l = 0; l < L; ++l) {
    K_mean(0, l) = K_base[l];
    K_var(0, l)  = (l == 1) ? 6.25 : 12.25;
    F_mean(0, l) = (l == 1) ? 0.90 : 0.45;
    F_var(0, l)  = 0.03;
  }

  const arma::vec sig_Y = {5.5, 3.6, 6.2};
  const arma::vec delta_var = {11.0, 10.0, 18.0};
  const double sig_R = 1.40;
  const double eta_var = 0.30;
  const double proc_sd_K = 1.25;
  const double proc_sd_F = 0.10;

  double nll_ind = 0.0;
  arma::mat pred_e1rm(T, L, arma::fill::zeros);
  arma::mat pred_pain_prob(T, L, arma::fill::zeros);

  for (int t = 0; t < T; ++t) {
    double A_ax_t = xi_axial(t, 0) * D_eff(t, 0) + xi_axial(t, 2) * D_eff(t, 2);

    for (int l = 0; l < L; ++l) {
      double mK = K_mean(t, l);
      double sK = std::sqrt(smooth_pos(K_var(t, l), 50.0) + 1e-4);
      double mF = F_mean(t, l);
      double sF = std::sqrt(smooth_pos(F_var(t, l), 50.0) + 1e-4);
      double scale_l = K_base[l] / 200.0;
      bool active_slot = (D_eff(t, l) > 0.01) || (Y_obs_mask(t, l) == 1) || (Omit_flag(t, l) == 1);

      int Q2 = Q * Q;
      arma::vec log_post(Q2);
      arma::vec grid_K(Q2), grid_F(Q2);
      double p_pain_acc = 0.0;
      double y_pred_acc = 0.0;

      // Session 1 lacked logged RPE (Epley @10 underestimate); widen observation SD on t == 0
      double sy_t = (t == 0) ? (2.2 * sig_Y[l]) : sig_Y[l];

      int idx = 0;
      for (int i = 0; i < Q; ++i) {
        double k_val = mK + sK * gh_z[i];
        for (int j = 0; j < Q; ++j) {
          double f_val = smooth_pos(mF + sF * gh_z[j], 12.0);
          double lw = std::log(gh_w[i] * gh_w[j] + 1e-30);
          double ll = 0.0;

          if (R_obs_mask(t, l) == 1 && std::isfinite(R_ready(t, l))) {
            double mu_r = 6.3 - 0.90 * f_val;
            ll += gaussian_logpdf(R_ready(t, l), mu_r, sig_R);
          }

          double logit_pain = p.alpha_0 + p.alpha_1 * f_val + 0.45 * p.alpha_1 * xi_axial(t, l) * D_eff(t, l);
          double prob_pain = logistic_sigmoid(logit_pain);
          if (active_slot) {
            double pp_c = 1e-6 + (1.0 - 2e-6) * prob_pain;
            ll += (Pain_flag(t, l) == 1) ? std::log(pp_c) : std::log(1.0 - pp_c);

            double logit_omit = (p.alpha_0 - 1.35) + p.alpha_1 * f_val;
            double prob_omit = 1e-6 + (1.0 - 2e-6) * logistic_sigmoid(logit_omit);
            ll += (Omit_flag(t, l) == 1) ? std::log(prob_omit) : std::log(1.0 - prob_omit);
          }

          double mu_y = k_val - (p.beta_F * scale_l) * f_val - delta_var[l] * (1.0 - rho_spec(t, l));
          if (Y_obs_mask(t, l) == 1 && Omit_flag(t, l) == 0 && std::isfinite(Y_e1rm(t, l))) {
            ll += gaussian_logpdf(Y_e1rm(t, l), mu_y, sy_t);
          }

          grid_K[idx] = k_val;
          grid_F[idx] = f_val;
          log_post[idx] = lw + ll;
          p_pain_acc += gh_w[i] * gh_w[j] * (active_slot ? prob_pain : 0.0);
          y_pred_acc += gh_w[i] * gh_w[j] * mu_y;
          ++idx;
        }
      }

      double log_Z = log_sum_exp(log_post);
      nll_ind -= log_Z;
      pred_pain_prob(t, l) = p_pain_acc;
      pred_e1rm(t, l) = y_pred_acc;

      arma::vec w_post = arma::exp(log_post - log_Z);
      double post_mK = arma::dot(w_post, grid_K);
      double post_mF = arma::dot(w_post, grid_F);
      double post_vK = smooth_pos(arma::dot(w_post, arma::square(grid_K - post_mK)), 50.0) + 1e-3;
      double post_vF = smooth_pos(arma::dot(w_post, arma::square(grid_F - post_mF)), 50.0) + 1e-4;

      double dt = std::max(0.5, dt_days[t]);
      double rK = std::exp(-dt / p.tau_K);
      double rF = std::exp(-dt / p.tau_F);
      double gK = (l == 1) ? p.g_K_bench : p.g_K_lower;

      double eff_stim = D_eff(t, l) * (1.0 + eta_var * (1.0 - rho_spec(t, l)));
      double next_mK = K_detrain[l] + rK * (post_mK - K_detrain[l]) + gK * std::log1p(eff_stim);
      double next_vK = rK * rK * post_vK + proc_sd_K * proc_sd_K * dt;

      double axial_overload = 0.0;
      if (l == 0 || l == 2) {
        double shared_F = 0.5 * (post_mF + F_mean(t, (l == 0) ? 2 : 0));
        axial_overload = p.c_ax * (A_ax_t * A_ax_t) + p.c_int * shared_F * A_ax_t;
      } else {
        axial_overload = 0.60 * p.c_int * xi_axial(t, 1) * F_mean(t, 2);
      }
      double next_mF = smooth_pos(rF * post_mF + p.g_F * D_eff(t, l) + axial_overload, 12.0) + 0.03;
      double deriv_F = rF + ((l == 0 || l == 2) ? (0.5 * p.c_int * A_ax_t) : 0.0);
      double next_vF = deriv_F * deriv_F * post_vF + proc_sd_F * proc_sd_F * dt;

      K_mean(t + 1, l) = next_mK;
      K_var(t + 1, l)  = next_vK;
      F_mean(t + 1, l) = next_mF;
      F_var(t + 1, l)  = next_vF;
    }
  }

  double kl_prior = 0.0;
  for (arma::uword d = 0; d < theta.n_elem; ++d) {
    double diff = (theta[d] - prior_mean[d]) / prior_sd[d];
    kl_prior += 0.5 * diff * diff;
  }
  double F_intra_ind = nll_ind + kl_prior;

  // Weekly Coarse-Graining across W = 5 weeks
  const int W = 5;
  arma::mat W_K_mean(W, L, arma::fill::zeros);
  arma::mat W_K_var(W, L, arma::fill::zeros);
  arma::mat W_F_mean(W, L, arma::fill::zeros);
  arma::mat W_F_var(W, L, arma::fill::zeros);
  arma::vec W_Aax_mean(W, arma::fill::zeros);
  arma::vec W_Aax_var(W, arma::fill::zeros);

  for (int w = 1; w <= W; ++w) {
    std::vector<int> s_idx;
    for (int t = 0; t < T; ++t) {
      if (week_idx[t] == w) s_idx.push_back(t);
    }
    int nw = std::max(1, static_cast<int>(s_idx.size()));
    std::vector<double> a_vals;
    for (int t : s_idx) {
      double a_val = xi_axial(t, 0) * D_eff(t, 0) + xi_axial(t, 2) * D_eff(t, 2);
      a_vals.push_back(a_val);
      for (int l = 0; l < L; ++l) {
        W_K_mean(w - 1, l) += K_mean(t, l) / nw;
        W_K_var(w - 1, l)  += K_var(t, l) / nw;
        W_F_mean(w - 1, l) += F_mean(t, l) / nw;
        W_F_var(w - 1, l)  += F_var(t, l) / nw;
      }
    }
    double sum_a = 0.0;
    for (double v : a_vals) sum_a += v;
    double m_a = smooth_pos(sum_a - 0.35, 10.0) + 0.35;
    double raw_var_a = 0.0;
    double mean_sess_a = sum_a / nw;
    for (double v : a_vals) raw_var_a += (v - mean_sess_a) * (v - mean_sess_a) / nw;
    double cap_var = (0.18 * m_a) * (0.18 * m_a);
    double v_a = cap_var * logistic_sigmoid((raw_var_a - 0.02) * 8.0) + 0.004;

    W_Aax_mean[w - 1] = m_a;
    W_Aax_var[w - 1]  = v_a;
  }

  PhysParams p_pop = unpack_theta(prior_mean);
  double rK_wk  = std::exp(-7.0 / p.tau_K);
  double rF_wk  = std::exp(-7.0 / p.tau_F);
  double rK_pop = std::exp(-7.0 / p_pop.tau_K);
  double rF_pop = std::exp(-7.0 / p_pop.tau_F);

  double sigK_wk = proc_sd_K * proc_sd_K * 7.0;
  double sigF_wk = proc_sd_F * proc_sd_F * 7.0;

  arma::vec F_square_wk(W - 1, arma::fill::zeros);
  arma::vec H2_bound_wk(W - 1, arma::fill::zeros);
  arma::vec F_prof_naive_wk(W - 1, arma::fill::zeros);
  arma::vec F_prof_aug_wk(W - 1, arma::fill::zeros);

  double F_intra_pop = 0.0;
  double F_inter = 0.0;

  for (int w = 0; w < W - 1; ++w) {
    double Kb = 0.5 * (W_K_mean(w, 0) + W_K_mean(w, 2));
    double Fb = smooth_pos(0.5 * (W_F_mean(w, 0) + W_F_mean(w, 2)) - 0.35, 10.0) + 0.35;
    double vK = 0.5 * (W_K_var(w, 0) + W_K_var(w, 2));
    double vF = smooth_pos((0.18 * Fb) * (0.18 * Fb) - smooth_pos((0.18 * Fb) * (0.18 * Fb) - 0.5 * (W_F_var(w, 0) + W_F_var(w, 2)), 40.0), 40.0);
    double Ab = W_Aax_mean[w];
    double vA = W_Aax_var[w];

    double s_vK = std::sqrt(vK);
    double s_vF = std::sqrt(vF);
    double s_vA = std::sqrt(vA);

    // Smooth C^infinity quadrature coordinates (exponential GH accuracy)
    double eff_Kb = 0.0, eff_Fb = 0.0, eff_Ab = 0.0;
    for (int i = 0; i < Q; ++i) {
      eff_Kb += gh_w[i] * (Kb + s_vK * gh_z[i]);
      eff_Fb += gh_w[i] * smooth_pos(Fb + s_vF * gh_z[i], 14.0);
      eff_Ab += gh_w[i] * smooth_pos(Ab + s_vA * gh_z[i], 14.0);
    }
    double eff_vK = 0.0, eff_vF = 0.0, eff_vA = 0.0;
    for (int i = 0; i < Q; ++i) {
      double dk = (Kb + s_vK * gh_z[i]) - eff_Kb;
      double df = smooth_pos(Fb + s_vF * gh_z[i], 14.0) - eff_Fb;
      double da = smooth_pos(Ab + s_vA * gh_z[i], 14.0) - eff_Ab;
      eff_vK += gh_w[i] * dk * dk;
      eff_vF += gh_w[i] * df * df;
      eff_vA += gh_w[i] * da * da;
    }

    H2_bound_wk[w] = fisher_rao_lower_bound_2d_cpp(
        eff_Kb, eff_Fb, eff_Ab, rK_wk, p.g_K_lower, rF_wk, p.g_F, p.c_ax, p.c_int,
        eff_vK, eff_vF, eff_vA, sigK_wk, sigF_wk);

    double mu1_bar = rK_wk * eff_Kb + p.g_K_lower * std::log1p(eff_Ab);
    double mu2_bar = rF_wk * eff_Fb + p.g_F * eff_Ab + p.c_ax * eff_Ab * eff_Ab + p.c_int * eff_Fb * eff_Ab;

    double sq_defect = 0.0;
    double mean_mu1 = 0.0, mean_mu2 = 0.0;
    double var_mu1 = 0.0, var_mu2 = 0.0;

    for (int i = 0; i < Q; ++i) {
      double k_x = Kb + s_vK * gh_z[i];
      for (int j = 0; j < Q; ++j) {
        double f_x = smooth_pos(Fb + s_vF * gh_z[j], 14.0);
        for (int m = 0; m < Q; ++m) {
          double a_x = smooth_pos(Ab + s_vA * gh_z[m], 14.0);
          double w3 = gh_w[i] * gh_w[j] * gh_w[m];

          double m1 = rK_wk * k_x + p.g_K_lower * std::log1p(a_x);
          double m2 = rF_wk * f_x + p.g_F * a_x + p.c_ax * a_x * a_x + p.c_int * f_x * a_x;

          double kl_pt = 0.5 * ((m1 - mu1_bar) * (m1 - mu1_bar) / sigK_wk +
                                (m2 - mu2_bar) * (m2 - mu2_bar) / sigF_wk);
          sq_defect += w3 * kl_pt;
          mean_mu1 += w3 * m1;
          mean_mu2 += w3 * m2;
          var_mu1  += w3 * m1 * m1;
          var_mu2  += w3 * m2 * m2;
        }
      }
    }
    var_mu1 = smooth_pos(var_mu1 - mean_mu1 * mean_mu1, 50.0) + 1e-6;
    var_mu2 = smooth_pos(var_mu2 - mean_mu2 * mean_mu2, 50.0) + 1e-6;
    F_square_wk[w] = sq_defect;

    double mu1_pop = rK_pop * eff_Kb + p_pop.g_K_lower * std::log1p(eff_Ab);
    double mu2_pop = rF_pop * eff_Fb + p_pop.g_F * eff_Ab + p_pop.c_ax * eff_Ab * eff_Ab + p_pop.c_int * eff_Fb * eff_Ab;
    F_intra_pop += 0.5 * ((mean_mu1 - mu1_pop) * (mean_mu1 - mu1_pop) / (sigK_wk + var_mu1) +
                          (mean_mu2 - mu2_pop) * (mean_mu2 - mu2_pop) / (sigF_wk + var_mu2));

    F_inter += kappa_inter * 0.5 * (std::log((sigK_wk + var_mu1) / sigK_wk) +
                                    std::log((sigF_wk + var_mu2) / sigF_wk));

    double var_F_given_naive = std::pow(p.g_F + 2.0 * p.c_ax * eff_Ab + p.c_int * eff_Fb, 2) * eff_vA +
                               2.0 * std::pow(p.c_ax * eff_vA, 2);
    double var_K_given_naive = std::pow(p.g_K_lower / (1.0 + eff_Ab), 2) * eff_vA;
    F_prof_naive_wk[w] = 0.5 * std::log1p(var_K_given_naive / sigK_wk) +
                         0.5 * std::log1p(var_F_given_naive / sigF_wk);

    double var_F_given_aug = std::pow(p.c_int, 2) * eff_vF * eff_vA;
    F_prof_aug_wk[w] = 0.5 * std::log1p(var_F_given_aug / sigF_wk);
  }

  double F_trans = 0.0;
  for (int w = 0; w < W - 2; ++w) {
    double A1 = W_Aax_mean[w];
    double A2 = W_Aax_mean[w + 1];
    double F0 = 0.5 * (W_F_mean(w, 0) + W_F_mean(w, 2));
    double F1_comp = rF_wk * F0 + p.g_F * A1 + p.c_ax * A1 * A1 + p.c_int * F0 * A1;
    double F2_comp = rF_wk * F1_comp + p.g_F * A2 + p.c_ax * A2 * A2 + p.c_int * F1_comp * A2;
    double A_avg = 0.5 * (A1 + A2);
    double rF_2wk = std::exp(-14.0 / p.tau_F);
    double F2_direct = rF_2wk * F0 + (p.g_F * A_avg + p.c_ax * A_avg * A_avg + p.c_int * F0 * A_avg) * (1.0 + rF_wk);
    F_trans += gamma_trans * 0.5 * (F2_comp - F2_direct) * (F2_comp - F2_direct) / (2.0 * sigF_wk);
  }

  double F_square_total = lambda_comm * arma::sum(F_square_wk);
  double F_prof_total   = 0.5 * arma::sum(F_prof_aug_wk);
  double F_epist_total  = F_intra_ind + F_intra_pop + F_inter + F_trans + F_square_total + F_prof_total;

  return List::create(
      Named("F_epist")             = F_epist_total,
      Named("F_intra_ind")         = F_intra_ind,
      Named("F_intra_pop")         = F_intra_pop,
      Named("F_inter")             = F_inter,
      Named("F_trans")             = F_trans,
      Named("F_square_unweighted") = F_square_wk,
      Named("F_square_total")      = F_square_total,
      Named("H2_bound_wk")         = H2_bound_wk,
      Named("F_prof_naive_wk")     = F_prof_naive_wk,
      Named("F_prof_aug_wk")       = F_prof_aug_wk,
      Named("F_prof_total")        = F_prof_total,
      Named("nll_ind")             = nll_ind,
      Named("kl_prior")            = kl_prior,
      Named("K_mean")              = K_mean,
      Named("K_var")               = K_var,
      Named("F_mean")              = F_mean,
      Named("F_var")               = F_var,
      Named("pred_e1rm")           = pred_e1rm,
      Named("pred_pain_prob")      = pred_pain_prob,
      Named("W_Aax_mean")          = W_Aax_mean,
      Named("W_Aax_var")           = W_Aax_var
  );
}

// Numerical Gradient & Riemannian Fisher Metric Assembler
// [[Rcpp::export]]
List assemble_fisher_and_grad_cpp(
    const arma::vec& theta,
    const arma::vec& prior_mean,
    const arma::vec& prior_sd,
    const arma::vec& dt_days,
    const arma::ivec& week_idx,
    const arma::mat& D_eff,
    const arma::mat& rho_spec,
    const arma::mat& xi_axial,
    const arma::mat& Y_e1rm,
    const arma::imat& Y_obs_mask,
    const arma::mat& R_ready,
    const arma::imat& R_obs_mask,
    const arma::imat& Pain_flag,
    const arma::imat& Omit_flag,
    const arma::vec& K_base,
    double lambda_comm = 1.0,
    int Q = 15) {

  const int m = theta.n_elem;
  const double eps = 1e-4;

  List base_eval = evaluate_epistemic_free_energy_cpp(
      theta, prior_mean, prior_sd, dt_days, week_idx,
      D_eff, rho_spec, xi_axial, Y_e1rm, Y_obs_mask,
      R_ready, R_obs_mask, Pain_flag, Omit_flag, K_base,
      lambda_comm, 0.5, 0.25, Q);
  double f0 = as<double>(base_eval["F_epist"]);

  arma::vec grad(m, arma::fill::zeros);
  arma::vec H_diag(m, arma::fill::zeros);
  arma::mat pred_jac(D_eff.n_rows * 6 + 8, m, arma::fill::zeros);

  const arma::vec sig_Y = {5.5, 3.6, 6.2};
  arma::mat p0_mat = as<arma::mat>(base_eval["pred_pain_prob"]);

  for (int a = 0; a < m; ++a) {
    arma::vec tp = theta, tm = theta;
    tp[a] += eps;
    tm[a] -= eps;
    List ep = evaluate_epistemic_free_energy_cpp(
        tp, prior_mean, prior_sd, dt_days, week_idx,
        D_eff, rho_spec, xi_axial, Y_e1rm, Y_obs_mask,
        R_ready, R_obs_mask, Pain_flag, Omit_flag, K_base,
        lambda_comm, 0.5, 0.25, Q);
    List em = evaluate_epistemic_free_energy_cpp(
        tm, prior_mean, prior_sd, dt_days, week_idx,
        D_eff, rho_spec, xi_axial, Y_e1rm, Y_obs_mask,
        R_ready, R_obs_mask, Pain_flag, Omit_flag, K_base,
        lambda_comm, 0.5, 0.25, Q);

    double fp = as<double>(ep["F_epist"]);
    double fm = as<double>(em["F_epist"]);
    grad[a]   = (fp - fm) / (2.0 * eps);
    H_diag[a] = std::max(0.0, (fp - 2.0 * f0 + fm) / (eps * eps));

    arma::mat yp = as<arma::mat>(ep["pred_e1rm"]);
    arma::mat ym = as<arma::mat>(em["pred_e1rm"]);
    arma::mat pp = as<arma::mat>(ep["pred_pain_prob"]);
    arma::mat pm = as<arma::mat>(em["pred_pain_prob"]);

    int row_cursor = 0;
    for (arma::uword t = 0; t < D_eff.n_rows; ++t) {
      for (int l = 0; l < 3; ++l) {
        pred_jac(row_cursor++, a) = ((yp(t, l) - ym(t, l)) / (2.0 * eps)) / sig_Y[l];
        if (D_eff(t, l) > 0.01 || Omit_flag(t, l) == 1) {
          double p0 = std::clamp(p0_mat(t, l), 1e-4, 1.0 - 1e-4);
          double fisher_bern = 1.0 / std::sqrt(p0 * (1.0 - p0));
          pred_jac(row_cursor++, a) = ((pp(t, l) - pm(t, l)) / (2.0 * eps)) * fisher_bern;
        } else {
          row_cursor++;
        }
      }
    }
    arma::vec sqp = as<arma::vec>(ep["F_square_unweighted"]);
    arma::vec sqm = as<arma::vec>(em["F_square_unweighted"]);
    for (int w = 0; w < 4; ++w) {
      pred_jac(row_cursor++, a) = std::sqrt(std::max(1e-6, lambda_comm)) *
                                  (std::sqrt(std::max(1e-10, sqp[w])) - std::sqrt(std::max(1e-10, sqm[w]))) / (2.0 * eps);
    }
  }

  arma::mat G_fisher = pred_jac.t() * pred_jac;
  for (int a = 0; a < m; ++a) {
    G_fisher(a, a) += 1.0 / (prior_sd[a] * prior_sd[a]);
  }
  G_fisher = 0.5 * (G_fisher + G_fisher.t());

  arma::vec eigval;
  arma::eig_sym(eigval, G_fisher);
  double min_eig = eigval.min();
  double max_eig = eigval.max();
  double cond_num = (min_eig > 1e-12) ? (max_eig / min_eig) : 1e12;

  return List::create(
      Named("F_epist")   = f0,
      Named("grad")      = grad,
      Named("grad_norm") = arma::norm(grad, 2),
      Named("G_fisher")  = G_fisher,
      Named("H_diag")    = H_diag,
      Named("min_eig")   = min_eig,
      Named("max_eig")   = max_eig,
      Named("kappa_G")   = cond_num
  );
}

// Sequential g-Computation Interventional Rollout under do(A_{1:T} = pi)
// [[Rcpp::export]]
List rollout_interventional_policy_cpp(
    const arma::vec& theta,
    const arma::vec& dt_days,
    const arma::mat& D_eff_policy,
    const arma::mat& rho_spec_policy,
    const arma::mat& xi_axial_policy,
    const arma::mat& D_eff_obs,
    const arma::mat& xi_axial_obs,
    const arma::vec& K_base,
    bool adaptive_closed_loop = false,
    double adaptive_fatigue_thresh = 0.95,
    double lambda_pain_penalty = 8.0,
    int n_mc = 2500) {

  const int T = D_eff_policy.n_rows;
  const int L = 3;
  PhysParams p = unpack_theta(theta);

  const double eta_var = 0.30;
  const double proc_sd_K = 1.25;
  const double proc_sd_F = 0.10;
  arma::vec K_detrain = 0.955 * K_base;

  arma::vec terminal_gain_acc(L, arma::fill::zeros);
  arma::vec peaked_gain_acc(L, arma::fill::zeros);
  arma::vec terminal_cap_acc(L, arma::fill::zeros);
  arma::vec terminal_fat_acc(L, arma::fill::zeros);
  arma::vec cum_pain_acc(L, arma::fill::zeros);
  arma::vec cum_omit_acc(L, arma::fill::zeros);
  double kl_trust_acc = 0.0;

  arma::mat mean_K_traj(T + 1, L, arma::fill::zeros);
  arma::mat mean_F_traj(T + 1, L, arma::fill::zeros);
  arma::mat mean_Y_comp_traj(T + 1, L, arma::fill::zeros);

  const double dose_sd = 0.55;
  const double xi_sd   = 0.35;

  for (int mc = 0; mc < n_mc; ++mc) {
    arma::vec K_curr = K_base;
    arma::vec F_curr = {0.45, 0.90, 0.45};
    double noise_mult = (mc == 0) ? 0.0 : 1.0;

    for (int l = 0; l < L; ++l) {
      mean_K_traj(0, l) += K_curr[l] / n_mc;
      mean_F_traj(0, l) += F_curr[l] / n_mc;
      double scale_l = K_base[l] / 200.0;
      mean_Y_comp_traj(0, l) += (K_curr[l] - (p.beta_F * scale_l) * F_curr[l]) / n_mc;
    }

    double path_kl = 0.0;

    for (int t = 0; t < T; ++t) {
      arma::rowvec d_t  = D_eff_policy.row(t);
      arma::rowvec r_t  = rho_spec_policy.row(t);
      arma::rowvec xi_t = xi_axial_policy.row(t);

      if (adaptive_closed_loop) {
        double lum_fatigue = 0.5 * (F_curr[0] + F_curr[2]);
        if (lum_fatigue > adaptive_fatigue_thresh) {
          xi_t[0] = std::min(xi_t[0], 0.38);
          xi_t[2] = std::min(xi_t[2], 0.55);
          xi_t[1] = std::min(xi_t[1], 0.12);
          d_t[0] *= 0.90;
          d_t[2] *= 0.88;
        }
        if (F_curr[1] > adaptive_fatigue_thresh) {
          r_t[1] = std::min(r_t[1], 0.25);
          d_t[1] *= 0.92;
        }
      }

      double step_kl = 0.0;
      for (int l = 0; l < L; ++l) {
        double dd  = (d_t[l] - D_eff_obs(t, l)) / dose_sd;
        double dxi = (xi_t[l] - xi_axial_obs(t, l)) / xi_sd;
        step_kl += 0.5 * (dd * dd + dxi * dxi) / 3.0;
      }
      path_kl += step_kl / T;

      double A_ax_t = xi_t[0] * d_t[0] + xi_t[2] * d_t[2];
      double dt = std::max(0.5, dt_days[t]);
      double rK = std::exp(-dt / p.tau_K);
      double rF = std::exp(-dt / p.tau_F);

      arma::vec K_next(L), F_next(L);
      for (int l = 0; l < L; ++l) {
        bool active_slot = (d_t[l] > 0.01) || (D_eff_obs(t, l) > 0.01);
        if (active_slot) {
          double logit_pain = p.alpha_0 + p.alpha_1 * F_curr[l] + 0.45 * p.alpha_1 * xi_t[l] * d_t[l];
          double prob_pain  = logistic_sigmoid(logit_pain);
          double logit_omit = (p.alpha_0 - 1.35) + p.alpha_1 * F_curr[l];
          double prob_omit  = logistic_sigmoid(logit_omit);

          cum_pain_acc[l] += prob_pain / n_mc;
          cum_omit_acc[l] += prob_omit / n_mc;
        }

        double gK = (l == 1) ? p.g_K_bench : p.g_K_lower;
        double eff_stim = d_t[l] * (1.0 + eta_var * (1.0 - r_t[l]));
        double mu_K = K_detrain[l] + rK * (K_curr[l] - K_detrain[l]) + gK * std::log1p(eff_stim);

        double axial_ov = 0.0;
        if (l == 0 || l == 2) {
          double shared_F = 0.5 * (F_curr[0] + F_curr[2]);
          axial_ov = p.c_ax * (A_ax_t * A_ax_t) + p.c_int * shared_F * A_ax_t;
        } else {
          axial_ov = 0.60 * p.c_int * xi_t[1] * F_curr[2];
        }
        double mu_F = smooth_pos(rF * F_curr[l] + p.g_F * d_t[l] + axial_ov, 12.0) + 0.03;

        K_next[l] = mu_K + noise_mult * proc_sd_K * std::sqrt(dt) * R::rnorm(0.0, 1.0);
        F_next[l] = smooth_pos(mu_F + noise_mult * proc_sd_F * std::sqrt(dt) * R::rnorm(0.0, 1.0), 14.0);

        mean_K_traj(t + 1, l) += K_next[l] / n_mc;
        mean_F_traj(t + 1, l) += F_next[l] / n_mc;
        double scale_l = K_base[l] / 200.0;
        mean_Y_comp_traj(t + 1, l) += (K_next[l] - (p.beta_F * scale_l) * F_next[l]) / n_mc;
      }
      K_curr = K_next;
      F_curr = F_next;
    }

    kl_trust_acc += path_kl / n_mc;
    double rK_tap = std::exp(-7.0 / p.tau_K);
    double rF_tap = std::exp(-7.0 / p.tau_F);
    for (int l = 0; l < L; ++l) {
      double scale_l = K_base[l] / 200.0;
      double f_init = (l == 1) ? 0.90 : 0.45;
      double y_init = K_base[l] - (p.beta_F * scale_l) * f_init;
      double y_term = K_curr[l] - (p.beta_F * scale_l) * F_curr[l];

      // Standardized 7-day post-block competition taper (identical passive recovery for all policies)
      double k_peak = K_detrain[l] + rK_tap * (K_curr[l] - K_detrain[l]);
      double f_peak = rF_tap * F_curr[l];
      double k_init_peak = K_detrain[l] + rK_tap * (K_base[l] - K_detrain[l]);
      double f_init_peak = rF_tap * f_init;
      double y_peak_gain = (k_peak - (p.beta_F * scale_l) * f_peak) -
                           (k_init_peak - (p.beta_F * scale_l) * f_init_peak);

      terminal_gain_acc[l] += (y_term - y_init) / n_mc;
      peaked_gain_acc[l]   += y_peak_gain / n_mc;
      terminal_cap_acc[l]  += (K_curr[l] - K_base[l]) / n_mc;
      terminal_fat_acc[l]  += F_curr[l] / n_mc;
    }
  }

  double total_e1rm_gain   = arma::sum(terminal_gain_acc);
  double total_peaked_gain = arma::sum(peaked_gain_acc);
  double total_exp_pain    = arma::sum(cum_pain_acc);
  double total_exp_omit    = arma::sum(cum_omit_acc);
  // Risk-adjusted utility evaluates standardized post-taper competition total gain minus pain & omission hazard
  double utility_J = total_peaked_gain - lambda_pain_penalty * (total_exp_pain + 2.0 * total_exp_omit);

  return List::create(
      Named("expected_comp_e1rm_gain_kg")   = terminal_gain_acc,
      Named("expected_peaked_e1rm_gain_kg") = peaked_gain_acc,
      Named("expected_capacity_gain_kg")    = terminal_cap_acc,
      Named("terminal_fatigue")             = terminal_fat_acc,
      Named("expected_pain_events")         = cum_pain_acc,
      Named("expected_omission_events")     = cum_omit_acc,
      Named("total_e1rm_gain_kg")           = total_e1rm_gain,
      Named("total_peaked_e1rm_gain_kg")    = total_peaked_gain,
      Named("total_pain_events")            = total_exp_pain,
      Named("total_omission_events")        = total_exp_omit,
      Named("risk_adjusted_utility_J")      = utility_J,
      Named("mean_kl_divergence")           = kl_trust_acc,
      Named("mean_K_traj")                  = mean_K_traj,
      Named("mean_F_traj")                  = mean_F_traj,
      Named("mean_Y_comp_traj")             = mean_Y_comp_traj
  );
}


// ============================================================================
// Phase 4: Receding-Horizon Weekly Plan Inference & Pre-Week Bayes Assimilation
// ============================================================================

// 2D Gauss-Hermite Bayesian update of pre-week belief b_{w,0}(K, F) given pre-week readiness & pain cues
// [[Rcpp::export]]
List assimilate_pre_week_readiness_cpp(
    const arma::vec& K_prior_mean,
    const arma::vec& K_prior_var,
    const arma::vec& F_prior_mean,
    const arma::vec& F_prior_var,
    const arma::vec& R_pre,
    const arma::ivec& R_obs_mask,
    const arma::ivec& Pain_pre,
    const arma::vec& theta,
    int Q = 21) {

  const int L = 3;
  PhysParams p = unpack_theta(theta);
  const double sig_R = 1.40;

  arma::vec gh_z, gh_w;
  standard_normal_gh_rule(Q, gh_z, gh_w);

  arma::vec K_post_mean(L), K_post_var(L), F_post_mean(L), F_post_var(L);

  for (int l = 0; l < L; ++l) {
    double mK = K_prior_mean[l];
    double sK = std::sqrt(std::max(K_prior_var[l], 1e-4));
    double mF = F_prior_mean[l];
    double sF = std::sqrt(std::max(F_prior_var[l], 0.32));

    int Q2 = Q * Q;
    arma::vec log_post(Q2), grid_K(Q2), grid_F(Q2);
    int idx = 0;
    for (int i = 0; i < Q; ++i) {
      double k_val = mK + sK * gh_z[i];
      for (int j = 0; j < Q; ++j) {
        double f_val = smooth_pos(mF + sF * gh_z[j], 12.0);
        double lw = std::log(gh_w[i] * gh_w[j] + 1e-30);
        double ll = 0.0;

        if (R_obs_mask[l] == 1 && std::isfinite(R_pre[l])) {
          double mu_r = 6.3 - 0.90 * f_val;
          ll += gaussian_logpdf(R_pre[l], mu_r, sig_R);
        }

        double logit_pre_pain = (p.alpha_0 - 0.35) + p.alpha_1 * f_val;
        double pp = 1e-6 + (1.0 - 2e-6) * logistic_sigmoid(logit_pre_pain);
        if (Pain_pre[l] == 1) {
          ll += std::log(pp);
        } else if (R_obs_mask[l] == 1) {
          ll += std::log(1.0 - pp);
        }

        grid_K[idx] = k_val;
        grid_F[idx] = f_val;
        log_post[idx] = lw + ll;
        ++idx;
      }
    }

    double log_Z = log_sum_exp(log_post);
    arma::vec w_post = arma::exp(log_post - log_Z);
    double pmK = arma::dot(w_post, grid_K);
    double pmF = arma::dot(w_post, grid_F);
    K_post_mean[l] = pmK;
    F_post_mean[l] = pmF;
    K_post_var[l]  = std::max(1e-3, arma::dot(w_post, arma::square(grid_K - pmK)));
    F_post_var[l]  = std::max(1e-3, arma::dot(w_post, arma::square(grid_F - pmF)));
  }

  return List::create(
      Named("K_post_mean") = K_post_mean,
      Named("K_post_var")  = K_post_var,
      Named("F_post_mean") = F_post_mean,
      Named("F_post_var")  = F_post_var
  );
}

namespace {

// Unpack 18D control vector u_vec into 5x3 microcycle matrices (D_wk, rho_wk, xi_wk)
// 9 Active Slots:
// 0:(Mon,SQ), 1:(Mon,BP), 2:(Tue,BP), 3:(Tue,DL), 4:(Wed,DL),
// 5:(Wed,SQ), 6:(Thu,BP), 7:(Fri,DL), 8:(Fri,SQ)
void unpack_weekly_control(
    const arma::vec& u_vec,
    arma::mat& D_wk,
    arma::mat& rho_wk,
    arma::mat& xi_wk) {
  D_wk.zeros(5, 3);
  rho_wk.zeros(5, 3);
  xi_wk.zeros(5, 3);

  const int day_map[9] = {0, 0, 1, 1, 2, 2, 3, 4, 4};
  const int lay_map[9] = {0, 1, 1, 2, 2, 0, 1, 2, 0};

  for (int s = 0; s < 9; ++s) {
    int d = day_map[s];
    int l = lay_map[s];
    D_wk(d, l)  = std::max(0.0, u_vec[s]);
    xi_wk(d, l) = std::clamp(u_vec[9 + s], 0.0, 1.0);
  }
  // Smooth specificity share on primary competition slots (Mon SQ, Mon BP, Fri DL)
  rho_wk(0, 0) = logistic_sigmoid(10.0 * (xi_wk(0, 0) - 0.50));
  rho_wk(0, 1) = logistic_sigmoid(14.0 * (xi_wk(0, 1) - 0.14));
  rho_wk(4, 2) = logistic_sigmoid(10.0 * (xi_wk(4, 2) - 0.65));
}

// Exact orthogonal projection in whitened coordinates z = (u - u_hab)/u_sd onto Box [z_low, z_high] intersect Ball(0, R)
arma::vec project_whitened_feasible(
    const arma::vec& z_cand,
    const arma::vec& z_low,
    const arma::vec& z_high,
    double R_ball) {
  const int p = z_cand.n_elem;
  arma::vec y0(p);
  for (int j = 0; j < p; ++j) {
    y0[j] = std::clamp(z_cand[j], z_low[j], z_high[j]);
  }
  double R2 = R_ball * R_ball;
  if (arma::dot(y0, y0) <= R2) {
    return y0;
  }
  double lo = 0.0;
  double hi = std::max(10.0, arma::norm(z_cand, 2) / std::max(R_ball, 1e-6) + 10.0);
  arma::vec y(p);
  for (int it = 0; it < 45; ++it) {
    double mid = 0.5 * (lo + hi);
    double inv = 1.0 / (1.0 + mid);
    for (int j = 0; j < p; ++j) {
      y[j] = std::clamp(z_cand[j] * inv, z_low[j], z_high[j]);
    }
    if (arma::dot(y, y) > R2) {
      lo = mid;
    } else {
      hi = mid;
    }
  }
  double inv = 1.0 / (1.0 + hi);
  for (int j = 0; j < p; ++j) {
    y[j] = std::clamp(z_cand[j] * inv, z_low[j], z_high[j]);
  }
  return y;
}

arma::vec project_control_feasible(
    const arma::vec& u_cand,
    const arma::vec& u_hab_mean,
    const arma::vec& u_hab_sd,
    const arma::vec& u_low,
    const arma::vec& u_high,
    double delta_trust) {
  const int p = u_cand.n_elem;
  arma::vec z_cand = (u_cand - u_hab_mean) / u_hab_sd;
  arma::vec z_low  = (u_low  - u_hab_mean) / u_hab_sd;
  arma::vec z_high = (u_high - u_hab_mean) / u_hab_sd;
  for (int j = 0; j < p; ++j) {
    z_low[j]  = std::min(0.0, z_low[j]);
    z_high[j] = std::max(0.0, z_high[j]);
  }
  double R_ball = std::sqrt(2.0 * static_cast<double>(p) * delta_trust);
  arma::vec z_proj = project_whitened_feasible(z_cand, z_low, z_high, R_ball);
  return u_hab_mean + z_proj % u_hab_sd;
}

} // namespace

// Evaluate H-week Receding-Horizon Expected Causal Free Energy G_H(u_w | b_{w,0}^+)
// [[Rcpp::export]]
List evaluate_weekly_plan_efe_cpp(
    const arma::vec& u_vec,
    const arma::vec& b0_K_mean,
    const arma::vec& b0_F_mean,
    const arma::vec& u_hab_mean,
    const arma::vec& u_hab_sd,
    const arma::vec& theta,
    const arma::vec& K_base,
    int H_weeks = 3,
    bool use_post_horizon_taper = true,
    double lambda_pain = 5.5,
    double tau_kl = 2.5) {

  const int L = 3;
  PhysParams p = unpack_theta(theta);
  arma::vec K_detrain = 0.955 * K_base;
  const double dt_week[5] = {1.0, 1.0, 1.0, 1.0, 3.0};

  arma::mat D_w0, rho_w0, xi_w0;
  unpack_weekly_control(u_vec, D_w0, rho_w0, xi_w0);

  arma::mat D_hab, rho_hab, xi_hab;
  unpack_weekly_control(u_hab_mean, D_hab, rho_hab, xi_hab);

  arma::vec K_curr = b0_K_mean;
  arma::vec F_curr = b0_F_mean;

  arma::mat week1_K_day(6, L, arma::fill::zeros);
  arma::mat week1_F_day(6, L, arma::fill::zeros);
  arma::mat week1_Y_avail_day(5, L, arma::fill::zeros);
  arma::mat week1_pain_prob_day(5, L, arma::fill::zeros);
  week1_K_day.row(0) = K_curr.t();
  week1_F_day.row(0) = F_curr.t();

  double total_pain_hazard = 0.0;
  double total_omit_hazard = 0.0;
  double week1_pain_hazard = 0.0;
  double week1_omit_hazard = 0.0;
  double week1_axial_quad_index = 0.0;

  for (int h = 0; h < H_weeks; ++h) {
    arma::mat D_h   = (h == 0) ? D_w0   : D_hab;
    arma::mat rho_h = (h == 0) ? rho_w0 : rho_hab;
    arma::mat xi_h  = (h == 0) ? xi_w0  : xi_hab;

    for (int d = 0; d < 5; ++d) {
      arma::rowvec d_t  = D_h.row(d);
      arma::rowvec r_t  = rho_h.row(d);
      arma::rowvec xi_t = xi_h.row(d);

      // Continuation weeks (h >= 1) use smooth C^infinity readiness moderation (preserving exact differentiability)
      if (h >= 1) {
        double lum_f = 0.5 * (F_curr[0] + F_curr[2]);
        double gate_lum = logistic_sigmoid(6.0 * (lum_f - 0.95));
        xi_t[0] *= (1.0 - 0.45 * gate_lum);
        xi_t[2] *= (1.0 - 0.35 * gate_lum);
        d_t[0]  *= (1.0 - 0.14 * gate_lum);
        d_t[2]  *= (1.0 - 0.15 * gate_lum);

        double gate_bp = logistic_sigmoid(6.0 * (F_curr[1] - 0.95));
        r_t[1] *= (1.0 - 0.65 * gate_bp);
        d_t[1] *= (1.0 - 0.12 * gate_bp);
      }

      double A_ax_d = xi_t[0] * d_t[0] + xi_t[2] * d_t[2];
      if (h == 0) {
        week1_axial_quad_index += A_ax_d * A_ax_d;
      }

      double dt = dt_week[d];
      double rK = std::exp(-dt / p.tau_K);
      double rF = std::exp(-dt / p.tau_F);

      arma::vec K_next(L), F_next(L);
      for (int l = 0; l < L; ++l) {
        double scale_l = K_base[l] / 200.0;
        if (h == 0) {
          week1_Y_avail_day(d, l) = K_curr[l] - (p.beta_F * scale_l) * F_curr[l];
        }
        bool active_slot = (d_t[l] > 0.01) || (D_hab(d, l) > 0.01);
        if (active_slot) {
          double logit_pain = p.alpha_0 + p.alpha_1 * F_curr[l] + 0.45 * p.alpha_1 * xi_t[l] * d_t[l];
          double pp = logistic_sigmoid(logit_pain);
          double logit_omit = (p.alpha_0 - 1.35) + p.alpha_1 * F_curr[l];
          double po = logistic_sigmoid(logit_omit);

          total_pain_hazard += pp;
          total_omit_hazard += po;
          if (h == 0) {
            week1_pain_hazard += pp;
            week1_omit_hazard += po;
            week1_pain_prob_day(d, l) = pp;
          }
        }

        double gK = (l == 1) ? p.g_K_bench : p.g_K_lower;
        // SAID Specificity Synergy: competition exposure + variation complementarity maximizes transfer to comp 1RM
        double spec_mult = 1.0 + 0.22 * r_t[l] + 0.18 * r_t[l] * (1.0 - r_t[l]);
        double eff_stim = d_t[l] * spec_mult;
        K_next[l] = K_detrain[l] + rK * (K_curr[l] - K_detrain[l]) + gK * std::log1p(eff_stim);

        double axial_ov = 0.0;
        if (l == 0 || l == 2) {
          double shared_F = 0.5 * (F_curr[0] + F_curr[2]);
          axial_ov = p.c_ax * (A_ax_d * A_ax_d) + p.c_int * shared_F * A_ax_d;
        } else {
          axial_ov = 0.60 * p.c_int * xi_t[1] * F_curr[2];
        }
        F_next[l] = smooth_pos(rF * F_curr[l] + p.g_F * d_t[l] + axial_ov, 12.0) + 0.03;
      }
      K_curr = K_next;
      F_curr = F_next;
      if (h == 0) {
        week1_K_day.row(d + 1) = K_curr.t();
        week1_F_day.row(d + 1) = F_curr.t();
      }
    }
  }

  arma::vec horizon_gain(L), week1_cap_gain(L);
  double rK_tap = use_post_horizon_taper ? std::exp(-7.0 / p.tau_K) : 1.0;
  double rF_tap = use_post_horizon_taper ? std::exp(-7.0 / p.tau_F) : 1.0;

  for (int l = 0; l < L; ++l) {
    double scale_l = K_base[l] / 200.0;
    double k_end = K_detrain[l] + rK_tap * (K_curr[l] - K_detrain[l]);
    double f_end = rF_tap * F_curr[l];
    double k_ini = K_detrain[l] + rK_tap * (b0_K_mean[l] - K_detrain[l]);
    double f_ini = rF_tap * b0_F_mean[l];

    horizon_gain[l] = (k_end - (p.beta_F * scale_l) * f_end) -
                      (k_ini - (p.beta_F * scale_l) * f_ini);
    week1_cap_gain[l] = week1_K_day(5, l) - b0_K_mean[l];
  }

  arma::vec z_kl = (u_vec - u_hab_mean) / u_hab_sd;
  double kl_div = 0.5 * arma::dot(z_kl, z_kl) / static_cast<double>(u_vec.n_elem);

  double total_horizon_gain = arma::sum(horizon_gain);
  double athletic_utility   = total_horizon_gain - lambda_pain * (total_pain_hazard + 2.0 * total_omit_hazard);
  double expected_free_energy = -athletic_utility + tau_kl * kl_div;

  return List::create(
      Named("expected_free_energy_G") = expected_free_energy,
      Named("athletic_utility_J")     = athletic_utility,
      Named("horizon_gain_per_lift")  = horizon_gain,
      Named("total_horizon_gain_kg")  = total_horizon_gain,
      Named("week1_capacity_gain_kg") = week1_cap_gain,
      Named("week1_end_K")            = arma::vec(week1_K_day.row(5).t()),
      Named("week1_end_F")            = arma::vec(week1_F_day.row(5).t()),
      Named("week1_Y_avail_day")      = week1_Y_avail_day,
      Named("week1_pain_prob_day")    = week1_pain_prob_day,
      Named("week1_pain_hazard")      = week1_pain_hazard,
      Named("week1_omit_hazard")      = week1_omit_hazard,
      Named("week1_axial_quad_index") = week1_axial_quad_index,
      Named("kl_divergence_nats")     = kl_div,
      Named("D_w0")                   = D_w0,
      Named("rho_w0")                 = rho_w0,
      Named("xi_w0")                  = xi_w0
  );
}

// CEM Trust-Region Warm-Start + Projected Riemannian Natural Policy Gradient Solver
// [[Rcpp::export]]
List optimize_weekly_plan_mpc_cpp(
    const arma::vec& b0_K_mean,
    const arma::vec& b0_F_mean,
    const arma::vec& u_hab_mean,
    const arma::vec& u_hab_sd,
    const arma::vec& u_low,
    const arma::vec& u_high,
    const arma::vec& theta,
    const arma::vec& K_base,
    int H_weeks = 3,
    bool use_post_horizon_taper = true,
    double delta_trust = 0.50,
    double lambda_pain = 5.5,
    double tau_kl = 2.5,
    int cem_samples = 300,
    int cem_iters = 3,
    int ng_iters = 55) {

  const int p = u_hab_mean.n_elem;
  arma::vec cem_mu = project_control_feasible(u_hab_mean, u_hab_mean, u_hab_sd, u_low, u_high, delta_trust);
  arma::vec cem_sd = 0.65 * u_hab_sd;

  double best_G = 1e30;
  arma::vec best_u = cem_mu;

  // Phase 1: Cross-Entropy Method (CEM) global search inside positivity trust region
  int n_elite = std::max(10, cem_samples / 10);
  for (int ci = 0; ci < cem_iters; ++ci) {
    arma::mat cand_mat(p, cem_samples);
    arma::vec cand_G(cem_samples);

    for (int s = 0; s < cem_samples; ++s) {
      arma::vec raw_u(p);
      if (s == 0) {
        raw_u = cem_mu;
      } else {
        for (int j = 0; j < p; ++j) {
          raw_u[j] = cem_mu[j] + cem_sd[j] * R::rnorm(0.0, 1.0);
        }
      }
      arma::vec feas_u = project_control_feasible(raw_u, u_hab_mean, u_hab_sd, u_low, u_high, delta_trust);
      List ev = evaluate_weekly_plan_efe_cpp(
          feas_u, b0_K_mean, b0_F_mean, u_hab_mean, u_hab_sd,
          theta, K_base, H_weeks, use_post_horizon_taper, lambda_pain, tau_kl);
      double g_val = as<double>(ev["expected_free_energy_G"]);
      cand_mat.col(s) = feas_u;
      cand_G[s] = g_val;
      if (g_val < best_G) {
        best_G = g_val;
        best_u = feas_u;
      }
    }

    arma::uvec ord = arma::sort_index(cand_G, "ascend");
    arma::vec new_mu(p, arma::fill::zeros);
    for (int e = 0; e < n_elite; ++e) {
      new_mu += cand_mat.col(ord[e]) / static_cast<double>(n_elite);
    }
    arma::vec new_sd(p, arma::fill::zeros);
    for (int e = 0; e < n_elite; ++e) {
      arma::vec diff = cand_mat.col(ord[e]) - new_mu;
      new_sd += (diff % diff) / static_cast<double>(n_elite);
    }
    cem_mu = project_control_feasible(new_mu, u_hab_mean, u_hab_sd, u_low, u_high, delta_trust);
    cem_sd = arma::sqrt(new_sd + 1e-4);
  }

  // Phase 2: Projected Riemannian Natural Policy Gradient + Whitened Projected Gradient Polish
  arma::vec u_curr = best_u;
  arma::vec z_low  = arma::min(arma::zeros<arma::vec>(p), (u_low  - u_hab_mean) / u_hab_sd);
  arma::vec z_high = arma::max(arma::zeros<arma::vec>(p), (u_high - u_hab_mean) / u_hab_sd);
  double R_ball = std::sqrt(2.0 * static_cast<double>(p) * delta_trust);

  const double eps = 1e-4;
  double lm_damp = 0.05;
  arma::mat G_U(p, p, arma::fill::eye);
  arma::vec grad_curr(p, arma::fill::zeros);
  double kkt_proj_norm = 0.0;

  for (int it = 0; it < ng_iters + 60; ++it) {
    List ev0 = evaluate_weekly_plan_efe_cpp(
        u_curr, b0_K_mean, b0_F_mean, u_hab_mean, u_hab_sd,
        theta, K_base, H_weeks, use_post_horizon_taper, lambda_pain, tau_kl);
    double g0 = as<double>(ev0["expected_free_energy_G"]);

    arma::mat traj_jac(8, p, arma::fill::zeros);
    arma::vec h_diag(p, arma::fill::zeros);

    for (int j = 0; j < p; ++j) {
      arma::vec up = u_curr, um = u_curr;
      up[j] += eps;
      um[j] -= eps;
      List evp = evaluate_weekly_plan_efe_cpp(
          up, b0_K_mean, b0_F_mean, u_hab_mean, u_hab_sd,
          theta, K_base, H_weeks, use_post_horizon_taper, lambda_pain, tau_kl);
      List evm = evaluate_weekly_plan_efe_cpp(
          um, b0_K_mean, b0_F_mean, u_hab_mean, u_hab_sd,
          theta, K_base, H_weeks, use_post_horizon_taper, lambda_pain, tau_kl);

      double gp = as<double>(evp["expected_free_energy_G"]);
      double gm = as<double>(evm["expected_free_energy_G"]);
      grad_curr[j] = (gp - gm) / (2.0 * eps);
      h_diag[j]    = std::max(0.0, (gp - 2.0 * g0 + gm) / (eps * eps));

      arma::vec hgp = as<arma::vec>(evp["horizon_gain_per_lift"]);
      arma::vec hgm = as<arma::vec>(evm["horizon_gain_per_lift"]);
      arma::vec fp  = as<arma::vec>(evp["week1_end_F"]);
      arma::vec fm  = as<arma::vec>(evm["week1_end_F"]);
      for (int l = 0; l < 3; ++l) {
        traj_jac(l, j)     = ((hgp[l] - hgm[l]) / (2.0 * eps)) / 4.0;
        traj_jac(3 + l, j) = ((fp[l] - fm[l]) / (2.0 * eps)) / 0.20;
      }
      traj_jac(6, j) = (as<double>(evp["week1_pain_hazard"]) - as<double>(evm["week1_pain_hazard"])) / (2.0 * eps);
      traj_jac(7, j) = (as<double>(evp["week1_omit_hazard"]) - as<double>(evm["week1_omit_hazard"])) / (2.0 * eps);
    }

    G_U = traj_jac.t() * traj_jac;
    for (int j = 0; j < p; ++j) {
      G_U(j, j) += (tau_kl / static_cast<double>(p)) / (u_hab_sd[j] * u_hab_sd[j]);
    }
    G_U = 0.5 * (G_U + G_U.t());

    arma::vec z_curr = (u_curr - u_hab_mean) / u_hab_sd;
    arma::vec grad_z = grad_curr % u_hab_sd;
    const double alpha_kkt = 0.05;
    arma::vec z_kkt = project_whitened_feasible(z_curr - alpha_kkt * grad_z, z_low, z_high, R_ball);
    kkt_proj_norm = arma::norm(z_kkt - z_curr, 2) / alpha_kkt;
    if (kkt_proj_norm < 1e-5) break;

    bool accepted = false;
    // Try Riemannian Natural Gradient step during first ng_iters iterations when interior, then exact whitened projected gradient polish
    if (it < ng_iters) {
      arma::mat G_reg = G_U;
      for (int j = 0; j < p; ++j) {
        G_reg(j, j) += 0.5 * h_diag[j] + lm_damp;
      }
      arma::vec step_u = arma::solve(G_reg, grad_curr);
      double lr = 1.0;
      for (int bt = 0; bt < 10; ++bt) {
        arma::vec u_cand = project_control_feasible(u_curr - lr * step_u,
                                                    u_hab_mean, u_hab_sd, u_low, u_high, delta_trust);
        List ev_c = evaluate_weekly_plan_efe_cpp(
            u_cand, b0_K_mean, b0_F_mean, u_hab_mean, u_hab_sd,
            theta, K_base, H_weeks, use_post_horizon_taper, lambda_pain, tau_kl);
        if (as<double>(ev_c["expected_free_energy_G"]) < g0 - 1e-8) {
          u_curr = u_cand;
          lm_damp = std::max(1e-4, lm_damp * 0.85);
          accepted = true;
          break;
        }
        lr *= 0.5;
      }
    }

    if (!accepted) {
      // Exact whitened Barzilai-Borwein / Armijo projected gradient step on Box intersect Ball
      double pg_lr = 0.5 / std::max(1.0, arma::norm(grad_z, 2));
      for (int bt = 0; bt < 18; ++bt) {
        arma::vec z_cand = project_whitened_feasible(z_curr - pg_lr * grad_z, z_low, z_high, R_ball);
        arma::vec u_cand = u_hab_mean + z_cand % u_hab_sd;
        List ev_c = evaluate_weekly_plan_efe_cpp(
            u_cand, b0_K_mean, b0_F_mean, u_hab_mean, u_hab_sd,
            theta, K_base, H_weeks, use_post_horizon_taper, lambda_pain, tau_kl);
        double gc = as<double>(ev_c["expected_free_energy_G"]);
        if (gc < g0 - 1e-4 * arma::dot(grad_z, z_curr - z_cand)) {
          u_curr = u_cand;
          accepted = true;
          break;
        }
        pg_lr *= 0.5;
      }
      if (!accepted) break;
    }
  }

  arma::vec eigval;
  arma::eig_sym(eigval, G_U);
  double min_eig = eigval.min();
  double max_eig = eigval.max();
  double kappa_U = (min_eig > 1e-12) ? (max_eig / min_eig) : 1e12;

  List final_ev = evaluate_weekly_plan_efe_cpp(
      u_curr, b0_K_mean, b0_F_mean, u_hab_mean, u_hab_sd,
      theta, K_base, H_weeks, use_post_horizon_taper, lambda_pain, tau_kl);

  arma::vec z_curr = (u_curr - u_hab_mean) / u_hab_sd;
  arma::vec grad_z = grad_curr % u_hab_sd;
  const double alpha_kkt = 0.05;
  arma::vec z_kkt = project_whitened_feasible(z_curr - alpha_kkt * grad_z, z_low, z_high, R_ball);
  kkt_proj_norm = arma::norm(z_kkt - z_curr, 2) / alpha_kkt;

  return List::create(
      Named("u_opt")              = u_curr,
      Named("eval")               = final_ev,
      Named("grad_raw_norm")      = arma::norm(grad_curr, 2),
      Named("kkt_projected_norm") = kkt_proj_norm,
      Named("G_U_min_eig")        = min_eig,
      Named("G_U_max_eig")        = max_eig,
      Named("G_U_kappa")          = kappa_U
  );
}


// ============================================================================
// Phase 5: Scale-Invariant General RPE Policy & Volatility Benchmark Engine
// ============================================================================

// Paired Common-Random-Numbers Monte Carlo Benchmark comparing:
//   mode 0: Fixed_KG_OpenLoop (pre-computed fixed barbell kg loads from deterministic forecast)
//   mode 1: Static_RPE_PctBackoff (scale-free target RPE + %-backoff with human RPE gauging error sigma_rpe)
//   mode 2: Autoregulated_General_RPE (scale-free RPE + Green/Amber/Red readiness caps & Tier-3 axial swaps)
// [[Rcpp::export]]
List benchmark_rpe_vs_fixed_kg_cpp(
    const arma::vec& slot_reps,       // 9 active slots: representative reps per set
    const arma::vec& slot_target_rpe, // 9 active slots: optimal base target RPE
    const arma::vec& slot_base_dose,  // 9 active slots: base dimensionless dose at target RPE
    const arma::vec& slot_base_xi,    // 9 active slots: base axial-shear coefficient
    const arma::vec& theta,
    const arma::vec& K_base_ref,      // Reference 1.0x baseline capacity (236, 169, 312)
    double scale_kappa = 1.0,         // Athlete strength scale multiplier (e.g. 0.6, 1.0, 1.4)
    double sigma_day = 0.05,          // Daily biological readiness volatility (fraction of 1RM)
    double sigma_rpe_noise = 0.35,    // Human RPE gauging SD (RPE units)
    int n_weeks = 5,
    double lambda_pain_penalty = 5.5,
    int n_mc = 3000) {

  const int L = 3;
  PhysParams p_ref = unpack_theta(theta);

  // Homologous strength scaling across athlete sizes kappa > 0
  arma::vec K_base = scale_kappa * K_base_ref;
  arma::vec K_detrain = 0.955 * K_base;
  double gK_low = scale_kappa * p_ref.g_K_lower;
  double gK_bp  = scale_kappa * p_ref.g_K_bench;
  double proc_sd_K = scale_kappa * 1.25;
  const double proc_sd_F = 0.10;
  const double dt_week[5] = {1.0, 1.0, 1.0, 1.0, 3.0};

  const int day_map[9] = {0, 0, 1, 1, 2, 2, 3, 4, 4};
  const int lay_map[9] = {0, 1, 1, 2, 2, 0, 1, 2, 0};

  // Pre-compute deterministic forecast available 1RM trajectory Y_plan(w, d, l) for Fixed-KG plan
  arma::cube W_fixed_plan(n_weeks, 5, 3, arma::fill::zeros);
  arma::cube base_D_grid(5, 3, 1, arma::fill::zeros);
  arma::cube base_xi_grid(5, 3, 1, arma::fill::zeros);
  arma::mat slot_idx_mat(5, 3);
  slot_idx_mat.fill(-1);

  for (int s = 0; s < 9; ++s) {
    int d = day_map[s];
    int l = lay_map[s];
    slot_idx_mat(d, l) = s;
    base_D_grid(d, l, 0)  = slot_base_dose[s];
    base_xi_grid(d, l, 0) = slot_base_xi[s];
  }

  {
    arma::vec K_det = K_base;
    arma::vec F_det = {0.42, 0.34, 0.32};
    for (int w = 0; w < n_weeks; ++w) {
      for (int d = 0; d < 5; ++d) {
        double A_ax_d = base_xi_grid(d, 0, 0) * base_D_grid(d, 0, 0) +
                        base_xi_grid(d, 2, 0) * base_D_grid(d, 2, 0);
        double dt = dt_week[d];
        double rK = std::exp(-dt / p_ref.tau_K);
        double rF = std::exp(-dt / p_ref.tau_F);

        arma::vec K_nxt(L), F_nxt(L);
        for (int l = 0; l < L; ++l) {
          double scale_l = K_base[l] / 200.0;
          double y_avail = K_det[l] - (p_ref.beta_F * scale_l) * F_det[l];
          int s = static_cast<int>(slot_idx_mat(d, l));
          if (s >= 0) {
            double iota_base = 30.0 / (40.0 + slot_reps[s] - slot_target_rpe[s]);
            W_fixed_plan(w, d, l) = iota_base * y_avail;
          }
          double d_val = base_D_grid(d, l, 0);
          double xi_val = base_xi_grid(d, l, 0);
          double r_spec = (d == 0 && l == 0) ? logistic_sigmoid(10.0 * (xi_val - 0.50)) :
                          (d == 0 && l == 1) ? logistic_sigmoid(14.0 * (xi_val - 0.14)) :
                          (d == 4 && l == 2) ? logistic_sigmoid(10.0 * (xi_val - 0.65)) : 0.0;
          double gK = (l == 1) ? gK_bp : gK_low;
          double spec_mult = 1.0 + 0.22 * r_spec + 0.18 * r_spec * (1.0 - r_spec);
          K_nxt[l] = K_detrain[l] + rK * (K_det[l] - K_detrain[l]) + gK * std::log1p(d_val * spec_mult);

          double ax_ov = (l == 0 || l == 2)
                             ? (p_ref.c_ax * A_ax_d * A_ax_d + p_ref.c_int * 0.5 * (F_det[0] + F_det[2]) * A_ax_d)
                             : (0.60 * p_ref.c_int * xi_val * F_det[2]);
          F_nxt[l] = smooth_pos(rF * F_det[l] + p_ref.g_F * d_val + ax_ov, 12.0) + 0.03;
        }
        K_det = K_nxt;
        F_det = F_nxt;
      }
    }
  }

  arma::vec pct_gain_modes(3, arma::fill::zeros);
  arma::vec kg_gain_modes(3, arma::fill::zeros);
  arma::vec pain_modes(3, arma::fill::zeros);
  arma::vec omit_modes(3, arma::fill::zeros);
  arma::vec grind_sets_modes(3, arma::fill::zeros);
  arma::vec utility_pct_modes(3, arma::fill::zeros);

  double total_base_1rm = arma::sum(K_base);
  double rK_tap = std::exp(-7.0 / p_ref.tau_K);
  double rF_tap = std::exp(-7.0 / p_ref.tau_F);

  for (int mc = 0; mc < n_mc; ++mc) {
    // Generate common random numbers across all 3 modes for variance-reduced paired comparison
    arma::cube zeta_day(n_weeks, 5, L);
    arma::cube eta_rpe(n_weeks, 5, L);
    arma::cube z_proc_K(n_weeks, 5, L);
    arma::cube z_proc_F(n_weeks, 5, L);

    double noise_on = (sigma_day < 1e-9 && sigma_rpe_noise < 1e-9) ? 0.0 : 1.0;
    for (int w = 0; w < n_weeks; ++w) {
      for (int d = 0; d < 5; ++d) {
        for (int l = 0; l < L; ++l) {
          zeta_day(w, d, l) = sigma_day * R::rnorm(0.0, 1.0);
          eta_rpe(w, d, l)  = sigma_rpe_noise * R::rnorm(0.0, 1.0);
          z_proc_K(w, d, l) = noise_on * R::rnorm(0.0, 1.0);
          z_proc_F(w, d, l) = noise_on * R::rnorm(0.0, 1.0);
        }
      }
    }

    for (int mode = 0; mode < 3; ++mode) {
      arma::vec K_curr = K_base;
      arma::vec F_curr = {0.42, 0.34, 0.32};
      double path_pain = 0.0;
      double path_omit = 0.0;
      double path_grinds = 0.0;

      for (int w = 0; w < n_weeks; ++w) {
        for (int d = 0; d < 5; ++d) {
          arma::vec d_realized(L, arma::fill::zeros);
          arma::vec d_mech_fatigue(L, arma::fill::zeros);
          arma::vec xi_realized(L, arma::fill::zeros);

          for (int l = 0; l < L; ++l) {
            int s = static_cast<int>(slot_idx_mat(d, l));
            if (s < 0) continue;

            double scale_l = K_base[l] / 200.0;
            double y_deterministic = K_curr[l] - (p_ref.beta_F * scale_l) * F_curr[l];
            double shock_mult = std::exp(zeta_day(w, d, l) - 0.5 * sigma_day * sigma_day);
            double y_true = std::max(0.40 * K_base[l], y_deterministic * shock_mult);

            // Pre-session felt readiness score (0..10)
            double r_obs = 6.3 - 0.90 * F_curr[l] + 18.0 * zeta_day(w, d, l);

            double rep_s  = slot_reps[s];
            double e_targ = slot_target_rpe[s];
            double d_base = slot_base_dose[s];
            double xi_s   = slot_base_xi[s];
            double vol_mult = 1.0;

            if (mode == 2) {
              // State-Contingent Auto-Regulated RPE Rules (Green / Amber / Red readiness zones)
              if (r_obs < 4.2) {
                // Red Zone: cap primary RPE at @6.0, trim set volume -18%, swap Tier 1/2 -> Tier 3 low axial shear
                e_targ = std::min(e_targ, 6.0);
                vol_mult = 0.82;
                xi_s = (l == 2 && d == 2) ? std::min(xi_s, 0.45) : std::min(xi_s, 0.12);
              } else if (r_obs < 5.3) {
                // Amber Zone: cap RPE by -0.5, trim set volume -10%, moderate axial shear
                e_targ = std::max(5.5, e_targ - 0.5);
                vol_mult = 0.90;
                xi_s *= 0.78;
              }
            }

            double iota_base = 30.0 / (40.0 + rep_s - slot_target_rpe[s]);
            double e_real = e_targ;
            double iota_real = iota_base;
            double rep_comp_ratio = 1.0;

            if (mode == 0) {
              // Fixed-KG Plan: attempts pre-calculated fixed barbell load against today's true readiness
              double w_bar = W_fixed_plan(w, d, l);
              double iota_attempt = w_bar / y_true;
              double raw_rpe = 10.0 + rep_s - 30.0 * (1.0 / std::max(0.25, iota_attempt) - 1.0);
              e_real = std::clamp(raw_rpe, 4.0, 10.2);
              if (raw_rpe > 10.0) {
                // Physical ceiling: athlete racks/strips bar upon hitting @10 failure
                double max_reps = std::max(1.0, 30.0 * (1.0 / std::min(0.97, std::max(0.25, iota_attempt)) - 1.0));
                rep_comp_ratio = std::clamp(max_reps / rep_s, 0.45, 0.92);
              }
              iota_real = std::min(0.96, iota_attempt);
            } else {
              // RPE-Based Plan (Static or Auto-Regulated) with realistic human RPE gauging noise
              e_real = std::clamp(e_targ + eta_rpe(w, d, l), 4.5, 10.0);
              iota_real = 30.0 / (40.0 + rep_s - e_real);
            }

            if (e_real >= 8.8) {
              path_grinds += 1.0;
            }

            double rpe_fac_base = logistic_sigmoid(slot_target_rpe[s] - 7.0);
            double rpe_fac_real = logistic_sigmoid(e_real - 7.0);
            double dose_scale = vol_mult * (iota_real / iota_base) * rep_comp_ratio *
                                ((0.55 + 0.45 * rpe_fac_real) / (0.55 + 0.45 * rpe_fac_base));

            // Bounded grinding microtrauma penalty when sets exceed @8.5 toward failure
            double grind_excess = std::min(2.0, smooth_pos(e_real - 8.5, 4.0));
            double grind_strain_mult = 1.0 + 0.22 * grind_excess * grind_excess;

            d_realized[l]     = d_base * dose_scale;
            d_mech_fatigue[l] = d_base * vol_mult * (iota_real / iota_base) * rep_comp_ratio * grind_strain_mult;
            xi_realized[l]    = xi_s;
          }

          double A_ax_d = xi_realized[0] * d_mech_fatigue[0] + xi_realized[2] * d_mech_fatigue[2];
          double dt = dt_week[d];
          double rK = std::exp(-dt / p_ref.tau_K);
          double rF = std::exp(-dt / p_ref.tau_F);

          arma::vec K_next(L), F_next(L);
          for (int l = 0; l < L; ++l) {
            int s = static_cast<int>(slot_idx_mat(d, l));
            if (s >= 0) {
              double logit_p = p_ref.alpha_0 + p_ref.alpha_1 * F_curr[l] +
                               0.45 * p_ref.alpha_1 * xi_realized[l] * d_mech_fatigue[l];
              double logit_o = (p_ref.alpha_0 - 1.35) + p_ref.alpha_1 * F_curr[l];
              path_pain += logistic_sigmoid(logit_p);
              path_omit += logistic_sigmoid(logit_o);
            }

            double xi_v = xi_realized[l];
            double r_spec = (d == 0 && l == 0) ? logistic_sigmoid(10.0 * (xi_v - 0.50)) :
                            (d == 0 && l == 1) ? logistic_sigmoid(14.0 * (xi_v - 0.14)) :
                            (d == 4 && l == 2) ? logistic_sigmoid(10.0 * (xi_v - 0.65)) : 0.0;
            double gK = (l == 1) ? gK_bp : gK_low;
            double spec_mult = 1.0 + 0.22 * r_spec + 0.18 * r_spec * (1.0 - r_spec);
            double mu_K = K_detrain[l] + rK * (K_curr[l] - K_detrain[l]) +
                          gK * std::log1p(d_realized[l] * spec_mult);

            double ax_ov = (l == 0 || l == 2)
                               ? (p_ref.c_ax * A_ax_d * A_ax_d + p_ref.c_int * 0.5 * (F_curr[0] + F_curr[2]) * A_ax_d)
                               : (0.60 * p_ref.c_int * xi_v * F_curr[2]);
            double mu_F = smooth_pos(rF * F_curr[l] + p_ref.g_F * d_mech_fatigue[l] + ax_ov, 12.0) + 0.03;

            K_next[l] = mu_K + proc_sd_K * std::sqrt(dt) * z_proc_K(w, d, l);
            F_next[l] = smooth_pos(mu_F + proc_sd_F * std::sqrt(dt) * z_proc_F(w, d, l), 14.0);
          }
          K_curr = K_next;
          F_curr = F_next;
        }
      }

      // Standardized 7-day post-block competition taper readout
      arma::vec f_init = {0.42, 0.34, 0.32};
      double path_kg_gain = 0.0;
      for (int l = 0; l < L; ++l) {
        double scale_l = K_base[l] / 200.0;
        double k_end = K_detrain[l] + rK_tap * (K_curr[l] - K_detrain[l]);
        double f_end = rF_tap * F_curr[l];
        double k_ini = K_detrain[l] + rK_tap * (K_base[l] - K_detrain[l]);
        double f_ini = rF_tap * f_init[l];
        path_kg_gain += (k_end - (p_ref.beta_F * scale_l) * f_end) -
                        (k_ini - (p_ref.beta_F * scale_l) * f_init[l]);
      }
      double path_pct_gain = 100.0 * path_kg_gain / total_base_1rm;
      double path_util_pct = path_pct_gain - (100.0 * lambda_pain_penalty / 717.0) * (path_pain + 2.0 * path_omit);

      kg_gain_modes[mode]     += path_kg_gain / n_mc;
      pct_gain_modes[mode]    += path_pct_gain / n_mc;
      pain_modes[mode]        += path_pain / n_mc;
      omit_modes[mode]        += path_omit / n_mc;
      grind_sets_modes[mode]  += path_grinds / n_mc;
      utility_pct_modes[mode] += path_util_pct / n_mc;
    }
  }

  CharacterVector mode_names = CharacterVector::create(
      "Fixed_KG_OpenLoop",
      "Static_RPE_PctBackoff",
      "Autoregulated_General_RPE"
  );

  return List::create(
      Named("mode")                 = mode_names,
      Named("scale_kappa")          = scale_kappa,
      Named("virtual_base_total_kg")= total_base_1rm,
      Named("sigma_day")            = sigma_day,
      Named("sigma_rpe_noise")      = sigma_rpe_noise,
      Named("peaked_gain_kg")       = kg_gain_modes,
      Named("peaked_gain_pct")      = pct_gain_modes,
      Named("expected_pain_events") = pain_modes,
      Named("expected_omit_events") = omit_modes,
      Named("grinder_slots_ge_8_8") = grind_sets_modes,
      Named("risk_adj_utility_pct") = utility_pct_modes
  );
}
