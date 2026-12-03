"""Build the hospital-year panel used for modelling.

One row = one hospital (CCN) in year t, with
  * features known by the end of year t (hospital history + county/state signals)
  * target: log change in Medicare sepsis discharges (DRG 870-872) from year t to t+1

Output: data/processed/panel.parquet
"""
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CMS = ROOT / "data" / "raw" / "cms"
EXT = ROOT / "data" / "raw" / "ext"
OUT = ROOT / "data" / "processed"
OUT.mkdir(parents=True, exist_ok=True)
YEARS = range(2013, 2025)


# ---------------------------------------------------------------- hospitals
def load_sepsis():
    frames = []
    for y in YEARS:
        s = pd.read_csv(CMS / f"sepsis_drg_{y}.csv", dtype={"Rndrng_Prvdr_CCN": str, "DRG_Cd": str})
        s["year"] = y
        frames.append(s)
    s = pd.concat(frames)
    s["ccn"] = s.Rndrng_Prvdr_CCN.str.zfill(6)
    s["DRG_Cd"] = s.DRG_Cd.str.zfill(3)
    s["pay"] = s.Tot_Dschrgs * s.Avg_Tot_Pymt_Amt
    w = s.pivot_table(index=["ccn", "year"], columns="DRG_Cd", values="Tot_Dschrgs", aggfunc="sum").fillna(0)
    w.columns = [f"sep_drg{c}" for c in w.columns]
    w["sepsis"] = w.sum(axis=1)
    w["sep_avg_pay"] = s.groupby(["ccn", "year"]).pay.sum() / w.sepsis
    return w.reset_index()


def load_provider():
    frames = []
    for y in YEARS:
        p = pd.read_csv(CMS / f"inp_provider_{y}.csv", dtype={"Rndrng_Prvdr_CCN": str, "Rndrng_Prvdr_Zip5": str},
                        encoding="latin1")
        p.columns = [re.sub(r"_V\d", "", c) for c in p.columns]
        p["year"] = y
        frames.append(p)
    p = pd.concat(frames, ignore_index=True)
    p["ccn"] = p.Rndrng_Prvdr_CCN.str.zfill(6)
    p["zip"] = p.Rndrng_Prvdr_Zip5.str.zfill(5)
    p["state"] = p.Rndrng_Prvdr_State_Abrvtn
    p["ruca"] = pd.to_numeric(p.Rndrng_Prvdr_RUCA, errors="coerce")
    n = p.Tot_Benes
    out = pd.DataFrame({
        "ccn": p.ccn, "year": p.year, "zip": p.zip, "state": p.state, "ruca": p.ruca,
        "name": p.Rndrng_Prvdr_Org_Name,
        "tot_dschrg": p.Tot_Dschrgs, "tot_benes": n,
        "avg_los": p.Tot_Days / p.Tot_Dschrgs,
        "bene_avg_age": p.Bene_Avg_Age, "bene_risk": p.Bene_Avg_Risk_Scre,
        "pct_age_lt65": p.Bene_Age_LT_65_Cnt / n, "pct_age_gt84": p.Bene_Age_GT_84_Cnt / n,
        "pct_dual": p.Bene_Dual_Cnt / n, "pct_female": p.Bene_Feml_Cnt / n,
        "pct_black": p.Bene_Race_Black_Cnt / n, "pct_hisp": p.Bene_Race_Hspnc_Cnt / n,
    })
    for c in [c for c in p.columns if c.startswith("Bene_CC_")]:
        out["cc_" + c.replace("Bene_CC_", "").replace("_Pct", "").lower()] = pd.to_numeric(p[c], errors="coerce")
    return out


# ---------------------------------------------------------------- geography
def zip_to_county():
    z = pd.read_csv(EXT / "zcta_county.txt", sep="|", dtype=str, encoding="utf-8-sig")
    z = z.dropna(subset=["GEOID_ZCTA5_20"])
    z["area"] = z.AREALAND_PART.astype(float)
    z = z.sort_values("area").drop_duplicates("GEOID_ZCTA5_20", keep="last")
    return z.set_index("GEOID_ZCTA5_20").GEOID_COUNTY_20


