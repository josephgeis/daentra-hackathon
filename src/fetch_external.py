"""Download non-clinical "signal" datasets, all county- or state-level, by year.

Outputs (data/raw/ext/):
  zcta_county.txt         Census 2020 ZCTA -> county relationship (to place hospitals in counties)
  aqi_{year}.csv          EPA annual AQI by county
  climdiv_{var}.txt       NOAA nClimDiv county monthly temperature / precipitation / drought
  ers_unemployment.csv    USDA ERS county unemployment + median household income, 2000-2023
  svi_{year}.csv          CDC/ATSDR Social Vulnerability Index, county (2014..2022, every 2 yrs)
  fluview_states.json     CMU Delphi FluView weekly ILI by state
"""
import io
import json
import re
import zipfile
from pathlib import Path

import requests

RAW = Path(__file__).resolve().parents[1] / "data" / "raw" / "ext"
RAW.mkdir(parents=True, exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (research script)"}
YEARS = range(2012, 2025)


def get(url, **kw):
    r = requests.get(url, headers=UA, timeout=600, **kw)
    r.raise_for_status()
    return r


def save(url, out):
    if out.exists():
        return
    out.write_bytes(get(url).content)
    print("downloaded", out.name)


def zcta():
    save("https://www2.census.gov/geo/docs/maps-data/data/rel2020/zcta520/tab20_zcta520_county20_natl.txt",
         RAW / "zcta_county.txt")


def aqi():
    for y in YEARS:
        out = RAW / f"aqi_{y}.csv"
        if out.exists():
            continue
        z = zipfile.ZipFile(io.BytesIO(get(f"https://aqs.epa.gov/aqsweb/airdata/annual_aqi_by_county_{y}.zip").content))
        out.write_bytes(z.read(z.namelist()[0]))
        print("downloaded", out.name)


def climdiv():
    base = "https://www.ncei.noaa.gov/pub/data/cirs/climdiv/"
    listing = get(base).text
    for var in ["tmpccy", "pcpncy", "pdsicy", "tmincy", "tmaxcy"]:
        name = sorted(set(re.findall(rf"climdiv-{var}-v[0-9.]+-\d+", listing)))[-1]
        save(base + name, RAW / f"climdiv_{var}.txt")


def ers():
    save("https://www.ers.usda.gov/media/5497/unemployment-and-median-household-income-for-the-united-states-states-and-counties-2000-23.csv",
         RAW / "ers_unemployment.csv")


def svi():
    for y in [2014, 2016, 2018, 2020, 2022]:
        save(f"https://svi.cdc.gov/Documents/Data/{y}/csv/states_counties/SVI_{y}_US_county.csv", RAW / f"svi_{y}.csv")


STATES = ("al ak az ar ca co ct de dc fl ga hi id il in ia ks ky la me md ma mi mn ms mo mt ne nv nh nj nm ny nc "
          "nd oh ok or pa ri sc sd tn tx ut vt va wa wv wi wy").split()


def flu():
    out = RAW / "fluview_states.json"
    if out.exists():
        return
    rows = []
    for chunk in [STATES[i:i + 10] for i in range(0, len(STATES), 10)]:
        r = get("https://api.delphi.cmu.edu/epidata/fluview/",
                params={"regions": ",".join(chunk), "epiweeks": "201201-202452"}).json()
        print("fluview", chunk[0], r.get("message"), len(r.get("epidata") or []))
        rows += r.get("epidata") or []
    out.write_text(json.dumps(rows))


if __name__ == "__main__":
    for step in [zcta, aqi, climdiv, ers, svi, flu]:
        try:
            step()
        except Exception as e:  # noqa: BLE001
            print("FAILED", step.__name__, e)
