"""Can we get less waste for the same shortages? Tests two changes to the calendar + weekday forecast.

Diagnosis (one 2024 run): half of our forecast's waste expired on Sundays (Saturday's delivery covers two
days) and most shortages fell on Fridays, so one buffer size for every day looked badly placed.

Variants of "calendar + weekday average" (same expected-use forecast in every variant):
  current             one safety_z; sd = sqrt(phi x expected), one phi for all days
  weekday sd          phi estimated separately for each weekday (how noisy each day really is)
  shelf-life aware    when ordering Saturday's delivery (covers Sat + Sun), units on the shelf that expire
                      after Saturday count only toward Saturday's expected use, not Sunday's
  Saturday buffer     separate safety_z for the 2-day Saturday delivery and for every other delivery
  Saturday + shelf    both of the above
  all three           weekday sd + Saturday buffer + shelf-life aware
Every setting is chosen on 2023 (least waste with shortages on <= 2% of days; forecasts fit 2016-2022),
then locked and scored on 2024 (forecasts refit 2016-2023). Same 5 booking scenarios x 3 seeds as
calendar_sensitivity.py.

Output: outputs/improvements_runs.csv, outputs/improvements_summary.csv
"""
import itertools
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import calendar_sensitivity as CS  # noqa: E402
import inventory as inv  # noqa: E402
import simulate_hospital as S  # noqa: E402

OUT = CS.OUT
Z1 = [round(z, 2) for z in np.arange(0, 3.51, 0.1)]
Z2 = [round(z, 2) for z in np.arange(0, 3.51, 0.2)]
VARIANTS = ["current", "weekday sd", "shelf-life aware", "Saturday buffer", "Saturday + shelf", "all three"]


def calendar_forecast(f):
    """Expected units (fit 2016-2022 for tuning, 2016-2023 for testing) and two dispersion estimates,
    both measured on 2023 residuals of the 2016-2022 fit."""
    f = f.copy()
    for col in ["y_emerg_total", "y_total_units"]:
        f[col + "_ma28"] = f[col].shift(2).rolling(28).mean()
    ok = f.y_total_units_ma28.notna()
    tr, va = ok & (f.split == "train"), ok & (f.split == "val")

    def fit(m):
        use = f.y_sched_total[m].sum() / f.booked_total[m].sum()
        fac = (f.y_emerg_total / f.y_emerg_total_ma28)[m].groupby(f.dow[m]).mean()
        return (use * f.booked_total + f.dow.map(fac) * f.y_emerg_total_ma28).clip(lower=0)

    fc_val, fc_test = fit(tr), fit(tr | va)
    r = (f.y_total_units - fc_val)[va]
    phi_all = r.var() / fc_val[va].mean()
    phi_dow = (r.groupby(f.dow[va]).var() / fc_val[va].groupby(f.dow[va]).mean())
    sd = lambda fc, phi: np.sqrt(phi * fc.clip(lower=1)).values
    phi_d = f.dow.map(phi_dow)
    return {"fc_val": fc_val.values, "fc_test": fc_test.values,
            "sd_val": sd(fc_val, phi_all), "sd_test": sd(fc_test, phi_all),
            "sdd_val": sd(fc_val, phi_d), "sdd_test": sd(fc_test, phi_d)}


def policy(fc, sd, z_week, z_sat):
    def pol(i, c):
        h = c["horizon"]
        z = z_sat if h == 2 else z_week
        return fc[i + 1:i + 1 + h].sum() + z * np.sqrt((sd[i + 1:i + 1 + h] ** 2).sum())
    return pol


def shelf_aware(fc):
    """Units that expire after tomorrow can't cover Sunday: on a 2-day order, count them only up to
    tomorrow's expected use."""
    def usable(stock, i, c):
        if c["horizon"] == 1:
            return len(stock)
        last_day = sum(1 for r in stock if r == 1)
        return len(stock) - last_day + int(round(min(last_day, fc[i + 1])))
    return usable


def run_variant(f, F, name):
    dow_sd = name in ("weekday sd", "all three")
    shelf = name in ("shelf-life aware", "Saturday + shelf", "all three")
    two = name in ("Saturday buffer", "Saturday + shelf", "all three")
    sdv, sdt = (F["sdd_val"], F["sdd_test"]) if dow_sd else (F["sd_val"], F["sd_test"])
    grid = list(itertools.product(Z2, Z2)) if two else [(z, z) for z in Z1]

    def go(fc, sd, zs, period):
        u = shelf_aware(fc) if shelf else None
        return inv.simulate_policy(f, policy(fc, sd, *zs), *period, usable=u)[1]

    val = pd.DataFrame([{**go(F["fc_val"], sdv, zs, CS.VAL), "zs": zs} for zs in grid])
    pick = CS.best(val)
    test = go(F["fc_test"], sdt, pick.zs, CS.TEST)
    # diagnostic only (uses 2024): least waste reachable on 2024's own curve at <= 2% shortage days
    curve = pd.DataFrame([go(F["fc_test"], sdt, zs, CS.TEST) for zs in grid])
    ok = curve[curve.days_with_shortage <= 0.02 * curve.days]
    return {"variant": name, "z_week": pick.zs[0], "z_saturday": pick.zs[1],
            "units_expired": test["units_expired"], "waste_pct": test["waste_pct_of_ordered"],
            "shortage_days": test["days_with_shortage"], "short_units": test["short_units"],
            "avg_on_hand": test["avg_on_hand"],
            "curve_best_expired_2024": ok.units_expired.min() if len(ok) else np.nan}


def one(args):
    scen, seed = args
    days = S.load_signals()
    appts, demand = S.simulate(days, np.random.default_rng(seed), CS.SCENARIOS[scen])
    f = S.build_features(days, appts, demand)
    F = calendar_forecast(f)
    rows = [{"scenario": scen, "seed": seed, **run_variant(f, F, v)} for v in VARIANTS]
    print("done", scen, seed, flush=True)
    return rows


def main():
    jobs = [(s, seed) for s in CS.SCENARIOS for seed in CS.SEEDS]
    with ProcessPoolExecutor(max_workers=6) as ex:
        rows = [r for rs in ex.map(one, jobs) for r in rs]
    r = pd.DataFrame(rows)
    r.to_csv(OUT / "improvements_runs.csv", index=False)
    s = (r.groupby(["scenario", "variant"], sort=False)
         [["units_expired", "waste_pct", "shortage_days", "short_units", "avg_on_hand", "curve_best_expired_2024"]]
         .mean().round(2).reset_index())
    base = s[s.variant == "current"].set_index("scenario").units_expired
    s["expired_vs_current_pct"] = (100 * (s.units_expired / s.scenario.map(base) - 1)).round(0)
    s.to_csv(OUT / "improvements_summary.csv", index=False)
    pd.set_option("display.width", 220)
    print(s.to_string(index=False))
    print("\nAll scenarios:")
    print(r.groupby("variant", sort=False)[["units_expired", "shortage_days", "short_units",
                                            "curve_best_expired_2024"]].mean().round(1).to_string())


if __name__ == "__main__":
    main()
