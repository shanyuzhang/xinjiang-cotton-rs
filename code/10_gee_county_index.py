"""研究一（遥感部分）先跑通版：按县、按年提取新疆耕地上的长势与高温指标。

做法（先跑通版，不单独识别棉田）：
  - 县界：GEE 中 geoBoundaries ADM2，取中心点落在新疆境内的县级单元（兵团城市没有单列）。
  - 耕地掩膜：ESA WorldCover 2021 的耕地类（编码 40），各年共用同一张掩膜。
  - Sentinel-2：用 L1C 大气层顶反射率（COPERNICUS/S2_HARMONIZED）加云概率产品去云。
    新疆 2017–2018 年的 L2A 地表反射率在 GEE 里很不全，为保证各年口径一致，统一用 L1C。
    每个像元算 7–8 月 NDVI 的 90% 分位（峰值）和均值，再在县内耕地上取平均；
    另算一个只用 7 月数据的版本，作为更早的预警口径。
  - MODIS MOD13Q1：250 米 NDVI，2010 年起，作为更长的对照序列。
  - ERA5-Land 日数据：7–8 月日最高气温 ≥35℃ 的天数和超过 35℃ 的累计度日；
    4 月 15 日至 9 月 30 日以 12℃ 为基点的有效积温；同期降水量。

计算方式：新疆范围太大，交互式请求会超过 GEE 的 5 分钟上限，所以改成后台批量任务，
  结果先导出为 GEE 表格资产（projects/<EE_PROJECT>/assets/xj_cotton_rs/），完成后再读回本地。
项目 ID 从环境变量 EE_PROJECT 读取（见 code/ee_project.py 和 docs/GEE_SETUP.md）。

输出：data/processed/rs/rs_county_year_raw.csv（县 × 年 × 指标）、county_cropland_area.csv
用法：
  python3 code/10_gee_county_index.py submit  [--years 2010-2026]   提交后台任务
  python3 code/10_gee_county_index.py status                         查看任务进度
  python3 code/10_gee_county_index.py collect [--years 2010-2026]   读回结果并合并
"""

import argparse
from pathlib import Path

import ee
import pandas as pd

from ee_project import asset_folder, project

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "processed" / "rs"

S2_SCALE = 100      # 县级平均用 100 米足够，新疆农田地块大
MODIS_SCALE = 250
ERA5_SCALE = 11132
CLOUD_PROB_MAX = 40


def counties():
    adm1 = ee.FeatureCollection("WM/geoLab/geoBoundaries/600/ADM1")
    xj = adm1.filter(ee.Filter.stringContains("shapeName", "Xinjiang")).geometry()
    adm2 = ee.FeatureCollection("WM/geoLab/geoBoundaries/600/ADM2")
    flagged = adm2.map(lambda f: f.set("in_xj", xj.contains(f.geometry().centroid(1000), 1000)))
    ids = flagged.filter(ee.Filter.eq("in_xj", True)).aggregate_array("shapeID").getInfo()
    fc = (adm2.filter(ee.Filter.inList("shapeID", ids)).select(["shapeID", "shapeName"])
          .map(lambda f: f.simplify(maxError=200)))
    return fc, xj.simplify(maxError=1000)


def cropland():
    wc = ee.ImageCollection("ESA/WorldCover/v200").first()
    return wc.eq(40)


def s2_collection(region, start, end):
    s2 = ee.ImageCollection("COPERNICUS/S2_HARMONIZED").filterBounds(region).filterDate(start, end)
    prob = ee.ImageCollection("COPERNICUS/S2_CLOUD_PROBABILITY").filterBounds(region).filterDate(start, end)
    joined = ee.Join.saveFirst("cloud").apply(
        s2, prob, ee.Filter.equals(leftField="system:index", rightField="system:index"))

    def prep(img):
        img = ee.Image(img)
        cp = ee.Image(img.get("cloud")).select("probability")
        qa = img.select("QA60")
        clear = cp.lt(CLOUD_PROB_MAX).And(qa.bitwiseAnd(1 << 10).eq(0)).And(qa.bitwiseAnd(1 << 11).eq(0))
        ndvi = img.normalizedDifference(["B8", "B4"]).rename("ndvi")
        return ndvi.updateMask(clear)

    return ee.ImageCollection(joined).map(prep)


def s2_metrics(region, year, end_md):
    col = s2_collection(region, f"{year}-07-01", f"{year}-{end_md}")
    peak = col.reduce(ee.Reducer.percentile([90])).rename("s2_ndvi_p90")
    mean = col.mean().rename("s2_ndvi_mean")
    nobs = col.count().rename("s2_clear_obs")
    return peak.addBands(mean).addBands(nobs)


def modis_metrics(year):
    col = (ee.ImageCollection("MODIS/061/MOD13Q1").filterDate(f"{year}-07-01", f"{year}-09-01")
           .map(lambda i: i.select("NDVI").multiply(0.0001).updateMask(i.select("SummaryQA").lte(1))))
    return col.max().rename("modis_ndvi_max").addBands(col.mean().rename("modis_ndvi_mean"))


