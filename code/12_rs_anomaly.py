"""把县 × 年的遥感与气象指标整理成“产量异常指数”的候选变量（先跑通版）。

输入：data/processed/rs/rs_county_year_raw.csv、county_crosswalk.csv、county_cropland_area.csv
输出：
  data/processed/rs/rs_county_year_index.csv   县 × 年：原始指标、标准化异常值、合成的长势异常
  data/processed/rs/rs_xinjiang_year.csv        全疆按耕地面积加权的年度序列
  data/processed/rs/rs_2026_ranking.csv         2026 年各县长势异常排序

标准化方式：每个县、每个指标，先用其他年份（留一法，不含当年）拟合线性趋势，算当年对趋势的偏离，
再除以其他年份残差的标准差，得到去趋势 z 值（列名 z_*，作为主口径）；不去趋势的 z 值保留为 zlvl_*。
这样历史年份的异常值和“当年实时算出来”的口径一致。S2 和 ERA5 的基准期为 2017–2025 年，
MODIS 为 2010–2025 年；2026 年只作为被评估的年份，不进入任何基准。

合成长势异常 veg_anom 先取三个植被指标 z 值的等权平均：S2 7–8 月 NDVI 均值、S2 NDVI 峰值、MODIS NDVI 均值。
高温指标（hdd_35、hot_days_35）单独保留，不预设权重。各变量的权重应等拿到年鉴县级产量后，
用回归和按年份留出的验证来确定。
"""

from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RS = ROOT / "data" / "processed" / "rs"

BASE = {"s2": (2017, 2025), "era5": (2017, 2025), "modis": (2010, 2025)}
VARS = {
    "s2_ndvi_mean": "s2", "s2_ndvi_p90": "s2", "s2jul_ndvi_mean": "s2", "s2jul_ndvi_p90": "s2",
    "modis_ndvi_mean": "modis", "modis_ndvi_max": "modis",
    "hot_days_35": "era5", "hdd_35": "era5", "gdd_12": "era5", "precip_mm": "era5",
}
MIN_CROPLAND_KM2 = 100


def loo_z(g, col, y0, y1):
    """留一法 z 值：每年用基准期内其他年份的均值、标准差。"""
    vals = g.set_index("year")[col]
    base = vals[(vals.index >= y0) & (vals.index <= y1)].dropna()
    out = {}
    for y, v in vals.items():
        ref = base.drop(y, errors="ignore")
        if len(ref) < 4 or pd.isna(v) or ref.std() == 0:
            out[y] = np.nan
        else:
            out[y] = (v - ref.mean()) / ref.std()
    return pd.Series(out)


def loo_detrended_z(g, col, y0, y1):
    """留一法去趋势 z 值：用基准期内其他年份拟合线性趋势，算当年对趋势的偏离，再除以其他年份残差的标准差。
    植被指数在 2017–2026 年整体上升（种植强度提高、耕地掩膜固定为 2021 年等），不去趋势会把近年都算成正异常。"""
    vals = g.set_index("year")[col]
    base = vals[(vals.index >= y0) & (vals.index <= y1)].dropna()
    out = {}
    for y, v in vals.items():
        ref = base.drop(y, errors="ignore")
        if len(ref) < 5 or pd.isna(v):
            out[y] = np.nan
            continue
        b, a = np.polyfit(ref.index.to_numpy(float), ref.to_numpy(float), 1)
        resid = ref - (a + b * ref.index.to_numpy(float))
        sd = resid.std(ddof=2)
        out[y] = np.nan if sd == 0 else (v - (a + b * y)) / sd
    return pd.Series(out)


def main():
    raw = pd.read_csv(RS / "rs_county_year_raw.csv")
    cw = pd.read_csv(RS / "county_crosswalk.csv")
    area = pd.read_csv(RS / "county_cropland_area.csv")
    df = raw.merge(cw[["shapeID", "name_cn", "prefecture_cn", "note"]], on="shapeID", how="left")
    df = df.merge(area[["shapeID", "cropland_km2"]], on="shapeID", how="left")

    for col, src in VARS.items():
        if col not in df.columns:
            continue
        y0, y1 = BASE[src]
        z = []
        for sid, g in df.groupby("shapeID"):
            lvl = loo_z(g, col, y0, y1)
            dtr = loo_detrended_z(g, col, y0, y1)
            z.append(pd.DataFrame({"shapeID": sid, "year": lvl.index,
                                   f"zlvl_{col}": lvl.values, f"z_{col}": dtr.reindex(lvl.index).values}))
        df = df.merge(pd.concat(z), on=["shapeID", "year"], how="left")

    veg = [c for c in ("z_s2_ndvi_mean", "z_s2_ndvi_p90", "z_modis_ndvi_mean") if c in df.columns]
    df["veg_anom"] = df[veg].mean(axis=1, skipna=False) if len(veg) == 3 else np.nan
    df["veg_anom_modis_only"] = df.get("z_modis_ndvi_mean")
    df["small_cropland"] = df["cropland_km2"] < MIN_CROPLAND_KM2
    df = df.sort_values(["prefecture_cn", "name_cn", "year"])
    df.to_csv(RS / "rs_county_year_index.csv", index=False, encoding="utf-8-sig")

    # 全疆按耕地面积加权（只用耕地面积不小于阈值的县）
    w = df[~df["small_cropland"]]
    num = [c for c in w.columns if c.startswith(("s2", "modis", "hot", "hdd", "gdd", "precip"))]
    agg = w.groupby("year").apply(
        lambda g: pd.Series({c: np.average(g[c].dropna(), weights=g.loc[g[c].notna(), "cropland_km2"])
                             if g[c].notna().any() else np.nan for c in num}), include_groups=False)
    agg.round(4).to_csv(RS / "rs_xinjiang_year.csv")

    r26 = df[(df["year"] == 2026) & ~df["small_cropland"]][
        ["name_cn", "prefecture_cn", "cropland_km2", "veg_anom", "z_s2_ndvi_mean", "z_hdd_35", "hot_days_35", "hdd_35"]]
    r26.sort_values("veg_anom").to_csv(RS / "rs_2026_ranking.csv", index=False, encoding="utf-8-sig")

    print(f"县 × 年：{len(df)} 行，{df['shapeID'].nunique()} 个县，年份 {df['year'].min()}–{df['year'].max()}")
    print("全疆加权序列（节选）：")
    cols = [c for c in ("s2_ndvi_mean", "modis_ndvi_mean", "hot_days_35", "hdd_35") if c in agg.columns]
    print(agg[cols].round(3).tail(10).to_string())
    print("2026 年长势异常最低的 10 个县：")
    print(r26.sort_values("veg_anom").head(10).round(2).to_string(index=False))


if __name__ == "__main__":
    main()
