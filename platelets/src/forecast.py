"""Platelet order recommender: daily weekday pattern + appointment calendar.

This is the "Our forecast" policy from the charts, packaged so it can be called on any hospital's daily history.

Model, for a target day d:
    scheduled(d)  = use_rate x units booked for d (as of the evening before)
    emergency(d)  = weekday_factor[weekday(d)] x mean emergency units over the 28 days ending d-2
    expected(d)   = scheduled(d) + emergency(d)
    sd(d)         = sqrt(dispersion x expected(d))
Order tonight = max(0, ceil(expected units for the days this delivery must cover + safety_z x combined sd - units on hand)).
The Saturday delivery also covers Sunday (no Sunday deliveries), so a Friday-evening order covers 2 days.

Python:
    from forecast import PlateletForecaster
    model = PlateletForecaster().fit(history)                  # history: DataFrame, columns below
    rec = model.recommend_order(history, order_date="2024-06-14", on_hand=9, booked={"2024-06-15": 12})

Command line:
    python platelets/src/forecast.py --history my_history.csv --date 2024-06-14 --on-hand 9 --booked 12
    python platelets/src/forecast.py --demo            # runs on the simulated hospital

History columns (one row per day, consecutive days, at least 8 weeks):
    date             YYYY-MM-DD
    units_total      platelet units transfused that day
    units_scheduled  of those, units given to booked (scheduled) patients
    units_booked     units booked for that day as of the evening before
"""
import argparse
import sys
from dataclasses import dataclass, field
from math import ceil
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

LEVEL_DAYS, LAG = 28, 2          # emergency level = mean of the 28 days ending 2 days before the target day
NO_DELIVERY_WEEKDAY = 6          # Sunday
DEFAULT_SAFETY_Z = 2.1           # default from the original nearest-unit simulation



def z_to_coverage(z):
    """Coverage level (%) for a safety z: the planned chance that stock covers the day's use, under a normal
    approximation. The default z 2.1 is 98.2% coverage, shown to users as 98%."""
    return 100 * NormalDist().cdf(z)


# The coverage levels users can choose, and the z behind each. One rule: each z gives its label's coverage,
# rounded (z 2.35 -> 99.06%, shown as 99%). That keeps the recommended 98% at z 2.1, the value tuned on 2023.
# hospital-sim/lib/platelet-model.ts has the same table; tests/platelet-model.test.ts checks they match.
COVERAGE_LEVELS = {"90": 1.3, "95": 1.65, "98": 2.1, "99": 2.35, "99.5": 2.6, "99.9": 3.1}
DEFAULT_COVERAGE = "98"


def coverage_to_z(level):
    """Safety z for a coverage level from COVERAGE_LEVELS, e.g. "99" or 99 -> 2.35."""
    key = f"{float(level):g}"
    if key not in COVERAGE_LEVELS:
        raise ValueError(f"coverage level must be one of {', '.join(COVERAGE_LEVELS)} (percent)")
    return COVERAGE_LEVELS[key]


def _prep(history):
    h = history.copy()
    h["date"] = pd.to_datetime(h["date"])
    h = h.sort_values("date").set_index("date").asfreq("D")
    missing = h.units_total.isna().sum()
    if missing:
        raise ValueError(f"history has {missing} missing days; supply one row per day")
    h["units_emergency"] = h.units_total - h.units_scheduled
    return h


def _level(emerg, day):
    """Mean emergency units over the LEVEL_DAYS days ending LAG days before `day` (all known when ordering)."""
    end = day - pd.Timedelta(days=LAG)
    win = emerg.loc[end - pd.Timedelta(days=LEVEL_DAYS - 1):end]
    if len(win) < LEVEL_DAYS:
        raise ValueError(f"need {LEVEL_DAYS + LAG} days of history before {day.date()}")
    return win.mean()


@dataclass
class PlateletForecaster:
    safety_z: float = DEFAULT_SAFETY_Z
    use_rate: float = np.nan
    weekday_factor: dict = field(default_factory=dict)
    dispersion: float = np.nan

    def fit(self, history, calibrate_from=None):
        """Learn use rate and weekday factors from `history`.
        Dispersion is measured on days >= `calibrate_from` using a fit on days before it (out of sample);
        if not given, the last 365 days are used for that."""
        h = _prep(history)
        cal = pd.Timestamp(calibrate_from) if calibrate_from else h.index[-1] - pd.Timedelta(days=364)
        self._fit_rates(h[h.index < cal])
        fc = self.expected_series(h)[h.index >= cal]
        resid = (h.units_total[h.index >= cal] - fc).dropna()
        fc = fc[resid.index]
        self._fit_rates(h)
        self.dispersion = float(resid.var() / fc.mean())
        return self

    def _fit_rates(self, h):
        self.use_rate = float(h.units_scheduled.sum() / h.units_booked.sum())
        lvl = h.units_emergency.shift(LAG).rolling(LEVEL_DAYS).mean()
        rel = (h.units_emergency / lvl).dropna()
        self.weekday_factor = rel.groupby(rel.index.dayofweek).mean().to_dict()
        return self

    def expected_series(self, h):
        """Expected units for every day of a prepared history (vectorized; uses only data known in time)."""
        lvl = h.units_emergency.shift(LAG).rolling(LEVEL_DAYS).mean()
        return self.use_rate * h.units_booked + pd.Series(h.index.dayofweek, index=h.index).map(self.weekday_factor) * lvl

    def _expected(self, h, day, booked):
        return self.use_rate * booked + self.weekday_factor[day.dayofweek] * _level(h.units_emergency, day)

    def predict(self, history, day, booked):
        """Expected units and sd for one target day, given units booked for it."""
        h = _prep(history)
        day = pd.Timestamp(day)
        m = self._expected(h, day, booked)
        return float(m), float(np.sqrt(self.dispersion * max(m, 1.0)))

    def recommend_order(self, history, order_date, on_hand, booked):
        """Units to order on the evening of `order_date` for next-morning delivery.
        booked: {date: units booked} for the day(s) covered (tomorrow, plus Sunday when tomorrow is Saturday).
        A missing date counts as 0 booked. Returns a dict with the order and its parts."""
        t = pd.Timestamp(order_date)
        tomorrow = t + pd.Timedelta(days=1)
        if tomorrow.dayofweek == NO_DELIVERY_WEEKDAY:
            return {"order": 0, "note": "No delivery on Sunday. Friday's order already covered it."}
        days = [tomorrow] + ([tomorrow + pd.Timedelta(days=1)] if tomorrow.dayofweek == 5 else [])
        booked = {pd.Timestamp(k): v for k, v in (booked or {}).items()}
        parts = [self.predict(history, d, booked.get(d, 0)) for d in days]
        expected = sum(m for m, _ in parts)
        sd = float(np.sqrt(sum(s ** 2 for _, s in parts)))
        target = expected + self.safety_z * sd
        return {"order": max(0, ceil(target - on_hand)), "covers": [d.date().isoformat() for d in days],
                "expected_use": round(float(expected), 1), "safety_stock": round(float(self.safety_z * sd), 1),
                "order_up_to": round(float(target), 1), "on_hand": on_hand}


