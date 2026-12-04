"""How much does forecasting emergency demand from flu + weather help ordering, as a function of how strong
those effects really are?

The simulator's flu/weather effect sizes are an assumption, so any single result about them is circular.
Instead we sweep them:
  none            flu and weather have no effect (calendar effects like weekends stay)
  real data       effect sizes estimated from real data (calibrate_real.py: FARS crashes, HHS Utah census)
  real upper CI   upper end of the real-data 95% intervals
  as written      the simulator's original hand-picked values
  2x as written   twice the hand-picked flu/weather values

For each scenario and seed: regenerate the hospital, train on 2016-2023, run each ordering policy through 2024.
Forecasters (all forecast total = scheduled from the calendar + emergency):
  weekday average       emergency = recent 28-day level x weekday factor   (no ML, no outside data)
  GBM internal          + gradient boosting on calendar and recent demand  (hospital's own data only)
  GBM + flu & weather   + real Utah ILINet flu and Salt Lake City weather
Recent-demand features are lagged 2 days so the Saturday order (which covers Sunday) never sees the future.
Headline metric: units expired in 2024. Each policy's safety setting is chosen on 2023 (least waste with
shortages on <= 2% of days, using models fit on 2016-2022), locked, then scored on 2024.

Outputs: outputs/sensitivity_runs.csv, outputs/sensitivity_summary.csv
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

sys.path.insert(0, str(Path(__file__).parent))
import calendar_sensitivity as CS  # noqa: E402
import inventory as inv  # noqa: E402
import simulate_hospital as S  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
SEEDS = [S.SEED, S.SEED + 1, S.SEED + 2]
TEST = ("2024-01-01", "2024-12-31")
MAX_SHORT_DAYS = 0.02

OUTSIDE = ["flu_icu", "flu_med", "tr_heat", "tr_snow", "mtp_heat"]  # flu + weather terms
D = S.DEFAULT_EFFECTS
real = json.loads((OUT / "real_effects.json").read_text())
SCENARIOS = {
    "none": {k: 0.0 for k in OUTSIDE},
    "real data": real["real"],
    "real upper CI": real["real_upper_ci"],
    "as written": {},
    "2x as written": {k: 2 * D[k] for k in OUTSIDE},
}

CAL = ["dow", "is_weekend", "is_holiday", "holiday_window", "summer_trauma_season", "month", "dayofyear"]
LAG = ["em_l2_rel", "em_ma7_l2_rel", "em_l9_rel"]
EXT = ["tmax_c", "tmin_c", "precip_mm", "snow_cm", "wili_reported", "wili_reported_chg"]


def add_lags(f):
    em = f.y_emerg_total
    f["em_ma28_l2"] = em.shift(2).rolling(28).mean()
    f["em_l2_rel"] = em.shift(2) / f.em_ma28_l2
    f["em_l9_rel"] = em.shift(9) / f.em_ma28_l2
    f["em_ma7_l2_rel"] = em.shift(2).rolling(7).mean() / f.em_ma28_l2
    f["em_rel"] = em / f.em_ma28_l2  # training target: demand relative to recent level (handles growth)
    return f


def forecasts(f):
    """Adds fc_<model> (total units) and sd_<model> columns. Train 2016-2022, dispersion from 2023, refit to 2023."""
    f = add_lags(f.copy())
    ok = f.em_ma28_l2.notna()
    tr, va = ok & (f.split == "train"), ok & (f.split == "val")
    trva = tr | va
    use_rate = f.loc[tr, "y_sched_total"].sum() / f.loc[tr, "booked_total"].sum()
    sched = use_rate * f.booked_total

    def wk(train_mask):
        fac = f[train_mask].groupby("dow").em_rel.mean()
        return f.dow.map(fac) * f.em_ma28_l2

    def gbm(cols):
        def fit(train_mask):
            m = HistGradientBoostingRegressor(max_iter=300, learning_rate=0.04, min_samples_leaf=40,
                                              l2_regularization=1.0, random_state=0)
            m.fit(f.loc[train_mask, cols], f.loc[train_mask, "em_rel"])
            return pd.Series(m.predict(f[cols]), index=f.index) * f.em_ma28_l2
        return fit

    models = {"weekday average": wk, "GBM internal": gbm(CAL + LAG), "GBM + flu & weather": gbm(CAL + LAG + EXT)}
    mae = {}
    for name, fit in models.items():
        em_val = fit(tr)                                   # fit on train, measure dispersion on 2023
        tot_val = (sched + em_val).clip(lower=0)
        f["fcv_" + name] = tot_val                         # 2016-2022 fit: used to tune the buffer on 2023
        resid = (f.y_total_units - tot_val)[va]
        phi = resid.var() / tot_val[va].mean()
        em = fit(trva)                                     # refit on 2016-2023 for the 2024 test
        f["fc_" + name] = (sched + em).clip(lower=0)
        f["sd_" + name] = np.sqrt(phi * f["fc_" + name].clip(lower=1))
        f["sdv_" + name] = np.sqrt(phi * tot_val.clip(lower=1))
        te = f.split == "test"
        mae[name] = float(np.mean(np.abs(f.y_emerg_total[te] - em[te])))
    return f, mae


def best(fr):
    ok = fr[fr.days_with_shortage <= MAX_SHORT_DAYS * fr.days]
    if not len(ok):
        return fr.loc[fr.days_with_shortage.idxmin()]
    return ok.loc[ok.units_expired.idxmin()]


def run(scenario, fx, seed, days):
    appts, demand = S.simulate(days, np.random.default_rng(seed), fx)
    f = S.build_features(days, appts, demand)
    f, mae = forecasts(f)
    te = f.split == "test"
    rows = []
    zs = [round(z, 2) for z in np.arange(0, 3.51, 0.1)]
    arr = lambda col, sdc: lambda z: CS.array_policy(f[col].values, f[sdc].values, z)
    fams = {"fixed par level": (inv.fixed_par, inv.fixed_par, list(range(12, 40)))}
    for name in mae:
        fams[name] = (arr("fcv_" + name, "sdv_" + name), arr("fc_" + name, "sd_" + name), zs)
    for policy, (fam_val, fam_test, params) in fams.items():
        param, b = CS.tune_then_test(f, fam_val, fam_test, params)
        rows.append({"scenario": scenario, "seed": seed, "policy": policy, "param_from_2023": param,
                     "emerg_MAE": mae.get(policy, np.nan), "units_expired": b["units_expired"],
                     "waste_pct": b["waste_pct_of_ordered"], "short_units": b["short_units"],
                     "shortage_days": b["days_with_shortage"], "avg_on_hand": b["avg_on_hand"],
                     "units_demanded": b["units_demanded"]})
    # how much of daily emergency variance the outside signals could explain at most, in this scenario
    rows.append({"scenario": scenario, "seed": seed, "policy": "_emerg_sd",
                 "emerg_MAE": float(f.y_emerg_total[te].std())})
    return rows


def main():
    days = S.load_signals()
    rows = []
    for scen, fx in SCENARIOS.items():
        for seed in SEEDS:
            rows += run(scen, fx, seed, days)
            print("done", scen, seed, flush=True)
    r = pd.DataFrame(rows)
    r.to_csv(OUT / "sensitivity_runs.csv", index=False)
    r = r[r.policy != "_emerg_sd"]
    summ = (r.groupby(["scenario", "policy"], sort=False)
            [["emerg_MAE", "units_expired", "waste_pct", "short_units", "shortage_days", "avg_on_hand"]]
            .mean().round(2).reset_index())
    base = summ[summ.policy == "GBM internal"].set_index("scenario").units_expired
    summ["expired_vs_GBM_internal"] = (summ.units_expired - summ.scenario.map(base)).round(1)
    summ.to_csv(OUT / "sensitivity_summary.csv", index=False)
    pd.set_option("display.width", 200)
    print(summ.to_string(index=False))


if __name__ == "__main__":
    main()
