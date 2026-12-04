"""Platelet inventory / ordering simulator for the simulated hospital.

Rules (simple, stated, easy to defend in a demo):
  * Every evening the blood bank places one order; it arrives next morning (lead time 1 day).
    The supplier does not deliver on Sundays, so Saturday's delivery must cover Saturday + Sunday.
  * Platelets have a 5-7 day shelf life from collection; after testing and shipping, units arrive
    with 2-4 days left (random). Units expire at the end of their last day.
  * Units are issued oldest-first (FIFO). Demand that can't be met triggers a STAT delivery
    (counted as a shortage event).
  * Costs are illustrative: $550 per unit purchased, wasted units are lost purchase cost, each STAT
    shortage unit adds a $1,200 penalty (courier + delay risk).

A policy is a function policy(t, ctx) -> order-up-to level S covering the days until the next
delivery: ctx["horizon"] is 1 normally, 2 when tomorrow is Saturday. Rows t+1..t+horizon of
ctx["feats"] are the days to cover; only use their *features*, not their y_ targets (except oracle).
The order is max(0, ceil(S - stock on hand at end of day t)): any shortfall is rounded up to a whole unit.

Usage:
  python platelets/src/inventory.py            # runs baseline policies on the test period
  from inventory import simulate_policy        # plug in a forecast column from your model
"""
from math import ceil
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SIM = ROOT / "data" / "sim"
UNIT_COST, STAT_PENALTY = 550.0, 1200.0


def simulate_policy(feats, policy, start, end, seed=0, warmup_stock=10, usable=None):
    """feats: features_daily.csv as DataFrame (needs y_total_units). Returns (daily log, summary).
    usable(stock, i, ctx) -> units to subtract from the order-up-to level (default: every unit on hand).
    stock is the list of days of shelf life left on each unit tonight (1 = usable tomorrow only)."""
    rng = np.random.default_rng(seed)
    f = feats.reset_index(drop=True)
    idx = f.index[(f.date >= pd.Timestamp(start)) & (f.date <= pd.Timestamp(end))]
    i0, i1 = idx[0], idx[-1]
    stock = list(rng.integers(2, 5, size=warmup_stock))  # remaining life (days) of each unit on hand
    log = []
    for i in range(i0, i1 + 1):
        demand = int(f.y_total_units[i])
        stock.sort()
        issued = min(demand, len(stock))
        stock = stock[issued:]
        short = demand - issued
        stock = [r - 1 for r in stock]
        expired = sum(1 for r in stock if r <= 0)
        stock = [r for r in stock if r > 0]
        on_hand_eod = len(stock)
        # evening order for tomorrow
        order = 0
        if i < i1 and f.date[i + 1].dayofweek != 6:          # no Sunday deliveries
            horizon = 2 if f.date[i + 1].dayofweek == 5 and i + 2 <= i1 else 1
            ctx = {"feats": f, "today": i, "horizon": horizon}
            S = policy(i, ctx)
            have = on_hand_eod if usable is None else usable(stock, i, ctx)
            order = max(0, ceil(S - have))  # round up, as the app and forecast.py do
            stock += list(rng.integers(2, 5, size=order))
        log.append((f.date[i], demand, issued, short, expired, on_hand_eod, order))
    log = pd.DataFrame(log, columns=["date", "demand", "issued", "short", "expired",
                                     "on_hand_eod", "ordered"])
    n_bought = log.ordered.sum()
    summ = {
        "days": len(log),
        "units_demanded": int(log.demand.sum()),
        "units_ordered": int(n_bought),
        "units_expired": int(log.expired.sum()),
        "waste_pct_of_ordered": round(100 * log.expired.sum() / max(n_bought, 1), 2),
        "short_units": int(log.short.sum()),
        "days_with_shortage": int((log.short > 0).sum()),
        "fill_rate_pct": round(100 * log.issued.sum() / log.demand.sum(), 2),
        "avg_on_hand": round(log.on_hand_eod.mean(), 2),
        "cost_waste_usd": round(log.expired.sum() * UNIT_COST),
        "cost_shortage_usd": round(log.short.sum() * STAT_PENALTY),
    }
    summ["cost_total_usd"] = summ["cost_waste_usd"] + summ["cost_shortage_usd"]
    return log, summ


