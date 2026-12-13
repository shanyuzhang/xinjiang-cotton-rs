"""县级验证没有通过：是方法的问题，还是数据里本来就没有可测的县间差异？

逐项排查（样本与 code/15 相同：35 个棉花县，2017–2023）：
  T0 数据核对：年鉴与遥感的合并覆盖、年份对齐。
  T1 换指标、换算法：每个遥感指标单独看“同年内”相关（扣掉当年各县面积加权均值）；
     另用逐年差分（不去趋势）重做一遍。
  T2 兵团口径：用年鉴农作物总播种面积 ÷ 遥感耕地面积，估计县界内地方耕地的比重，只看兵团耕地少的县。
  T3 有没有信号可测：如果县间差异来自真实的天气和长势，相邻县应该同好同坏（空间一致性）。
     分别看年鉴单产异常和遥感指标在“近邻县对”与“远距离县对”上的相关。
  T4 检验力度：同年内相关的 95% 置信区间，看现有样本能排除多大的相关。
多个变体一起比，个别 p < 0.05 可能是偶然，结论看整体。

输出：data/processed/rs/county_diagnostics.csv
"""

import importlib.util
import itertools
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parents[1]
RS = ROOT / "data" / "processed" / "rs"
RNG = np.random.default_rng(20261108)
B = 2000

spec = importlib.util.spec_from_file_location("v", ROOT / "code" / "15_county_validation.py")
v = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v)


def within(d, col):
    return v.demean(d, col)


def wcorr(d, x, y, sign=1):
    """同年内相关、Fisher 95% 区间、年内置换 p 值（单侧，方向由 sign 给定）。"""
    d = d.dropna(subset=[x, y]).copy()
    a, b = within(d, y), within(d, x) * sign
    r = np.corrcoef(a, b)[0, 1]
    n = len(d) - d["year"].nunique()
    z, se = np.arctanh(r), 1 / np.sqrt(max(n - 3, 1))
    groups = [g.index.to_numpy() for _, g in d.groupby("year")]
    perm = []
    for _ in range(B):
        bb = b.copy()
        for idx in groups:
            bb.loc[idx] = RNG.permutation(bb.loc[idx].to_numpy())
        perm.append(np.corrcoef(a, bb)[0, 1])
    p = (np.sum(np.array(perm) >= r) + 1) / (B + 1)
    return {"n": len(d), "counties": d["name_cn"].nunique(), "within_r": round(r, 3),
            "ci_lo": round(np.tanh(z - 1.96 * se), 3), "ci_hi": round(np.tanh(z + 1.96 * se), 3), "perm_p": round(p, 4)}


