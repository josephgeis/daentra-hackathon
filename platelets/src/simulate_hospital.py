"""Simulated daily platelet demand for one hospital, driven by REAL public signals.

THE HOSPITAL IS SIMULATED. Real hospital transfusion logs are not public. What is real:
  * Weather: Open-Meteo historical archive, Salt Lake City, daily (data/external/weather_slc_daily.csv)
  * Flu activity: CDC ILINet via CMU Delphi FluView, Utah weighted ILI %, weekly
    (data/external/flu_ili_utah_weekly.csv)
  * Calendar: US federal holidays + Utah Pioneer Day (Jul 24)
  * Volume and mix calibration: 2021 National Blood Collection and Utilization Survey (NBCUS),
    Free et al., Transfusion 2023, PMC10543447 (platelets transfused by location; ~14% of
    distributed platelets are not transfused).

Hospital: a ~400-bed tertiary/trauma center averaging ~10 apheresis platelet units per day.
Mix by NBCUS 2021 location shares: inpatient medicine (incl. heme/onc) 42%, critical care 21%,
outpatient 17%, surgery 15%, emergency department 5%.

Demand has two parts:
  SCHEDULED  - booked days ahead on a transfusion calendar (outpatient onc infusion, planned
               inpatient heme/onc transfusions, elective surgery crossmatch). Booked != used: some
               cancel, some patients' morning count is high enough to skip, surgery often doesn't
               use the crossmatched units.
  EMERGENCY  - unscheduled ICU/sepsis, unscheduled medicine, trauma/ED, emergency surgery/OB,
               and rare massive-transfusion events. Driven by flu, weather, weekends/holidays,
               a hidden autocorrelated census process, and noise.

Outputs (data/sim/):
  appointments.csv   one row per booked scheduled transfusion (booking date, appointment date,
                     type, units booked, units actually transfused)
  daily_demand.csv   ground truth by day and category
  features_daily.csv model-ready table: things knowable the evening before day t, plus targets

Run:  python platelets/src/simulate_hospital.py   (seeded, reproducible)
"""
from pathlib import Path

import numpy as np
import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar

ROOT = Path(__file__).resolve().parents[1]
EXT, OUT = ROOT / "data" / "external", ROOT / "data" / "sim"
START, END = "2016-01-01", "2024-12-31"
SEED = 20261203


def load_signals():
    days = pd.DataFrame({"date": pd.date_range(START, END, freq="D")})
    w = pd.read_csv(EXT / "weather_slc_daily.csv", parse_dates=["date"])
    days = days.merge(w, on="date", how="left")

    flu = pd.read_csv(EXT / "flu_ili_utah_weekly.csv")
    # epiweek YYYYWW -> Sunday start date (MMWR weeks start Sunday)
    def ew_start(ew):
        y, wk = divmod(int(ew), 100)
        jan4 = pd.Timestamp(y, 1, 4)
        wk1 = jan4 - pd.Timedelta(days=(jan4.dayofweek + 1) % 7)
        return wk1 + pd.Timedelta(weeks=wk - 1)
    flu["week_start"] = flu.epiweek.map(ew_start)
    daily_flu = (flu.set_index("week_start").wili.reindex(days.date, method="ffill")
                 .reset_index(drop=True))
    days["wili_true"] = daily_flu.values          # same-week truth (drives simulation)
    # What a hospital actually knows: ILINet is published ~1 week after the week ends.
    days["wili_reported"] = (flu.set_index("week_start").wili.shift(1)
                             .reindex(days.date, method="ffill").values)
    days["wili_reported_chg"] = (flu.set_index("week_start").wili.diff().shift(1)
                                 .reindex(days.date, method="ffill").values)

    hol = USFederalHolidayCalendar().holidays(START, END)
    pioneer = pd.to_datetime([f"{y}-07-24" for y in range(2016, 2025)])
    hol = hol.union(pioneer)
    days["is_holiday"] = days.date.isin(hol).astype(int)
    days["dow"] = days.date.dt.dayofweek
    days["is_weekend"] = (days.dow >= 5).astype(int)
    # long weekends: Sat/Sun/Mon adjacent to a holiday
    near = set()
    for h in hol:
        for k in range(-3, 4):
            near.add(h + pd.Timedelta(days=k))
    days["holiday_window"] = days.date.isin(near).astype(int)
    days["summer_trauma_season"] = days.date.dt.month.isin([5, 6, 7, 8, 9]).astype(int)
    return days


def covid_factor(date, kind):
    """Elective care collapsed Mar-May 2020 and recovered through 2020."""
    t = (date - pd.Timestamp("2020-03-15")).days
    if t < 0 or t > 240:
        return 1.0
    floor = {"elective": 0.35, "outpatient": 0.70, "trauma": 0.85, "medicine": 0.95}[kind]
    if t < 60:
        return floor
    return floor + (1 - floor) * (t - 60) / 180


