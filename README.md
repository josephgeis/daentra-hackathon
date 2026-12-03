# daentra-hackathon — public signals for sepsis demand

Hospital-year panel (2013–2024) of Medicare sepsis discharges (DRG 870–872, CMS Inpatient by Provider & Service),
joined to the hospital's county / state signals: Medicare Geographic Variation (utilization, MA penetration, state
preventable-admission rates), CDC/ATSDR SVI, USDA ERS unemployment, EPA AQI, NOAA nClimDiv weather, CMU Delphi FluView.

```
pip install -r requirements.txt
python src/fetch_cms.py        # CMS outcome + hospital/county Medicare data  -> data/raw/cms
python src/fetch_external.py   # non-clinical signals                         -> data/raw/ext
python src/build_dataset.py    # -> data/processed/panel.parquet
python src/train.py            # train on past years, test on 2022-2024      -> outputs/
```

Evaluation is an expanding window: to test target year T, models train only on target years < T.
