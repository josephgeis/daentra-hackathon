"""Train on past years, test on later years: does a non-clinical signal tell us where sepsis will rise?

Task:   for each hospital, predict the log change in Medicare sepsis discharges (DRG 870-872)
        from year t to t+1, using only information available at the end of year t.
Split:  expanding window. To test target year T, train on all target years < T.
        Test years: 2022, 2023, 2024 (the most recent data). Train years start at 2015.
Compare: persistence ("same as last year"), drift, and models with growing feature sets (ablation).
"""
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.inspection import permutation_importance
from sklearn.linear_model import RidgeCV
from sklearn.metrics import average_precision_score, mean_absolute_error, mean_squared_error, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.impute import SimpleImputer
from scipy.stats import spearmanr

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
OUT.mkdir(exist_ok=True)

MIN_SEPSIS = 25           # hospitals with at least this many sepsis discharges in year t
SURGE = np.log(1.15)      # "surge" = sepsis discharges up 15%+ next year
TEST_YEARS = [2022, 2023, 2024]
FIRST_TARGET = 2015

panel = pd.read_parquet(ROOT / "data" / "processed" / "panel.parquet")

GROUPS = {
    "hospital_history": ["log_sepsis", "log_tot", "sep_share", "sep_mcc_frac", "sep_avg_pay", "d_log_sepsis",
                         "d_log_sepsis_2", "d_log_tot", "d_sep_share", "d_mcc_frac", "sep_share_vs_state",
                         "st_d_log_sepsis", "years_observed", "avg_los", "ruca"],
    "patient_mix": ["bene_avg_age", "bene_risk", "d_risk", "pct_age_lt65", "pct_age_gt84", "pct_dual",
                    "d_pct_dual", "pct_female", "pct_black", "pct_hisp"]
                   + [c for c in panel.columns if c.startswith("cc_")],
    "market_network": ["cty_n_hosp", "cty_d_n_hosp", "cty_d_log_sepsis", "mkt_share_sepsis"],
    "county_medicare_use": ["cty_ma_rate", "d_cty_ma_rate", "d_log_cty_ffs_benes", "cty_avg_age", "cty_dual_pct",
                            "cty_risk", "cty_ip_per1k", "d_cty_ip_per1k", "cty_er_per1k", "d_cty_er_per1k",
                            "cty_readmit_pct", "cty_snf_per1k", "cty_hh_per1k", "cty_hospice_per1k",
                            "cty_dialysis_pct", "cty_em_per1k", "cty_fqhc_per1k", "cty_ambulance_per1k",
                            "cty_spend_pc", "st_pqi_pneumonia_75", "st_pqi_uti_75", "d_st_pqi_pneumonia_75",
                            "d_st_pqi_uti_75", "st_pqi_chf_75", "st_pqi_copd_75", "st_pqi_diabetes_75"],
    "social_vulnerability": [c for c in panel.columns if c.startswith("svi_")] + ["unemp_rate", "unemp_change"],
    "environment": ["aqi_median", "aqi_p90", "aqi_bad_days", "aqi_pm25_share", "temp_annual", "temp_dec",
                    "temp_jul", "temp_anom", "precip_annual", "precip_anom", "pdsi_annual", "pdsi_dec"],
    "flu_signal": ["flu_early_mean", "flu_early_last", "flu_season_mean", "flu_season_peak", "flu_early_vs_norm"],
}
GROUPS = {k: [c for c in v if c in panel.columns] for k, v in GROUPS.items()}

# Ablation ladder: each step adds one group to the previous step
LADDER = [
    ("hospital history only", ["hospital_history"]),
    ("+ patient mix", ["hospital_history", "patient_mix"]),
    ("+ market / provider network", ["hospital_history", "patient_mix", "market_network"]),
    ("+ county Medicare use", ["hospital_history", "patient_mix", "market_network", "county_medicare_use"]),
    ("+ social vulnerability", ["hospital_history", "patient_mix", "market_network", "county_medicare_use",
                                "social_vulnerability"]),
    ("+ environment", ["hospital_history", "patient_mix", "market_network", "county_medicare_use",
                       "social_vulnerability", "environment"]),
    ("+ flu signal (all)", list(GROUPS)),
]


def cols(groups):
    return [c for g in groups for c in GROUPS[g]]


def gbm():
    return HistGradientBoostingRegressor(max_iter=400, learning_rate=0.04, max_leaf_nodes=31, min_samples_leaf=60,
                                         l2_regularization=1.0, random_state=0)


def ridge():
    return make_pipeline(SimpleImputer(strategy="median"), StandardScaler(), RidgeCV(alphas=np.logspace(-1, 4, 20)))


