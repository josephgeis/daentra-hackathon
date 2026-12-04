"""Does the appointment-calendar result survive realistic booked-vs-used rates?

The calendar policy's win depends on how reliably booked transfusions turn into transfused units. Those rates
were assumed, so we sweep them across values anchored to published figures:
  as written         simulator defaults: 7% cancel; 70% / 82% / 42% of outpatient / inpatient / surgical used
                     (~65% of booked units transfused overall)
  Wales audit        ~77% transfused: "Where Do Platelets Go" audit (Welsh health boards): 70% of platelets
                     ordered for a specific patient were transfused to them, 21% not, 9% not recorded
  Parkland no-shows  outpatient no-show / cancellation 16.4% (Parkland Health infusion center, ASCO QTP 2020)
  pessimistic        15% cancellations everywhere and low use (~50% transfused)
  chaotic            25% cancellations everywhere and low use
Policies:
  fixed par level                 one standing order level for the whole year (weak baseline)
  monthly par (realistic)         what blood banks typically do: on the 1st of each month, reset the par to the
                                  last 28 days' average usage + a safety buffer (k x daily sd)
  monthly par by weekday          same, with a separate par for each weekday from the last 8 weeks
  weekday average, no calendar    recent level x weekday factor, updated daily (no ML, no appointments)
  calendar + weekday average      booked units x historical use rate + weekday-average emergency
Metric: units expired in 2024. Each policy's safety setting is chosen on 2023 (least waste with shortages on
<= 2% of days), locked, and then scored on 2024, so the test year is never used for tuning.

Output: outputs/calendar_sensitivity_runs.csv, outputs/calendar_sensitivity_summary.csv
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import inventory as inv  # noqa: E402
import simulate_hospital as S  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
SEEDS = [S.SEED, S.SEED + 1, S.SEED + 2]
VAL = ("2023-01-01", "2023-12-31")
TEST = ("2024-01-01", "2024-12-31")

SCENARIOS = {
    "as written": {},
    "Wales audit (~77% used)": {"p_used_outpatient_onc": 0.80, "p_used_inpatient_hemonc": 0.90,
                                "p_used_elective_surgery": 0.55},
    "Parkland no-shows (16% outpt)": {"cancel_outpatient_onc": 0.164},
    "pessimistic (~50% used)": {"cancel_outpatient_onc": 0.15, "cancel_inpatient_hemonc": 0.15,
                                "cancel_elective_surgery": 0.15, "p_used_outpatient_onc": 0.60,
                                "p_used_inpatient_hemonc": 0.70, "p_used_elective_surgery": 0.25},
    "chaotic (25% cancel)": {"cancel_outpatient_onc": 0.25, "cancel_inpatient_hemonc": 0.25,
                             "cancel_elective_surgery": 0.25, "p_used_outpatient_onc": 0.55,
                             "p_used_inpatient_hemonc": 0.65, "p_used_elective_surgery": 0.25},
}


def array_policy(fc, sd, z):
    """Fast order-up-to policy from precomputed per-day forecast and sd arrays."""
    def pol(i, c):
        h = c["horizon"]
        return fc[i + 1:i + 1 + h].sum() + z * np.sqrt((sd[i + 1:i + 1 + h] ** 2).sum())
    return pol


def monthly_par(f, by_weekday):
    """Par levels a blood bank would set at each month start from PAST usage only.
    Returns per-day (level, sd) arrays: level = mean usage, sd = daily sd (buffer = z * sd in the policy)."""
    y = f.y_total_units.values
    dates = f.date
    lvl, sd = np.full(len(f), np.nan), np.full(len(f), np.nan)
    month_starts = f.index[dates.dt.is_month_start]
    for k, s in enumerate(month_starts):
        e = month_starts[k + 1] if k + 1 < len(month_starts) else len(f)
        if by_weekday:
            if s < 56:
                continue
            hist = f.iloc[s - 56:s]
            m = hist.groupby("dow").y_total_units.agg(["mean", "std"])
            lvl[s:e] = f.dow.iloc[s:e].map(m["mean"]).values
            sd[s:e] = f.dow.iloc[s:e].map(m["std"]).values
        else:
            if s < 28:
                continue
            lvl[s:e], sd[s:e] = y[s - 28:s].mean(), y[s - 28:s].std()
    return lvl, sd


def forecasts(f):
    f = f.copy()
    for col in ["y_emerg_total", "y_total_units"]:
        f[col + "_ma28"] = f[col].shift(2).rolling(28).mean()   # lagged 2 days: safe for the Sat->Sun order
    ok = f.y_total_units_ma28.notna()
    tr, va = ok & (f.split == "train"), ok & (f.split == "val")
    out = {}

    def finish(name, fit):
        tot_val = fit(tr).clip(lower=0)                    # fit on 2016-2022: used to tune the buffer on 2023
        phi = (f.y_total_units - tot_val)[va].var() / tot_val[va].mean()
        tot = fit(tr | va).clip(lower=0)                   # refit on 2016-2023: used for the 2024 test
        sd = lambda t: np.sqrt(phi * t.clip(lower=1)).values
        out[name] = (tot.values, sd(tot), tot_val.values, sd(tot_val))

    def no_calendar(m):
        fac = (f.y_total_units / f.y_total_units_ma28)[m].groupby(f.dow[m]).mean()
        return f.dow.map(fac) * f.y_total_units_ma28

    def calendar(m):
        use = f.y_sched_total[m].sum() / f.booked_total[m].sum()
        fac = (f.y_emerg_total / f.y_emerg_total_ma28)[m].groupby(f.dow[m]).mean()
        return use * f.booked_total + f.dow.map(fac) * f.y_emerg_total_ma28

    finish("weekday average, no calendar", no_calendar)
    finish("calendar + weekday average", calendar)
    return out


def policy_families(f, zs=None):
    """name -> (family for tuning on 2023, family for testing on 2024, parameter grid)."""
    zs = zs or [round(z, 2) for z in np.arange(0, 3.51, 0.1)]
    arr = lambda a, b: lambda z: array_policy(a, b, z)
    fams = {"fixed par level": (inv.fixed_par, inv.fixed_par, list(range(12, 40)))}
    for name, wk in [("monthly par (realistic)", False), ("monthly par by weekday", True)]:
        lvl, sdv = monthly_par(f, wk)                      # past usage only: same rule in both years
        fams[name] = (arr(lvl, sdv), arr(lvl, sdv), zs)
    for name, (fc, sd, fc_v, sd_v) in forecasts(f).items():
        fams[name] = (arr(fc_v, sd_v), arr(fc, sd), zs)
    return fams


def tune_then_test(f, fam_val, fam_test, params):
    """Choose the setting on 2023, then run it on 2024. Returns (chosen param, 2024 summary dict)."""
    b = best(inv.frontier(f, fam_val, params, *VAL))
    _, s = inv.simulate_policy(f, fam_test(b.param), *TEST)
    return b.param, s


def best(fr):
    ok = fr[fr.days_with_shortage <= 0.02 * fr.days]
    return ok.loc[ok.units_expired.idxmin()] if len(ok) else fr.loc[fr.days_with_shortage.idxmin()]


def main():
    days = S.load_signals()
    rows = []
    zs = [round(z, 2) for z in np.arange(0, 3.51, 0.1)]
    for scen, fx in SCENARIOS.items():
        for seed in SEEDS:
            appts, demand = S.simulate(days, np.random.default_rng(seed), fx)
            f = S.build_features(days, appts, demand)
            used = appts.units_transfused.sum() / appts.units_booked.sum()
            for pol, (fam_val, fam_test, params) in policy_families(f, zs).items():
                param, b = tune_then_test(f, fam_val, fam_test, params)
                rows.append({"scenario": scen, "seed": seed, "booked_used_rate": used, "policy": pol,
                             "param_from_2023": param, "units_expired": b["units_expired"],
                             "waste_pct": b["waste_pct_of_ordered"], "short_units": b["short_units"],
                             "shortage_days": b["days_with_shortage"], "avg_on_hand": b["avg_on_hand"]})
            print("done", scen, seed, flush=True)
    r = pd.DataFrame(rows)
    r.to_csv(OUT / "calendar_sensitivity_runs.csv", index=False)
    s = (r.groupby(["scenario", "policy"], sort=False)
         [["booked_used_rate", "units_expired", "waste_pct", "short_units", "shortage_days", "avg_on_hand"]]
         .mean().round(2).reset_index())
    par = s[s.policy == "fixed par level"].set_index("scenario").units_expired
    s["waste_cut_vs_fixed_par_pct"] = (100 * (1 - s.units_expired / s.scenario.map(par))).round(0)
    mpar = s[s.policy == "monthly par (realistic)"].set_index("scenario").units_expired
    s["waste_cut_vs_monthly_par_pct"] = (100 * (1 - s.units_expired / s.scenario.map(mpar))).round(0)
    s.to_csv(OUT / "calendar_sensitivity_summary.csv", index=False)
    pd.set_option("display.width", 200)
    print(s.to_string(index=False))


if __name__ == "__main__":
    main()
