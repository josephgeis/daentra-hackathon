"""Download REAL data used to estimate the simulator's effect sizes (instead of picking them by hand).

Outputs (platelets/data/real/):
  fars_crashes_mtnwest.csv   one row per fatal crash, 2016-2023, Mountain West states (NHTSA FARS)
  weather_{state}.csv        daily weather for each state's largest metro (Open-Meteo archive)
  hhs_capacity_ut.csv        Utah daily hospital capacity: inpatient/ICU occupancy, COVID and flu
                             patients, Mar 2020 - Apr 2024 (HHS Protect via healthdata.gov, g62h-syeh)
"""
import io
import time
import zipfile
from pathlib import Path

import pandas as pd
import requests

OUT = Path(__file__).resolve().parents[1] / "data" / "real"
OUT.mkdir(parents=True, exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (research script)"}

# state FIPS -> (abbr, metro lat, lon, tz). Utah first; neighbours add statistical power.
STATES = {49: ("UT", 40.76, -111.89, "America/Denver"), 8: ("CO", 39.74, -104.99, "America/Denver"),
          16: ("ID", 43.62, -116.20, "America/Boise"), 32: ("NV", 36.17, -115.14, "America/Los_Angeles"),
          4: ("AZ", 33.45, -112.07, "America/Phoenix"), 35: ("NM", 35.08, -106.65, "America/Denver"),
          56: ("WY", 41.14, -104.82, "America/Denver"), 30: ("MT", 45.78, -108.50, "America/Denver")}
YEARS = range(2016, 2024)


def fars():
    out = OUT / "fars_crashes_mtnwest.csv"
    if out.exists():
        return
    frames = []
    for y in YEARS:
        url = f"https://static.nhtsa.gov/nhtsa/downloads/FARS/{y}/National/FARS{y}NationalCSV.zip"
        z = zipfile.ZipFile(io.BytesIO(requests.get(url, headers=UA, timeout=600).content))
        name = next(n for n in z.namelist() if n.lower().endswith("accident.csv"))
        a = pd.read_csv(z.open(name), encoding="latin1", low_memory=False)
        a.columns = [c.encode("latin1").decode("utf-8-sig", "ignore").strip().upper() for c in a.columns]  # 2021 has a BOM
        a = a[a.STATE.isin(STATES)][["STATE", "YEAR", "MONTH", "DAY", "DAY_WEEK", "HOUR", "FATALS"]]
        frames.append(a)
        print("FARS", y, len(a))
    pd.concat(frames).to_csv(out, index=False)


def weather():
    for fips, (st, lat, lon, tz) in STATES.items():
        out = OUT / f"weather_{st}.csv"
        if out.exists():
            continue
        for attempt in range(6):  # the free archive API rate-limits bursts
            r = requests.get("https://archive-api.open-meteo.com/v1/archive", timeout=120, params={
                "latitude": lat, "longitude": lon, "start_date": "2016-01-01", "end_date": "2024-12-31",
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,snowfall_sum", "timezone": tz}).json()
            if "daily" in r:
                break
            print("  weather retry", st, r.get("reason"))
            time.sleep(20 * (attempt + 1))
        d = r["daily"]
        pd.DataFrame({"date": d["time"], "tmax_c": d["temperature_2m_max"], "tmin_c": d["temperature_2m_min"],
                      "precip_mm": d["precipitation_sum"], "snow_cm": d["snowfall_sum"]}).to_csv(out, index=False)
        print("weather", st)


def hhs():
    out = OUT / "hhs_capacity_ut.csv"
    if out.exists():
        return
    r = requests.get("https://healthdata.gov/resource/g62h-syeh.csv", timeout=300,
                     params={"state": "UT", "$limit": 50000, "$order": "date"})
    r.raise_for_status()
    out.write_bytes(r.content)
    print("hhs", len(pd.read_csv(out)))


if __name__ == "__main__":
    hhs()
    weather()
    fars()
