"""Does ordering to cover two days ahead improve the waste-vs-shortage trade-off?

Current policy: each evening's order brings stock up to tomorrow's expected use + safety stock (a Friday order
covers Saturday + Sunday, because there is no Sunday delivery). Two-days-ahead policy: the same, but every order
also covers the following day (a Friday order covers Saturday, Sunday and Monday). Deliveries stay daily.

Covering an extra day always means more stock, so it will cut shortages at any fixed coverage level; the fair
question is whether it cuts shortages *for the same waste*. Two comparisons, both on the calendar + weekday
forecast (the same expected-use model as forecast.py):
  tuned     each policy's coverage level chosen on 2023 (least waste with shortages on <= 2% of days), then
            locked and scored on 2024. z runs from -2 to 3.5 so the two-day policy can also hold *less*.
  curve     on 2024 itself, the least waste each policy can reach with shortages on at most k days
            (k = 3, 5, 7, 10): how the whole trade-off curves compare.
Same 5 booking scenarios x 3 seeds as calendar_sensitivity.py.

Output: outputs/two_day_runs.csv, outputs/two_day_summary.csv
"""
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import calendar_sensitivity as CS  # noqa: E402
import improvements as IMP  # noqa: E402
import inventory as inv  # noqa: E402
import simulate_hospital as S  # noqa: E402

OUT = CS.OUT
ZS = [round(z, 2) for z in np.arange(-2.0, 3.51, 0.1)]
CAPS = [3, 5, 7, 10]
POLICIES = {"1 day (current)": 0, "2 days ahead": 1}


def policy(fc, sd, z, extra):
    def pol(i, c):
        h = c["horizon"] + extra
        return fc[i + 1:i + 1 + h].sum() + z * np.sqrt((sd[i + 1:i + 1 + h] ** 2).sum())
    return pol


def one(args):
    scen, seed = args
    days = S.load_signals()
    appts, demand = S.simulate(days, np.random.default_rng(seed), CS.SCENARIOS[scen])
    f = S.build_features(days, appts, demand)
    F = IMP.calendar_forecast(f)
    rows = []
    for name, extra in POLICIES.items():
        val = pd.DataFrame([{**inv.simulate_policy(f, policy(F["fc_val"], F["sd_val"], z, extra), *CS.VAL)[1],
                             "z": z} for z in ZS])
        z = CS.best(val).z
        t = inv.simulate_policy(f, policy(F["fc_test"], F["sd_test"], z, extra), *CS.TEST)[1]
        curve = pd.DataFrame([inv.simulate_policy(f, policy(F["fc_test"], F["sd_test"], zz, extra), *CS.TEST)[1]
                              for zz in ZS])
        row = {"scenario": scen, "seed": seed, "policy": name, "z_from_2023": z,
               "units_expired": t["units_expired"], "waste_pct": t["waste_pct_of_ordered"],
               "shortage_days": t["days_with_shortage"], "short_units": t["short_units"],
               "avg_on_hand": t["avg_on_hand"]}
        for k in CAPS:
            ok = curve[curve.days_with_shortage <= k]
            row[f"least_expired_at_<={k}_short_days"] = ok.units_expired.min() if len(ok) else np.nan
        rows.append(row)
    print("done", scen, seed, flush=True)
    return rows


def main():
    jobs = [(s, seed) for s in CS.SCENARIOS for seed in CS.SEEDS]
    with ProcessPoolExecutor(max_workers=6) as ex:
        rows = [r for rs in ex.map(one, jobs) for r in rs]
    r = pd.DataFrame(rows)
    r.to_csv(OUT / "two_day_runs.csv", index=False)
    cols = [c for c in r.columns if c not in ("scenario", "seed", "policy")]
    s = r.groupby(["scenario", "policy"], sort=False)[cols].mean().round(2).reset_index()
    s.to_csv(OUT / "two_day_summary.csv", index=False)
    pd.set_option("display.width", 250)
    print(s.to_string(index=False))
    print("\nAll scenarios:")
    print(r.groupby("policy", sort=False)[cols].mean().round(1).T.to_string())


if __name__ == "__main__":
    main()
