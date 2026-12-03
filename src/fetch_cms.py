"""Download CMS Medicare data used as the outcome and hospital-level features.

Outputs (data/raw/cms/):
  sepsis_drg_{year}.csv      hospital x sepsis-DRG discharges (DRG 870/871/872), 2013-2024
  inp_provider_{year}.csv    hospital-level totals + beneficiary characteristics, 2013-2024
  geo_variation.csv          Medicare Geographic Variation, national/state/county, 2014-2024
"""
import json
import time
from pathlib import Path

import pandas as pd
import requests

RAW = Path(__file__).resolve().parents[1] / "data" / "raw" / "cms"
RAW.mkdir(parents=True, exist_ok=True)

CATALOG = "https://data.cms.gov/data.json"
SEPSIS_DRGS = ["870", "871", "872"]  # Septicemia or severe sepsis (w/ MV>96h, w/ MCC, w/o MCC)


def catalog():
    cache = RAW / "catalog.json"
    if not cache.exists():
        cache.write_bytes(requests.get(CATALOG, timeout=120).content)
    return json.loads(cache.read_text(encoding="utf-8"))["dataset"]


def year_of(ds):
    return int(ds["temporal"][0]["startDate"][:4]) if isinstance(ds.get("temporal"), list) else None


def dists(ds, fmt):
    return [d for d in ds.get("distribution", []) if d.get("format") == fmt]


def get_json(url, params, tries=5):
    for i in range(tries):
        try:
            r = requests.get(url, params=params, timeout=120)
            r.raise_for_status()
            return r.json()
        except Exception as e:  # noqa: BLE001
            if i == tries - 1:
                raise
            print("  retry", e)
            time.sleep(2 * (i + 1))


def fetch_sepsis(ds_list):
    for ds in ds_list:
        if not ds["title"].startswith("Medicare Inpatient Hospitals - by Provider and Service"):
            continue
        y = year_of(ds)
        out = RAW / f"sepsis_drg_{y}.csv"
        if out.exists():
            continue
        api = dists(ds, "API")[0]["accessURL"]
        rows = []
        for drg in SEPSIS_DRGS:
            off = 0
            while True:
                page = get_json(api, {"filter[DRG_Cd]": drg, "size": 5000, "offset": off})
                rows += page
                if len(page) < 5000:
                    break
                off += 5000
        df = pd.DataFrame(rows)
        df.to_csv(out, index=False)
        print(f"sepsis {y}: {len(df)} rows")


def download(url, out):
    if out.exists():
        return
    with requests.get(url, stream=True, timeout=600) as r:
        r.raise_for_status()
        with open(out, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    print("downloaded", out.name)


def fetch_provider(ds_list):
    for ds in ds_list:
        if ds["title"].startswith("Medicare Inpatient Hospitals - by Provider :"):
            csv = dists(ds, "CSV")
            if csv:
                download(csv[0].get("downloadURL") or csv[0]["accessURL"], RAW / f"inp_provider_{year_of(ds)}.csv")


def fetch_geo(ds_list):
    for ds in ds_list:
        if ds["title"].startswith("Medicare Geographic Variation - by National, State & County"):
            download(dists(ds, "CSV")[0].get("downloadURL") or dists(ds, "CSV")[0]["accessURL"], RAW / "geo_variation.csv")
            return


if __name__ == "__main__":
    ds_list = catalog()
    fetch_sepsis(ds_list)
    fetch_provider(ds_list)
    fetch_geo(ds_list)
