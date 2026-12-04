"""Write the expected outputs of forecast.py that hospital-sim's TypeScript port is tested against.

Output: hospital-sim/tests/fixtures/platelet-parity.json (small: parameters and a few orders; the test
reads the history itself from platelets/data/sim/features_daily.csv).

    python platelets/src/export_parity_fixture.py
"""
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import forecast as F  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "hospital-sim" / "tests" / "fixtures" / "platelet-parity.json"

# (order evening, units on hand, units booked for each covered day)
CASES = [
    ("2024-06-11", 7, [14]),        # Tuesday: covers Wednesday
    ("2024-06-14", 9, [12, 3]),     # Friday: covers Saturday + Sunday
    ("2024-06-14", 9, [0, 3]),      # Friday: ceiling uses the unrounded two-day target
    ("2024-06-15", 5, [8]),         # Saturday: no Sunday delivery, order 0
    ("2024-03-03", 12, [10]),       # Sunday: covers Monday
    ("2024-11-28", 0, [6]),         # Thanksgiving, empty shelf
    ("2024-12-27", 30, [4, 1]),     # Friday with a full shelf
]


def params(m):
    return {"use_rate": m.use_rate, "dispersion": m.dispersion,
            "weekday_factor": {str(k): v for k, v in m.weekday_factor.items()}}


def recommendations(hist, label):
    out = []
    for date, on_hand, booked in CASES:
        t = pd.Timestamp(date)
        h = hist[pd.to_datetime(hist.date) <= t]
        model = F.PlateletForecaster().fit(h)
        days = [(t + pd.Timedelta(days=k + 1)).date().isoformat() for k in range(len(booked))]
        rec = model.recommend_order(h, date, on_hand, dict(zip(days, booked)))
        out.append({"history": label, "date": date, "on_hand": on_hand, "booked": dict(zip(days, booked)),
                    "params": params(model), **rec})
    return out


def main():
    full = F.simulated_history()
    two_years = full[pd.to_datetime(full.date) >= "2023-01-01"]   # what the app's seed loads
    held_out = F.PlateletForecaster().fit(full[pd.to_datetime(full.date) < "2024-01-01"],
                                          calibrate_from="2023-01-01")
    fixture = {"fit_2016_2023_calibrated_on_2023": params(held_out),
               "cases": recommendations(full, "2016-2024") + recommendations(two_years, "2023-2024")}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(fixture, indent=1, default=float) + "\n")
    for c in fixture["cases"]:
        print(c["history"], c["date"], "order", c["order"])
    print("wrote", OUT)


if __name__ == "__main__":
    main()