def assign_county(zips):
    m = zip_to_county()
    keys = np.array(sorted(m.index.astype(int)))
    res = {}
    for z in zips.unique():
        if z in m.index:
            res[z] = m[z]
        else:  # PO-box / unique ZIPs: nearest ZCTA number (same 3-digit area almost always)
            i = keys[np.abs(keys - int(z)).argmin()]
            res[z] = m[f"{i:05d}"]
    return zips.map(res)


def norm_name(s):
    s = s.lower()
    s = re.sub(r"\b(county|parish|borough|census area|city and borough|municipality|municipio)\b", "", s)
    return re.sub(r"[^a-z]", "", s)


def county_names():
    svi = pd.read_csv(EXT / "svi_2020.csv", dtype={"FIPS": str}, usecols=["STATE", "COUNTY", "FIPS"])
    svi["FIPS"] = svi.FIPS.str.zfill(5)
    svi["key"] = svi.STATE.str.lower().str.replace(r"[^a-z]", "", regex=True) + "|" + svi.COUNTY.map(norm_name)
    return svi.set_index("key").FIPS


# ---------------------------------------------------------------- signals
def load_geo_variation():
    cols = {
        "BENES_TOTAL_CNT": "cty_benes", "BENES_OM_CNT": "cty_ffs_benes", "MA_PRTCPTN_RATE": "cty_ma_rate",
        "BENE_AVG_AGE": "cty_avg_age", "BENE_DUAL_PCT": "cty_dual_pct", "BENE_AVG_RISK_SCRE": "cty_risk",
        "IP_CVRD_STAYS_PER_1000_BENES": "cty_ip_per1k", "ER_VISITS_PER_1000_BENES": "cty_er_per1k",
        "ACUTE_HOSP_READMSN_PCT": "cty_readmit_pct", "SNF_CVRD_STAYS_PER_1000_BENES": "cty_snf_per1k",
        "HH_EPISODES_PER_1000_BENES": "cty_hh_per1k", "HOSPC_CVRD_STAYS_PER_1000_BENES": "cty_hospice_per1k",
        "BENES_OP_DLYS_PCT": "cty_dialysis_pct", "EM_EVNTS_PER_1000_BENES": "cty_em_per1k",
        "FQHC_RHC_VISITS_PER_1000_BENES": "cty_fqhc_per1k", "AMBLNC_EVNTS_PER_1000_BENES": "cty_ambulance_per1k",
        "TOT_MDCR_STDZD_PYMT_PC": "cty_spend_pc",
        "PQI11_BCTRL_PNA_AGE_GE_75": "cty_pqi_pneumonia_75", "PQI11_BCTRL_PNA_AGE_65_74": "cty_pqi_pneumonia_65",
        "PQI12_UTI_AGE_GE_75": "cty_pqi_uti_75", "PQI12_UTI_AGE_65_74": "cty_pqi_uti_65",
        "PQI08_CHF_AGE_GE_75": "cty_pqi_chf_75", "PQI05_COPD_ASTHMA_AGE_GE_75": "cty_pqi_copd_75",
        "PQI03_DBTS_AGE_GE_75": "cty_pqi_diabetes_75",
    }
    raw = pd.read_csv(CMS / "geo_variation.csv", dtype={"BENE_GEO_CD": str}, low_memory=False)
    raw = raw[raw.BENE_AGE_LVL == "All"]

    def clean(df, keys):
        df = df[["YEAR", "BENE_GEO_CD", *[k for k in keys if k in df.columns]]].rename(columns=cols)
        for c in df.columns[2:]:
            df[c] = pd.to_numeric(df[c].astype(str).str.replace(",", "").str.replace("%", ""), errors="coerce")
        return df.rename(columns={"YEAR": "year"})

    # PQIs (preventable admissions) are only published at state level -> st_ prefix
    pqi = [c for c in cols if c.startswith("PQI")]
    g = clean(raw[raw.BENE_GEO_LVL == "County"], [c for c in cols if c not in pqi])
    g["fips"] = g.pop("BENE_GEO_CD").str.zfill(5)
    s = clean(raw[raw.BENE_GEO_LVL == "State"], pqi)
    fips2st = {v: k for k, v in STATE_FIPS.items()}
    s["state"] = s.pop("BENE_GEO_CD").str.zfill(2).map(fips2st)
    s.columns = [c.replace("cty_", "st_") for c in s.columns]
    return g, s