# Effect sizes for emergency demand (log-scale multipliers). Defaults are the original hand-picked values;
# calibrate_real.py estimates real ones and sensitivity.py sweeps them. Pass overrides as simulate(..., fx={...}).
DEFAULT_EFFECTS = {
    "flu_icu": 0.17, "flu_med": 0.10, "decjan_icu": 0.05,
    "tr_weekend": 0.30, "tr_holiday_summer": 0.25, "tr_heat": 0.35, "tr_snow": 0.12, "tr_summer": 0.15,
    "mtp_weekend": 0.5, "mtp_summer": 0.3, "mtp_heat": 0.3,
    "census_phi": 0.93, "census_sd": 0.07,
    "nb_size_medical": 8.0, "nb_size_trauma": 3.0, "nb_size_surgery": 4.0,
    # scheduled side: share of booked units actually transfused (if not cancelled), and cancellation rates
    "p_used_outpatient_onc": 0.70, "p_used_inpatient_hemonc": 0.82, "p_used_elective_surgery": 0.42,
    "cancel_outpatient_onc": 0.07, "cancel_inpatient_hemonc": 0.07, "cancel_elective_surgery": 0.07,
}


def simulate(days, rng, fx=None):
    fx = {**DEFAULT_EFFECTS, **(fx or {})}
    n = len(days)
    years = (days.date - pd.Timestamp(START)).dt.days / 365.25
    growth = 1.02 ** years.values                           # 2%/yr hospital growth
    wd = days.dow.values
    hol = days.is_holiday.values

    # ---------------- scheduled: book appointments ----------------
    # type: (mean booked/day on a full weekday, weekend factor, units/booking choices, p_used, lead days range)
    types = {
        "outpatient_onc":   (2.6, 0.05, ([1], [1.0]),        fx["p_used_outpatient_onc"], (1, 7)),
        "inpatient_hemonc": (3.0, 0.75, ([1, 2], [0.85, 0.15]), fx["p_used_inpatient_hemonc"], (1, 4)),
        "elective_surgery": (1.4, 0.00, ([1, 2], [0.5, 0.5]),  fx["p_used_elective_surgery"], (3, 21)),
    }
    kind = {"outpatient_onc": "outpatient", "inpatient_hemonc": "medicine",
            "elective_surgery": "elective"}
    rows = []
    for i in range(n):
        d = days.date.iloc[i]
        for typ, (lam, wkend, (u, p), p_used, (lo, hi)) in types.items():
            f = growth[i] * covid_factor(d, kind[typ])
            f *= wkend if wd[i] >= 5 else 1.0
            if hol[i]:
                f *= 0.15 if typ != "inpatient_hemonc" else 0.8
            f *= 1.0 + 0.04 * np.sin(2 * np.pi * (d.dayofyear - 30) / 365.25)  # mild seasonality
            k = rng.poisson(lam * f)
            for _ in range(k):
                units = rng.choice(u, p=p)
                lead = rng.integers(lo, hi + 1)
                cancelled = rng.random() < fx[f"cancel_{typ}"]
                if cancelled:
                    used = 0
                elif typ == "elective_surgery":
                    used = units if rng.random() < p_used else 0
                else:
                    used = rng.binomial(units, p_used)
                rows.append((d - pd.Timedelta(days=int(lead)), d, typ, units, int(used), int(cancelled)))
    appts = pd.DataFrame(rows, columns=["booked_on", "appt_date", "type", "units_booked",
                                        "units_transfused", "cancelled"])

    # ---------------- emergency ----------------
    flu_z = (days.wili_true.values - 2.0) / 1.5
    tmax = days.tmax_c.values
    snow = days.snow_cm.fillna(0).values
    heat = np.clip(tmax - 27, 0, None) / 8
    weekend_or_hol = np.maximum(days.is_weekend.values, hol)

    # hidden census/acuity process: AR(1) on log scale (gives in-hospital momentum)
    census = np.zeros(n)
    for i in range(1, n):
        census[i] = fx["census_phi"] * census[i - 1] + rng.normal(0, fx["census_sd"])

    def nb(mu, disp=None):
        disp = fx["nb_size_medical"] if disp is None else disp
        # negative binomial with mean mu, size disp
        return rng.poisson(rng.gamma(disp, mu / disp))

    cov_med = np.array([covid_factor(d, "medicine") for d in days.date])
    cov_tr = np.array([covid_factor(d, "trauma") for d in days.date])
    cov_el = np.array([covid_factor(d, "elective") for d in days.date])
    dec_jan = days.date.dt.month.isin([12, 1, 2]).values

    mu_icu = 2.1 * growth * np.exp(fx["flu_icu"] * flu_z + census + fx["decjan_icu"] * dec_jan) * cov_med
    mu_med = 1.7 * growth * np.exp(fx["flu_med"] * flu_z + 0.8 * census) * cov_med * np.where(wd >= 5, 0.85, 1.0)
    mu_trauma = (0.6 * growth * cov_tr
                 * np.exp(fx["tr_weekend"] * weekend_or_hol
                          + fx["tr_holiday_summer"] * days.holiday_window.values * days.summer_trauma_season.values
                          + fx["tr_heat"] * heat + fx["tr_snow"] * np.minimum(snow, 15) / 5
                          + fx["tr_summer"] * days.summer_trauma_season.values))
    mu_emsurg = 0.5 * growth * cov_el * np.exp(0.5 * census) * np.where(wd >= 5, 0.7, 1.0)

    icu = np.array([nb(m) for m in mu_icu])
    med = np.array([nb(m) for m in mu_med])
    trauma = np.array([nb(m, fx["nb_size_trauma"]) for m in mu_trauma])
    emsurg = np.array([nb(m, fx["nb_size_surgery"]) for m in mu_emsurg])
    # massive transfusion protocol activations: rare, heavy
    p_mtp = 0.022 * growth * np.exp(fx["mtp_weekend"] * weekend_or_hol + fx["mtp_summer"] * days.summer_trauma_season.values
                                   + fx["mtp_heat"] * heat)
    mtp_events = rng.poisson(p_mtp)
    mtp = np.array([rng.integers(3, 11, size=k).sum() if k else 0 for k in mtp_events])

    demand = days[["date"]].copy()
    sched_used = (appts.groupby(["appt_date", "type"]).units_transfused.sum().unstack(fill_value=0)
                  .reindex(days.date, fill_value=0))
    for t in types:
        demand[f"sched_{t}"] = sched_used[t].values
    demand["sched_total"] = sched_used.sum(axis=1).values
    demand["emerg_icu_sepsis"] = icu
    demand["emerg_medicine"] = med
    demand["emerg_trauma_ed"] = trauma
    demand["emerg_surgery_ob"] = emsurg
    demand["emerg_mtp"] = mtp
    demand["mtp_activations"] = mtp_events
    demand["emerg_total"] = icu + med + trauma + emsurg + mtp
    demand["total_units"] = demand.sched_total + demand.emerg_total
    demand["hidden_census_index"] = census.round(4)   # ground truth only, NOT a model feature
    return appts, demand