def era5_metrics(year):
    era = ee.ImageCollection("ECMWF/ERA5_LAND/DAILY_AGGR")
    summer = era.filterDate(f"{year}-07-01", f"{year}-09-01")
    tmax = summer.map(lambda i: i.select("temperature_2m_max").subtract(273.15))
    hot_days = tmax.map(lambda t: t.gte(35)).sum().rename("hot_days_35")
    hdd = tmax.map(lambda t: t.subtract(35).max(0)).sum().rename("hdd_35")
    season = era.filterDate(f"{year}-04-15", f"{year}-10-01")
    gdd = season.map(lambda i: i.select("temperature_2m").subtract(273.15).subtract(12).max(0)).sum().rename("gdd_12")
    prcp = season.select("total_precipitation_sum").sum().multiply(1000).rename("precip_mm")
    return hot_days.addBands(hdd).addBands(gdd).addBands(prcp)


def reduce(img, fc, scale, mask):
    out = img.updateMask(mask).reduceRegions(
        collection=fc, reducer=ee.Reducer.mean(), scale=scale, tileScale=8)
    # 资产导出不接受空几何，用县的中心点代替原边界，表也更小
    return out.map(lambda f: ee.Feature(f.geometry().centroid(1000), f.toDictionary()))


def ensure_folder(folder):
    try:
        ee.data.getAsset(folder)
    except ee.EEException:
        ee.data.createFolder(folder)


def submit(years, fc, region, crop, folder):
    """把每年的三类指标作为后台任务导出成 GEE 表格资产（交互式计算会超时）。"""
    jobs = []
    area = crop.multiply(ee.Image.pixelArea()).divide(1e6).rename("cropland_km2")
    area_fc = area.reduceRegions(collection=fc, reducer=ee.Reducer.sum(), scale=100, tileScale=8)
    jobs.append(("area", area_fc.map(lambda f: ee.Feature(f.geometry().centroid(1000), f.toDictionary()))))
    for year in years:
        if year >= 2017:
            s2_full = s2_metrics(region, year, "09-01")
            s2_jul = s2_metrics(region, year, "08-01").select(
                ["s2_ndvi_p90", "s2_ndvi_mean"], ["s2jul_ndvi_p90", "s2jul_ndvi_mean"])
            jobs.append((f"s2_{year}", reduce(s2_full.addBands(s2_jul), fc, S2_SCALE, crop)))
            jobs.append((f"era5_{year}", reduce(era5_metrics(year), fc, ERA5_SCALE, crop)))
        jobs.append((f"modis_{year}", reduce(modis_metrics(year), fc, MODIS_SCALE, crop)))
    for name, table in jobs:
        asset = f"{folder}/{name}"
        try:
            ee.data.getAsset(asset)
            print("  已存在，跳过", name)
            continue
        except ee.EEException:
            pass
        task = ee.batch.Export.table.toAsset(collection=table, description=f"zce_{name}", assetId=asset)
        task.start()
        print("  已提交", name, flush=True)


def collect(years, folder):
    """读取已完成的资产，合并成县 × 年的表。"""
    def read(name):
        try:
            feats = ee.FeatureCollection(f"{folder}/{name}").getInfo()["features"]
        except ee.EEException:
            return None
        return pd.DataFrame([f["properties"] for f in feats])

    area = read("area")
    if area is not None:
        area.rename(columns={"sum": "cropland_km2"})[["shapeID", "shapeName", "cropland_km2"]].to_csv(
            OUT / "county_cropland_area.csv", index=False)
    frames, missing = [], []
    for year in years:
        parts = []
        for kind in (("s2", "era5", "modis") if year >= 2017 else ("modis",)):
            df = read(f"{kind}_{year}")
            if df is None:
                missing.append(f"{kind}_{year}")
                continue
            parts.append(df.drop(columns=[c for c in ("in_xj",) if c in df.columns]))
        if not parts:
            continue
        df = parts[0]
        for p in parts[1:]:
            df = df.merge(p, on=["shapeID", "shapeName"], how="outer")
        df["year"] = year
        frames.append(df)
    if frames:
        out = pd.concat(frames, ignore_index=True).sort_values(["shapeName", "year"])
        out.to_csv(OUT / "rs_county_year_raw.csv", index=False)
        print(f"已写出 {len(out)} 行：", OUT / "rs_county_year_raw.csv")
    print("尚未完成或失败：", missing if missing else "无")


def task_status():
    for t in ee.data.getTaskList()[:60]:
        if t.get("description", "").startswith("zce_"):
            print(f"  {t['description']:<18} {t['state']} {t.get('error_message', '')[:100]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["submit", "status", "collect"])
    ap.add_argument("--years", default="2010-2026")
    args = ap.parse_args()
    y0, y1 = map(int, args.years.split("-"))
    years = list(range(y0, y1 + 1))

    ee.Initialize(project=project())
    OUT.mkdir(parents=True, exist_ok=True)
    folder = asset_folder()
    if args.mode == "submit":
        ensure_folder(folder)
        fc, region = counties()
        submit(years, fc, region, cropland(), folder)
    elif args.mode == "status":
        task_status()
    else:
        collect(years, folder)


if __name__ == "__main__":
    main()