def load_aqi():
    names = county_names()
    frames = []
    for y in YEARS:
        a = pd.read_csv(EXT / f"aqi_{y}.csv")
        a["key"] = a.State.str.lower().str.replace(r"[^a-z]", "", regex=True) + "|" + a.County.map(norm_name)
        a["fips"] = a.key.map(names)
        frames.append(pd.DataFrame({
            "fips": a.fips, "year": y, "aqi_median": a["Median AQI"], "aqi_p90": a["90th Percentile AQI"],
            "aqi_bad_days": (a["Unhealthy for Sensitive Groups Days"] + a["Unhealthy Days"]
                             + a["Very Unhealthy Days"] + a["Hazardous Days"]) / a["Days with AQI"],
            "aqi_pm25_share": a["Days PM2.5"] / a["Days with AQI"],
        }).dropna(subset=["fips"]))
    return pd.concat(frames).groupby(["fips", "year"]).mean().reset_index()


NCDC_STATES = ("AL AZ AR CA CO CT DE FL GA ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND "
               "OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY").split()
STATE_FIPS = {"AL": "01", "AK": "02", "AZ": "04", "AR": "05", "CA": "06", "CO": "08", "CT": "09", "DE": "10",
              "DC": "11", "FL": "12", "GA": "13", "HI": "15", "ID": "16", "IL": "17", "IN": "18", "IA": "19",
              "KS": "20", "KY": "21", "LA": "22", "ME": "23", "MD": "24", "MA": "25", "MI": "26", "MN": "27",
              "MS": "28", "MO": "29", "MT": "30", "NE": "31", "NV": "32", "NH": "33", "NJ": "34", "NM": "35",
              "NY": "36", "NC": "37", "ND": "38", "OH": "39", "OK": "40", "OR": "41", "PA": "42", "RI": "44",
              "SC": "45", "SD": "46", "TN": "47", "TX": "48", "UT": "49", "VT": "50", "VA": "51", "WA": "53",
              "WV": "54", "WI": "55", "WY": "56"}


def load_climate():
    ncdc = {f"{i + 1:02d}": STATE_FIPS[s] for i, s in enumerate(NCDC_STATES)}
    ncdc["50"] = "02"
    out = None
    for var, label in [("tmpccy", "temp"), ("pcpncy", "precip"), ("pdsicy", "pdsi")]:
        rows = []
        for line in open(EXT / f"climdiv_{var}.txt"):
            code, *vals = line.split()
            st, cty, yr = code[:2], code[2:5], int(code[7:11])
            if yr < 2010 or st not in ncdc:
                continue
            v = np.array(vals, dtype=float)
            v[v <= -99] = np.nan
            rows.append((ncdc[st] + cty, yr, *v))
        d = pd.DataFrame(rows, columns=["fips", "year", *range(1, 13)])
        d = d.sort_values(["fips", "year"])
        m = d[list(range(1, 13))]
        f = pd.DataFrame({"fips": d.fips, "year": d.year, f"{label}_annual": m.mean(axis=1)})
        if label == "temp":
            # winter (Dec of t + nothing from t+1: only Dec is known at end of t) and summer extremes
            f["temp_dec"] = d[12]
            f["temp_jul"] = d[7]
            normal = f.groupby("fips").temp_annual.transform("mean")
            f["temp_anom"] = f.temp_annual - normal
        if label == "precip":
            f["precip_anom"] = f.precip_annual / f.groupby("fips").precip_annual.transform("mean") - 1
        if label == "pdsi":
            f["pdsi_dec"] = d[12]
        out = f if out is None else out.merge(f, on=["fips", "year"], how="outer")
    return out