# ---------------------------------------------------------------- simulated hospital helpers
def simulated_history():
    """The simulated hospital's daily history in the input format (data/sim)."""
    sim = Path(__file__).resolve().parents[1] / "data" / "sim" / "features_daily.csv"
    f = pd.read_csv(sim, parse_dates=["date"])
    return pd.DataFrame({"date": f.date, "units_total": f.y_total_units, "units_scheduled": f.y_sched_total,
                         "units_booked": f.booked_total})


def backtest(history, start, end, safety_z, model):
    """Replay the inventory simulator over [start, end] with this model's orders."""
    sys.path.insert(0, str(Path(__file__).parent))
    import inventory as inv
    h = _prep(history).reset_index()
    feats = pd.DataFrame({"date": h.date, "y_total_units": h.units_total})
    m = PlateletForecaster(safety_z, model.use_rate, model.weekday_factor, model.dispersion)
    fc = m.expected_series(h.set_index("date")).values
    sd = np.sqrt(m.dispersion * np.clip(fc, 1, None))

    def pol(i, c):
        hz = c["horizon"]
        # Stock on hand is counted in whole units, so ceiling the target gives the same order.
        return ceil(fc[i + 1:i + 1 + hz].sum() + safety_z * np.sqrt((sd[i + 1:i + 1 + hz] ** 2).sum()))
    _, s = inv.simulate_policy(feats, pol, start, end)
    return s


def choose_safety_z(history, year, zs=np.arange(0, 3.01, 0.1), max_short=0.02):
    """Pick the least-waste safety_z with shortages on <= max_short of days in `year`,
    using a model fit only on data before that year."""
    h = history[pd.to_datetime(history.date) < f"{year + 1}-01-01"]
    model = PlateletForecaster().fit(h[pd.to_datetime(h.date) < f"{year}-01-01"])
    rows = [(z, backtest(h, f"{year}-01-01", f"{year}-12-31", z, model)) for z in zs]
    ok = [(z, s) for z, s in rows if s["days_with_shortage"] <= max_short * s["days"]]
    return min(ok, key=lambda r: r[1]["units_expired"])[0] if ok else max(zs)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--history", help="CSV with date, units_total, units_scheduled, units_booked")
    ap.add_argument("--date", help="evening the order is placed (YYYY-MM-DD); default: last day in history")
    ap.add_argument("--on-hand", type=int, default=0, help="usable units on the shelf tonight")
    ap.add_argument("--booked", type=float, nargs="+", default=[0],
                    help="units booked for tomorrow (and Sunday, if tomorrow is Saturday)")
    ap.add_argument("--coverage", choices=list(COVERAGE_LEVELS),
                    help="coverage level in percent (default: 98, the recommended setting)")
    ap.add_argument("--safety-z", type=float, default=DEFAULT_SAFETY_Z,
                    help="advanced: the z behind the coverage level (default 2.1 = 98%% coverage)")
    ap.add_argument("--demo", action="store_true", help="use the simulated hospital's history")
    a = ap.parse_args()
    hist = simulated_history() if a.demo or not a.history else pd.read_csv(a.history)
    t = pd.Timestamp(a.date) if a.date else pd.to_datetime(hist.date).max()
    hist = hist[pd.to_datetime(hist.date) <= t]
    z = coverage_to_z(a.coverage) if a.coverage else a.safety_z
    model = PlateletForecaster(safety_z=z).fit(hist)
    days = [t + pd.Timedelta(days=k + 1) for k in range(len(a.booked))]
    rec = model.recommend_order(hist, t, a.on_hand, dict(zip(days, a.booked)))
    level = next((k for k, v in COVERAGE_LEVELS.items() if v == z), None)
    rec["coverage"] = f"{level}%" if level else f"{z_to_coverage(z):.1f}% (custom z {z})"
    for k, v in rec.items():
        print(f"{k:>14}: {v}")


if __name__ == "__main__":
    main()