def metrics(y, p, base_mse):
    surge = (y > SURGE).astype(int)
    return {
        "MAE (log change)": mean_absolute_error(y, p),
        "RMSE": np.sqrt(mean_squared_error(y, p)),
        "skill vs persistence": 1 - mean_squared_error(y, p) / base_mse,
        "spearman": spearmanr(y, p).statistic if np.std(p) > 0 else np.nan,
        "surge AUROC": roc_auc_score(surge, p) if np.std(p) > 0 else 0.5,
        "surge AUPRC": average_precision_score(surge, p) if np.std(p) > 0 else surge.mean(),
        "surge rate": surge.mean(),
    }


def main():
    d = panel[(panel.sepsis >= MIN_SEPSIS) & panel.y.notna() & (panel.target_year >= FIRST_TARGET)].copy()
    d["y_clip"] = d.y.clip(-1.0, 1.0)  # train on clipped target; evaluate on the real one
    print(f"modelling rows: {len(d)}  hospitals: {d.ccn.nunique()}  target years: "
          f"{d.target_year.min()}-{d.target_year.max()}")

    rows, preds = [], []
    for T in TEST_YEARS:
        tr, te = d[d.target_year < T], d[d.target_year == T]
        y = te.y.values
        base_mse = mean_squared_error(y, np.zeros_like(y))
        res = {"persistence (no change)": np.zeros_like(y),
               "drift (avg past change)": np.full_like(y, tr[tr.target_year >= T - 3].y_clip.mean())}
        res["ridge: hospital history"] = ridge().fit(tr[cols(["hospital_history"])], tr.y_clip).predict(
            te[cols(["hospital_history"])])
        res["ridge: all signals"] = ridge().fit(tr[cols(GROUPS)], tr.y_clip).predict(te[cols(GROUPS)])
        for name, groups in LADDER:
            res["GBM: " + name] = gbm().fit(tr[cols(groups)], tr.y_clip).predict(te[cols(groups)])
        for name, p in res.items():
            rows.append({"test_year": T, "model": name, "n": len(te), **metrics(y, p, base_mse)})
        preds.append(te[["ccn", "name", "state", "fips", "year", "target_year", "sepsis", "sepsis_next", "y"]]
                     .assign(pred_full=res["GBM: + flu signal (all)"],
                             pred_hosp=res["GBM: hospital history only"]))
        print("done", T)

    m = pd.DataFrame(rows)
    m.to_csv(OUT / "metrics_by_year.csv", index=False)
    summary = m.groupby("model", sort=False).mean(numeric_only=True).drop(columns="test_year")
    summary.to_csv(OUT / "metrics_summary.csv")
    pd.set_option("display.width", 200)
    print(summary.round(3).to_string())

    pr = pd.concat(preds)
    pr.to_csv(OUT / "test_predictions.csv", index=False)

    # Which signals matter? permutation importance by group on the most recent test year
    T = TEST_YEARS[-1]
    tr, te = d[d.target_year < T], d[d.target_year == T]
    X = cols(GROUPS)
    model = gbm().fit(tr[X], tr.y_clip)
    rng = np.random.default_rng(0)
    base = mean_squared_error(te.y, model.predict(te[X]))
    grp_imp = []
    for g, cs in GROUPS.items():
        incs = []
        for _ in range(5):
            Xp = te[X].copy()
            idx = rng.permutation(len(Xp))
            Xp[cs] = Xp[cs].values[idx]
            incs.append(mean_squared_error(te.y, model.predict(Xp)) - base)
        grp_imp.append({"group": g, "mse_increase": np.mean(incs), "n_features": len(cs)})
    gi = pd.DataFrame(grp_imp).sort_values("mse_increase", ascending=False)
    gi.to_csv(OUT / "importance_groups.csv", index=False)
    print(gi.to_string(index=False))
    pi = permutation_importance(model, te[X], te.y, n_repeats=5, random_state=0, scoring="neg_mean_squared_error")
    fi = pd.DataFrame({"feature": X, "importance": pi.importances_mean}).sort_values("importance", ascending=False)
    fi["group"] = fi.feature.map({c: g for g, cs in GROUPS.items() for c in cs})
    fi.to_csv(OUT / "importance_features.csv", index=False)
    print(fi.head(20).to_string(index=False))

    # Forward forecast: train on everything, predict 2025 from 2024 features
    full = gbm().fit(d[X], d.y_clip)
    cur = panel[(panel.year == 2024) & (panel.sepsis >= MIN_SEPSIS)].copy()
    cur["pred_log_change"] = full.predict(cur[X])
    cur["pred_sepsis_2025"] = cur.sepsis * np.exp(cur.pred_log_change)
    cur[["ccn", "name", "state", "fips", "sepsis", "pred_log_change", "pred_sepsis_2025"]] \
        .sort_values("pred_log_change", ascending=False).to_csv(OUT / "forecast_2025.csv", index=False)


if __name__ == "__main__":
    main()