def main():
    d = v.load()
    idx = pd.read_csv(RS / "rs_county_year_index.csv")
    extra = ["z_s2_ndvi_p90", "z_s2jul_ndvi_mean", "z_modis_ndvi_mean", "veg_anom", "z_hot_days_35",
             "s2_ndvi_mean", "s2_ndvi_p90", "hdd_35"]
    d = d.merge(idx[["name_cn", "year"] + extra], on=["name_cn", "year"], how="left")
    cw = pd.read_csv(RS / "county_crosswalk.csv").set_index("name_cn")[["lon", "lat"]]
    out = []

    # T0 数据核对
    yb = pd.read_csv(RS / "yearbook_county_cotton.csv")
    yb = yb[~yb["is_prefecture"]].copy()
    yb["name_cn"] = yb["name"].replace(v.NAME_MAP)
    big = yb.groupby("name_cn")["area_kha"].mean()
    unmatched = sorted(set(big[big >= v.MIN_AREA_KHA].index) - set(idx["name_cn"]))
    print("T0 年鉴棉花县（≥5 千公顷）没配上遥感县界的：", unmatched or "无")
    print("   每年样本数：", d.groupby("year").size().to_dict())

    # T1 各指标单独、同年内相关（植被正向，高温负向）
    tests = [("pred", 1, "全疆模型预测"), ("z_s2_ndvi_mean", 1, "S2 NDVI 均值"), ("z_s2_ndvi_p90", 1, "S2 NDVI 峰值"),
             ("z_s2jul_ndvi_mean", 1, "S2 7 月 NDVI"), ("z_modis_ndvi_mean", 1, "MODIS NDVI"),
             ("veg_anom", 1, "植被合成"), ("z_hdd_35", -1, "高温度日（取负）"), ("z_hot_days_35", -1, "高温天数（取负）")]
    for col, sg, lab in tests:
        out.append({"test": "T1 指标", "variant": lab, **wcorr(d, col, "anom", sg)})
    # 逐年差分：Δln单产 对 ΔNDVI、Δ高温度日，不做任何去趋势
    d = d.sort_values(["name_cn", "year"])
    g = d.groupby("name_cn")
    d["dly"] = g["yield_kgha"].transform(lambda s: np.log(s).diff())
    d["dndvi"] = g["s2_ndvi_mean"].diff()
    d["dndvi90"] = g["s2_ndvi_p90"].diff()
    d["dhdd"] = g["hdd_35"].diff()
    consec = g["year"].diff() == 1
    dd = d[consec]
    for col, sg, lab in (("dndvi", 1, "差分：S2 NDVI 均值"), ("dndvi90", 1, "差分：S2 NDVI 峰值"), ("dhdd", -1, "差分：高温度日（取负）")):
        out.append({"test": "T1 差分", "variant": lab, **wcorr(dd, col, "dly", sg)})

    # T2 兵团口径：地方耕地比重 = 农作物总播种面积（2017–2022 均值）÷ 遥感耕地面积
    crop = yb.groupby("name_cn")["crop_area_kha"].mean() * 10
    d["local_share"] = d["name_cn"].map(crop) / d["cropland_km2"]
    print("\nT2 地方耕地比重（播种面积 ÷ 遥感耕地）：")
    print(d.groupby("name_cn")["local_share"].first().sort_values().round(2).to_string())
    for th in (0.7, 0.85):
        sub = d[d["local_share"] >= th]
        out.append({"test": "T2 兵团少的县", "variant": f"地方耕地比重 ≥{th}", **wcorr(sub, "pred", "anom")})
        out.append({"test": "T2 兵团少的县", "variant": f"地方耕地比重 ≥{th}，S2 NDVI 均值", **wcorr(sub, "z_s2_ndvi_mean", "anom")})

    # T3 空间一致性：同年内偏离在县对之间的相关，按距离分组
    for col in ("anom", "z_s2_ndvi_mean", "z_hdd_35"):
        d[f"w_{col}"] = within(d, col)
    piv = {c: d.pivot(index="year", columns="name_cn", values=f"w_{c}") for c in ("anom", "z_s2_ndvi_mean", "z_hdd_35")}
    names = [n for n in piv["anom"].columns if n in cw.index]
    rows = []
    for a, b in itertools.combinations(names, 2):
        km = 111 * np.hypot((cw.at[a, "lon"] - cw.at[b, "lon"]) * np.cos(np.radians(41)), cw.at[a, "lat"] - cw.at[b, "lat"])
        r = {c: piv[c][[a, b]].dropna().corr().iat[0, 1] for c in piv}
        rows.append({"km": km, **r})
    pr = pd.DataFrame(rows)
    pr["band"] = pd.cut(pr["km"], [0, 120, 250, 500, 2000], labels=["<120 公里", "120–250", "250–500", ">500"])
    coh = pr.groupby("band")[["anom", "z_s2_ndvi_mean", "z_hdd_35"]].agg(["mean", "count"]).round(3)
    print("\nT3 同年内偏离的县对相关（按距离）：\n", coh.to_string())
    for band, gg in pr.groupby("band"):
        out.append({"test": "T3 空间一致性", "variant": f"{band}：单产 / S2 NDVI / 高温",
                    "n": len(gg), "within_r": round(gg["anom"].mean(), 3),
                    "ci_lo": round(gg["z_s2_ndvi_mean"].mean(), 3), "ci_hi": round(gg["z_hdd_35"].mean(), 3)})

    # 方差分解：单产异常中全疆共同部分的占比
    tot = d["anom"].var()
    share_common = d.groupby("year")["anom"].transform("mean").var() / tot
    print(f"\n单产异常方差里，年份共同部分占 {share_common:.0%}，县间（同年内）部分占 {1 - share_common:.0%}")

    res = pd.DataFrame(out)
    res.to_csv(RS / "county_diagnostics.csv", index=False)
    pd.set_option("display.width", 200)
    print("\n", res.to_string(index=False))


if __name__ == "__main__":
    main()