def load_ers():
    e = pd.read_csv(EXT / "ers_unemployment.csv", encoding="latin1", dtype={"FIPS_Code": str})
    e["fips"] = e.FIPS_Code.str.zfill(5)
    e = e[e.Attribute.str.match(r"Unemployment_rate_\d{4}")]
    e["year"] = e.Attribute.str[-4:].astype(int)
    e["var"] = "unemp_rate"
    w = e.pivot_table(index=["fips", "year"], columns="var", values="Value", aggfunc="first").reset_index()
    w = w.sort_values(["fips", "year"])
    w["unemp_change"] = w.groupby("fips").unemp_rate.diff()
    return w


def load_svi():
    keep = ["RPL_THEMES", "RPL_THEME1", "RPL_THEME2", "RPL_THEME3", "RPL_THEME4", "EP_NOVEH",
            "EP_CROWD", "EP_GROUPQ", "EP_DISABL", "EP_NOHSDP", "EP_UNINSUR", "EP_AGE65", "EP_LIMENG", "EP_MOBILE"]
    frames = []
    for y in [2014, 2016, 2018, 2020, 2022]:
        s = pd.read_csv(EXT / f"svi_{y}.csv", dtype={"FIPS": str})
        s = s[["FIPS", *[c for c in keep if c in s.columns]]].copy()
        s = s.replace(-999, np.nan)
        s["fips"] = s.pop("FIPS").str.zfill(5)
        s["svi_release"] = y
        frames.append(s)
    s = pd.concat(frames)
    s.columns = [c if c in ("fips", "svi_release") else "svi_" + c.lower() for c in s.columns]
    # as-of join: feature year t uses the latest release <= t (releases describe ACS 5yr ending that year)
    rows = []
    for y in YEARS:
        rel = max(r for r in [2014, 2016, 2018, 2020, 2022] if r <= max(y, 2014))
        rows.append(s[s.svi_release == rel].assign(year=y))
    return pd.concat(rows).drop(columns="svi_release")


def load_flu():
    f = pd.DataFrame(json.loads((EXT / "fluview_states.json").read_text()))
    f["yr"] = f.epiweek // 100
    f["wk"] = f.epiweek % 100
    f["state"] = f.region.str.upper()
    f["ili"] = f.wili.fillna(f.ili)
    # early season (wk 40+) of year t is known at the end of year t: leading signal for t+1 winter
    early = f[f.wk >= 40].groupby(["state", "yr"]).ili.agg(flu_early_mean="mean", flu_early_last="last")
    # winter/spring part of season that ended in year t
    late = f[f.wk <= 20].groupby(["state", "yr"]).ili.agg(flu_season_mean="mean", flu_season_peak="max")
    out = early.join(late, how="outer").reset_index().rename(columns={"yr": "year"})
    out["flu_early_vs_norm"] = out.flu_early_mean / out.groupby("state").flu_early_mean.transform("median")
    return out