def build_features(days, appts, demand):
    """Everything here is knowable by ~6 PM the evening before `date` (when tomorrow's order goes in)."""
    f = days[["date", "dow", "is_weekend", "is_holiday", "holiday_window", "summer_trauma_season",
              "tmax_c", "tmin_c", "precip_mm", "snow_cm", "wili_reported", "wili_reported_chg"]].copy()
    f["month"] = f.date.dt.month
    f["dayofyear"] = f.date.dt.dayofyear
    # weather for `date` stands in for the next-day weather forecast (1-day forecasts are accurate)
    # scheduled: what's on the calendar for `date` as of the evening before
    a = appts[appts.booked_on < appts.appt_date]
    booked = a.groupby(["appt_date", "type"]).units_booked.sum().unstack(fill_value=0)
    booked = booked.reindex(f.date, fill_value=0)
    for t in booked.columns:
        f[f"booked_{t}"] = booked[t].values
    f["booked_total"] = booked.sum(axis=1).values
    # booked two days out (useful for a 2-day order horizon)
    f["booked_total_next_day"] = np.append(booked.sum(axis=1).values[1:], np.nan)
    # in-hospital history (lagged: only days up to date-1 are known)
    em = demand.set_index("date").emerg_total
    tot = demand.set_index("date").total_units
    f["emerg_lag1"] = em.shift(1).values
    f["emerg_lag7"] = em.shift(7).values
    f["emerg_ma7"] = em.shift(1).rolling(7).mean().values
    f["emerg_ma28"] = em.shift(1).rolling(28).mean().values
    f["total_lag7"] = tot.shift(7).values
    # targets
    f["y_sched_total"] = demand.sched_total.values
    f["y_emerg_total"] = demand.emerg_total.values
    f["y_total_units"] = demand.total_units.values
    yr = f.date.dt.year
    f["split"] = np.where(yr <= 2022, "train", np.where(yr == 2023, "val", "test"))
    return f


def main():
    rng = np.random.default_rng(SEED)
    OUT.mkdir(parents=True, exist_ok=True)
    days = load_signals()
    appts, demand = simulate(days, rng)
    feats = build_features(days, appts, demand)
    appts.to_csv(OUT / "appointments.csv", index=False)
    demand.to_csv(OUT / "daily_demand.csv", index=False)
    feats.to_csv(OUT / "features_daily.csv", index=False)
    print(f"{len(appts):,} appointments, {len(demand):,} days")
    print(demand[["sched_total", "emerg_total", "total_units"]].describe().round(2))


if __name__ == "__main__":
    main()