# ---------------- baseline policies ----------------
def fixed_par(level):
    """Same par level every day (doubled for the Saturday delivery that also covers Sunday)."""
    return lambda i, c: level * c["horizon"]


def last_week_same_day(safety=4):
    """What many blood banks do: order to cover what happened on the same weekday last week."""
    y = lambda c, j: c["feats"].y_total_units[j]
    return lambda i, c: sum(y(c, i + k - 6) for k in range(c["horizon"])) + safety * c["horizon"]


def calendar_plus_avg_emergency(train, safety_z=1.3):
    """Booked units for tomorrow (x historical use rate) + average emergency demand by weekday.
    This is the 'no-ML' version of the product: it uses the appointment calendar but not outside signals."""
    use_rate = train.y_sched_total.sum() / train.booked_total.sum()
    em = train.groupby("dow").y_emerg_total.agg(["mean", "std"])
    def pol(i, c):
        rows = c["feats"].iloc[i + 1:i + 1 + c["horizon"]]
        m = sum(use_rate * r.booked_total + em.loc[r.dow, "mean"] for r in rows.itertuples())
        sd = np.sqrt(sum(em.loc[r.dow, "std"] ** 2 for r in rows.itertuples()))
        return m + safety_z * sd
    return pol


def forecast_column(col, sd_col=None, safety_z=1.3, safety_units=None):
    """Order up to a model's forecast for tomorrow, e.g. sched_forecast + emerg_forecast.
    Put your model's forecast for day d in row d of feats[col]."""
    def pol(i, c):
        rows = c["feats"].iloc[i + 1:i + 1 + c["horizon"]]
        sd = np.sqrt(((rows[sd_col] if sd_col else pd.Series(2.5, index=rows.index)) ** 2).sum())
        buf = safety_units * c["horizon"] if safety_units is not None else safety_z * sd
        return rows[col].sum() + buf
    return pol


def oracle(extra=0):
    """Knows tomorrow's exact demand. Lower bound on cost, not achievable."""
    return lambda i, c: c["feats"].y_total_units[i + 1:i + 1 + c["horizon"]].sum() + extra


def frontier(feats, family, params, start="2024-01-01", end="2024-12-31"):
    """Sweep a policy's safety knob. Hospitals pick a point on the waste-vs-shortage curve;
    a better forecast moves the whole curve toward the origin."""
    rows = []
    for p in params:
        _, s = simulate_policy(feats, family(p), start, end)
        rows.append({"param": p, **s})
    return pd.DataFrame(rows)


def main():
    feats = pd.read_csv(SIM / "features_daily.csv", parse_dates=["date"])
    train = feats[feats.split == "train"]
    out = ROOT / "outputs"
    out.mkdir(exist_ok=True)
    families = {
        "fixed_par": (fixed_par, range(12, 31)),
        "last_week_same_day": (last_week_same_day, range(0, 17)),
        "calendar_avg_emergency": (lambda z: calendar_plus_avg_emergency(train, z),
                                   [round(z, 2) for z in np.arange(0, 3.01, 0.25)]),
    }
    allf = []
    for name, (fam, params) in families.items():
        fr = frontier(feats, fam, params)
        fr.insert(0, "policy", name)
        allf.append(fr)
    fr = pd.concat(allf, ignore_index=True)
    fr.to_csv(out / "baseline_frontier_test2024.csv", index=False)
    # headline: cheapest setting per policy that keeps shortage days <= 2% of days
    ok = fr[fr.days_with_shortage <= 0.02 * fr.days]
    best = ok.loc[ok.groupby("policy").units_expired.idxmin()] if len(ok) else ok
    cols = ["policy", "param", "units_ordered", "units_expired", "waste_pct_of_ordered", "short_units",
            "days_with_shortage", "avg_on_hand"]
    print("Least waste with shortages on <=2% of days, test year 2024:")
    print(best[cols].to_string(index=False))
    _, s = simulate_policy(feats, oracle(), "2024-01-01", "2024-12-31")
    print("oracle:", {k: s[k] for k in ["units_ordered", "units_expired", "short_units"]})


if __name__ == "__main__":
    main()
