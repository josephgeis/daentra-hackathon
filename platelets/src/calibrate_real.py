"""Estimate the simulator's effect sizes from REAL data, instead of choosing them by hand.

1. Trauma (emergency trauma/ED + massive transfusion terms)
   Real data: NHTSA FARS fatal crashes, 8 Mountain West states, 2016-2023, matched to daily weather in each
   state's largest metro. Poisson regression with the simulator's exact terms (weekend/holiday, holiday window x
   summer, heat above 27C, snow, summer) + state and year fixed effects.
   Caveat: fatal crashes are a proxy for severe trauma. Falls and assaults are not included.

2. Flu (ICU/sepsis and medicine terms) + census persistence
   Real data: HHS Protect daily Utah hospital capacity (Aug 2020 - Apr 2024): non-COVID adult ICU patients and
   non-COVID inpatients, vs Utah ILINet flu activity using the simulator's flu_z = (wILI - 2) / 1.5.
   Controls: COVID patients (crowd-out), day of week, linear trend. Two versions: without month effects (flu
   gets credit for winter seasonality) and with month effects (flu identified only from season-to-season
   differences). The "real" scenario uses the first; the two agree to within a few percentage points.
   Caveat: assumes platelet use per patient is constant, so platelet demand scales with patient census.
   Statewide census is smoother than one hospital's, so the census-noise estimate is a lower bound.

Output: outputs/real_effects.csv (table) and outputs/real_effects.json (simulator parameters)
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar

sys.path.insert(0, str(Path(__file__).parent))
import simulate_hospital as S  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
REAL, OUT = ROOT / "data" / "real", ROOT / "outputs"
STATE_ABBR = {49: "UT", 8: "CO", 16: "ID", 32: "NV", 4: "AZ", 35: "NM", 56: "WY", 30: "MT"}


def glm(X, y, family="poisson", iters=50):
    """Poisson GLM (log link) by IRLS, or OLS. Returns coefficients and standard errors."""
    X = np.asarray(X, float)
    y = np.asarray(y, float)
    if family == "ols":
        b, *_ = np.linalg.lstsq(X, y, rcond=None)
        r = y - X @ b
        s2 = r @ r / (len(y) - X.shape[1])
        return b, np.sqrt(np.diag(s2 * np.linalg.pinv(X.T @ X))), r
    b = np.zeros(X.shape[1])
    b[0] = np.log(y.mean())
    for _ in range(iters):
        mu = np.exp(X @ b)
        z = X @ b + (y - mu) / mu
        W = mu
        b_new = np.linalg.solve(X.T @ (W[:, None] * X), X.T @ (W * z))
        if np.max(np.abs(b_new - b)) < 1e-9:
            b = b_new
            break
        b = b_new
    mu = np.exp(X @ b)
    disp = np.sum((y - mu) ** 2 / mu) / (len(y) - X.shape[1])  # quasi-Poisson: inflate SEs for overdispersion
    cov = np.linalg.inv(X.T @ (mu[:, None] * X)) * max(disp, 1.0)
    return b, np.sqrt(np.diag(cov)), y - mu


def design(df, cols, fe=()):
    X = [np.ones(len(df))] + [df[c].values for c in cols]
    names = ["const"] + list(cols)
    for f in fe:
        d = pd.get_dummies(df[f], prefix=f, drop_first=True, dtype=float)
        X += [d[c].values for c in d.columns]
        names += list(d.columns)
    return np.column_stack(X), names


def trauma():
    fars = pd.read_csv(REAL / "fars_crashes_mtnwest.csv")
    fars = fars[(fars.MONTH <= 12) & (fars.DAY <= 31)]
    fars["date"] = pd.to_datetime(dict(year=fars.YEAR, month=fars.MONTH, day=fars.DAY), errors="coerce")
    counts = fars.dropna(subset=["date"]).groupby(["STATE", "date"]).size()
    hol = USFederalHolidayCalendar().holidays("2016-01-01", "2023-12-31")
    rows = []
    for fips, st in STATE_ABBR.items():
        w = pd.read_csv(REAL / f"weather_{st}.csv", parse_dates=["date"])
        w = w[(w.date >= "2016-01-01") & (w.date <= "2023-12-31")].copy()
        w["state"] = st
        w["crashes"] = counts.get(fips, pd.Series(dtype=float)).reindex(w.date).fillna(0).values
        h = hol.union(pd.to_datetime([f"{y}-07-24" for y in range(2016, 2024)])) if st == "UT" else hol
        near = {d + pd.Timedelta(days=k) for d in h for k in range(-3, 4)}
        w["is_holiday"] = w.date.isin(h).astype(int)
        w["weekend_or_hol"] = np.maximum((w.date.dt.dayofweek >= 5).astype(int), w.is_holiday)
        w["summer"] = w.date.dt.month.isin([5, 6, 7, 8, 9]).astype(int)
        w["holwin_x_summer"] = w.date.isin(near).astype(int) * w.summer
        w["heat"] = np.clip(w.tmax_c - 27, 0, None) / 8
        w["snow"] = np.minimum(w.snow_cm.fillna(0), 15) / 5
        w["year"] = w.date.dt.year
        rows.append(w)
    d = pd.concat(rows)
    terms = ["weekend_or_hol", "holwin_x_summer", "heat", "snow", "summer"]
    X, names = design(d, terms, fe=["state", "year"])
    b, se, _ = glm(X, d.crashes)
    est = {n: (b[i], se[i]) for i, n in enumerate(names) if n in terms}
    print(f"FARS: {int(d.crashes.sum()):,} fatal crashes, {len(d):,} state-days")
    return est, d


def flu():
    h = pd.read_csv(REAL / "hhs_capacity_ut.csv", parse_dates=["date"])
    h = h[(h.date >= "2020-08-01")].sort_values("date").copy()
    h["icu_noncovid"] = h.staffed_adult_icu_bed_occupancy - h.staffed_icu_adult_patients_confirmed_and_suspected_covid
    h["ip_noncovid"] = h.inpatient_beds_used - h.inpatient_beds_used_covid
    days = S.load_signals()[["date", "wili_true"]]
    h = h.merge(days, on="date", how="inner")
    h["flu_z"] = (h.wili_true - 2.0) / 1.5
    h["log_covid_icu"] = np.log1p(h.staffed_icu_adult_patients_confirmed_and_suspected_covid)
    h["log_covid_ip"] = np.log1p(h.inpatient_beds_used_covid)
    h["trend"] = (h.date - h.date.min()).dt.days / 365.25
    h["dow"] = h.date.dt.dayofweek
    h["month"] = h.date.dt.month
    h["dec_jan"] = h.month.isin([12, 1, 2]).astype(int)
    h = h.dropna(subset=["icu_noncovid", "ip_noncovid", "flu_z"])
    h = h[(h.icu_noncovid > 0) & (h.ip_noncovid > 0)]
    out = {}
    for target, covid in [("icu_noncovid", "log_covid_icu"), ("ip_noncovid", "log_covid_ip")]:
        y = np.log(h[target].values)
        for label, fe in [("no_month", ["dow"]), ("month_fe", ["dow", "month"])]:
            cols = ["flu_z", covid, "trend"] + (["dec_jan"] if label == "no_month" else [])
            X, names = design(h, cols, fe=fe)
            b, se, r = glm(X, y, "ols")
            out[(target, label)] = (b[names.index("flu_z")], se[names.index("flu_z")])
            if target == "ip_noncovid" and label == "month_fe":
                # census persistence: AR(1) on the residual log census
                phi = np.corrcoef(r[1:], r[:-1])[0, 1]
                innov = np.std(r[1:] - phi * r[:-1])
                out["census"] = (phi, innov)
    print(f"HHS Utah: {len(h)} days {h.date.min().date()} to {h.date.max().date()}")
    return out


def main():
    OUT.mkdir(exist_ok=True)
    tr, _ = trauma()
    fl = flu()
    D = S.DEFAULT_EFFECTS
    rows = []
    mapping = [  # simulator parameter, real estimate source
        ("tr_weekend", tr["weekend_or_hol"], "FARS crashes, weekend/holiday"),
        ("tr_holiday_summer", tr["holwin_x_summer"], "FARS crashes, holiday window x summer"),
        ("tr_heat", tr["heat"], "FARS crashes, per 8C above 27C"),
        ("tr_snow", tr["snow"], "FARS crashes, per 5 cm snow"),
        ("tr_summer", tr["summer"], "FARS crashes, May-Sep"),
        ("flu_icu", fl[("icu_noncovid", "no_month")], "HHS UT non-COVID ICU census per flu_z (no month controls)"),
        ("flu_med", fl[("ip_noncovid", "no_month")], "HHS UT non-COVID inpatients per flu_z (no month controls)"),
    ]
    for p, (b, se), src in mapping:
        rows.append({"parameter": p, "simulator_default": D[p], "real_estimate": round(b, 3),
                     "ci_low": round(b - 1.96 * se, 3), "ci_high": round(b + 1.96 * se, 3), "source": src})
    for tgt, p in [("icu_noncovid", "flu_icu"), ("ip_noncovid", "flu_med")]:
        b, se = fl[(tgt, "month_fe")]
        rows.append({"parameter": p + " (with month controls)", "simulator_default": D[p], "real_estimate": round(b, 3),
                     "ci_low": round(b - 1.96 * se, 3), "ci_high": round(b + 1.96 * se, 3),
                     "source": "same, flu identified only from season-to-season differences"})
    phi, innov = fl["census"]
    rows.append({"parameter": "census_phi", "simulator_default": D["census_phi"], "real_estimate": round(phi, 3),
                 "source": "HHS UT statewide non-COVID inpatient census, AR(1) of residual"})
    rows.append({"parameter": "census_sd", "simulator_default": D["census_sd"], "real_estimate": round(innov, 4),
                 "source": "same; statewide is smoother than one hospital -> lower bound"})
    t = pd.DataFrame(rows)
    t.to_csv(OUT / "real_effects.csv", index=False)
    pd.set_option("display.width", 220)
    print(t.to_string(index=False))

    # Simulator parameters for the "real data" scenario. Negative point estimates whose CI includes 0 are
    # set to 0 (no evidence of an effect). MTP terms follow the trauma terms. Census process kept at
    # simulator default because the statewide estimate understates single-hospital noise.
    real = {}
    for p, (b, se), _ in mapping:
        real[p] = float(max(b, 0.0)) if b - 1.96 * se < 0 < b + 1.96 * se and b < 0 else float(b)
    real["mtp_weekend"], real["mtp_summer"], real["mtp_heat"] = real["tr_weekend"], real["tr_summer"], real["tr_heat"]
    hi = {p: float(b + 1.96 * se) for p, (b, se), _ in mapping}
    hi["mtp_weekend"], hi["mtp_summer"], hi["mtp_heat"] = hi["tr_weekend"], hi["tr_summer"], hi["tr_heat"]
    (OUT / "real_effects.json").write_text(json.dumps({"real": real, "real_upper_ci": hi}, indent=2))


if __name__ == "__main__":
    main()
