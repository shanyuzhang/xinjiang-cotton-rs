# Notes for AI coding agents

Goal: reproduce the remote-sensing results described in README.md. Everything below is offline; no Google Earth Engine (GEE) account is needed.

## Reproduce

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
./run_all.sh            # runs code/12,13,18,14,15,16,17,41 in order, then check_results.py
```

Success means `check_results.py` exits 0 and prints `全部一致` ("all match"). It compares every CSV in `expected/` with the
regenerated file under `data/processed/` (numeric tolerance rtol 1e-6) and prints the headline numbers:
leave-one-out RMSE 2.58% vs trend-only 3.90%, permutation p = 0.0016, error in the subsidy ratio d 3.1 → 2.3 percentage points.

Per-script logs go to `logs/<script>.log`. To use a specific interpreter: `PYTHON=/path/to/python ./run_all.sh`.

## Facts that are easy to get wrong

- Inputs to the offline run are the three files in `data/processed/rs/` (exported from GEE), `data/raw/ext/nbs_xinjiang_cotton.csv`,
  the yearbook tables in `data/raw/yearbook/`, and two files in `data/input/`. Do not regenerate them unless asked.
- Scripts must run in numeric order; later scripts read earlier outputs. `run_all.sh` already handles this.
- The main model is `M3_s2_hdd` in `code/13_rs_calibrate.py`: an OLS of the detrended Xinjiang yield anomaly on two
  leave-one-out z-scores (Sentinel-2 July–August NDVI mean, heat degree-days above 35 °C), 2017–2025, n = 9.
- `code/18_permutation_test.py` advances the RNG by 5,000 draws before permuting. This reproduces the random stream of the
  original project, where the test ran after a bootstrap. Keep it if you want p = 0.0016 exactly.
- Sentinel-2 is L1C top-of-atmosphere reflectance, not L2A surface reflectance (see README).
- Text and column names are in Chinese; CSVs are UTF-8 (some with BOM).

## Only if asked to re-download from GEE

Read `docs/GEE_SETUP.md`. The user must register a GEE Cloud project and run `earthengine authenticate` themselves (it needs a
browser sign-in). Scripts read the project ID from the `EE_PROJECT` environment variable. Re-downloaded data will differ
slightly from the bundled tables, so `check_results.py` is not expected to pass byte-for-byte after a fresh pull.