# ---------------------------------------------------------------- assemble
def main():
    sep = load_sepsis()
    prov = load_provider()
    h = prov.merge(sep, on=["ccn", "year"], how="left")
    for c in [c for c in h.columns if c.startswith("sep_drg")] + ["sepsis"]:
        h[c] = h[c].fillna(0)
    h["fips"] = assign_county(h.zip)

    # hospital history features (all known at end of year t)
    h = h.sort_values(["ccn", "year"])
    g = h.groupby("ccn")
    h["sep_share"] = h.sepsis / h.tot_dschrg
    h["sep_mcc_frac"] = h.get("sep_drg871", 0) / h.sepsis.replace(0, np.nan)
    h["log_sepsis"] = np.log1p(h.sepsis)
    h["log_tot"] = np.log1p(h.tot_dschrg)
    h["prev_year_gap"] = h.year - g.year.shift(1)
    h["d_log_sepsis"] = h.log_sepsis - g.log_sepsis.shift(1)
    h["d_log_sepsis_2"] = g.log_sepsis.shift(1) - g.log_sepsis.shift(2)
    h["d_log_tot"] = h.log_tot - g.log_tot.shift(1)
    h["d_sep_share"] = h.sep_share - g.sep_share.shift(1)
    h["d_mcc_frac"] = h.sep_mcc_frac - g.sep_mcc_frac.shift(1)
    h["d_risk"] = h.bene_risk - g.bene_risk.shift(1)
    h["d_pct_dual"] = h.pct_dual - g.pct_dual.shift(1)
    h.loc[h.prev_year_gap != 1, ["d_log_sepsis", "d_log_tot", "d_sep_share", "d_mcc_frac", "d_risk", "d_pct_dual"]] = np.nan
    h["years_observed"] = g.cumcount() + 1

    # local market structure (provider network): hospitals and sepsis volume in the same county / state
    cty = h.groupby(["fips", "year"]).agg(cty_n_hosp=("ccn", "nunique"), cty_sepsis=("sepsis", "sum"),
                                          cty_dschrg=("tot_dschrg", "sum")).reset_index()
    cty = cty.sort_values(["fips", "year"])
    cty["cty_d_n_hosp"] = cty.groupby("fips").cty_n_hosp.diff()
    cty["cty_d_log_sepsis"] = np.log1p(cty.cty_sepsis) - np.log1p(cty.groupby("fips").cty_sepsis.shift(1))
    h = h.merge(cty, on=["fips", "year"], how="left")
    h["mkt_share_sepsis"] = h.sepsis / h.cty_sepsis.replace(0, np.nan)
    st = h.groupby(["state", "year"]).agg(st_sepsis=("sepsis", "sum"), st_dschrg=("tot_dschrg", "sum")).reset_index()
    st = st.sort_values(["state", "year"])
    st["st_d_log_sepsis"] = np.log(st.st_sepsis) - np.log(st.groupby("state").st_sepsis.shift(1))
    st["st_sep_share"] = st.st_sepsis / st.st_dschrg
    h = h.merge(st[["state", "year", "st_d_log_sepsis", "st_sep_share"]], on=["state", "year"], how="left")
    h["sep_share_vs_state"] = h.sep_share - h.st_sep_share

    # external signals (county, joined on the hospital's county; state for flu)
    gv, gst = load_geo_variation()
    gv = gv.sort_values(["fips", "year"])
    for c in ["cty_ma_rate", "cty_er_per1k", "cty_ip_per1k"]:
        gv["d_" + c] = gv.groupby("fips")[c].diff()
    gst = gst.sort_values(["state", "year"])
    for c in ["st_pqi_pneumonia_75", "st_pqi_uti_75"]:
        gst["d_" + c] = gst.groupby("state")[c].diff()
    h = h.merge(gst, on=["state", "year"], how="left")
    gv["d_log_cty_ffs_benes"] = np.log(gv.cty_ffs_benes) - np.log(gv.groupby("fips").cty_ffs_benes.shift(1))
    h = h.merge(gv, on=["fips", "year"], how="left")
    h = h.merge(load_aqi(), on=["fips", "year"], how="left")
    h = h.merge(load_climate(), on=["fips", "year"], how="left")
    h = h.merge(load_ers(), on=["fips", "year"], how="left")
    h = h.merge(load_svi(), on=["fips", "year"], how="left")
    h = h.merge(load_flu(), on=["state", "year"], how="left")

    # target: next year's sepsis discharges for the same hospital
    nxt = h[["ccn", "year", "sepsis", "tot_dschrg"]].copy()
    nxt["year"] -= 1
    nxt = nxt.rename(columns={"sepsis": "sepsis_next", "tot_dschrg": "tot_dschrg_next"})
    h = h.merge(nxt, on=["ccn", "year"], how="left")
    h["target_year"] = h.year + 1
    h["y"] = np.log1p(h.sepsis_next) - h.log_sepsis

    h.to_parquet(OUT / "panel.parquet", index=False)
    print(h.shape)
    print(h.groupby("year").agg(hosp=("ccn", "size"), sepsis=("sepsis", "sum"), has_target=("y", "count")))
    miss = h.isna().mean().sort_values(ascending=False)
    print("most-missing columns:\n", miss.head(25).round(2).to_string())


if __name__ == "__main__":
    main()
