"""研究一：遥感产量指标的县级验证（《新疆统计年鉴》2017–2023 年各县棉花单产）。

要回答的问题：
  全疆层面已经证明遥感能看出“今年新疆整体好不好”。县级验证回答两件全疆数据回答不了的事：
  1. 遥感指标在县一级是否也和单产异常同向（合并检验）；
  2. 同一年里，遥感能不能分出哪些县好、哪些县差（扣掉当年全疆共同变化后的“年内”检验）。
     这决定县级预警对轧花厂、合作社有没有用：它们关心的是自己所在县，而不是全疆平均。

做法：
  - 单产：年鉴“产量 ÷ 面积”（地方口径，不含兵团）。每个县按留一法去线性趋势，得到相对趋势的偏离（%），
    与全疆模型的口径一致（code/13）。样本只有 7 年，每个县的趋势用其余 6 年估计。
  - 遥感：县级 7–8 月 S2 NDVI 均值和高温度日的留一法去趋势 z 值（code/12）。高温 z 值缺失的县（没有 ≥35℃ 的日子）记为 0。
  - 预测：直接套用全疆模型 M3 的系数（植被 +2.62%/σ，高温 −0.59%/σ），县级数据不参与拟合。
    全疆模型用的是 2017–2025 年的全疆单产，与县级样本年份重叠，所以这是“同一套系数能否下沉到县”的检验，
    不是严格的样本外检验。另做县级数据自身的面板回归作对照。
  - 样本：多年平均棉花面积 ≥ 5 千公顷的县（35 个）。另报几个子样本：棉花占耕地 ≥30% 和 ≥50% 的县（遥感信号主要来自棉田），
    以及去掉 2022 年（该年版年鉴南疆各县的单产表与“产量 ÷ 面积”相差 3–9%）。
  - 年内检验：把预测和实际都减去当年各县的面积加权均值，再看相关；置换检验在每一年内部打乱县，5,000 次。
口径差异（写进局限）：遥感县界包含兵团团场的耕地，年鉴县级数字不含兵团。

输出：data/processed/rs/county_validation.csv（县 × 年明细）、county_validation_summary.csv（各口径汇总）
"""

from pathlib import Path

import warnings

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

ROOT = Path(__file__).resolve().parents[1]
RS = ROOT / "data" / "processed" / "rs"
RNG = np.random.default_rng(20261108)
B = 5000
MIN_AREA_KHA = 5.0
HIGH_SHARE = (0.3, 0.5)        # 棉花面积 / 遥感耕地面积；50% 只剩 4–5 个县，30% 为主口径
Y0, Y1 = 2017, 2023

# 年鉴县名 → 遥感县界（geoBoundaries 旧区划，见 code/11）
NAME_MAP = {"库车市": "库车县", "沙湾市": "沙湾县", "高昌区": "吐鲁番市", "伊州区": "哈密市", "霍尔果斯市": "霍城县"}
KEEP_PREF_AS_COUNTY = {"克拉玛依市"}          # 地级市，遥感县界是整市


def loo_dev(s):
    """留一法相对趋势偏离：用其他年份拟合线性趋势。"""
    out = {}
    for y, v in s.items():
        ref = s.drop(y).dropna()
        if len(ref) < 5 or pd.isna(v):
            out[y] = np.nan
            continue
        b, a = np.polyfit(ref.index.to_numpy(float), ref.to_numpy(float), 1)
        out[y] = v / (a + b * y) - 1
    return pd.Series(out)


def load():
    yb = pd.read_csv(RS / "yearbook_county_cotton.csv")
    yb = yb[(~yb["is_prefecture"]) | yb["name"].isin(KEEP_PREF_AS_COUNTY)].copy()
    yb["name_cn"] = yb["name"].replace(NAME_MAP)
    agg = yb.groupby(["name_cn", "year"], as_index=False)[["area_kha", "prod_t"]].sum(min_count=1)
    agg["yield_kgha"] = agg["prod_t"] / agg["area_kha"]
    tab = yb.groupby(["name_cn", "year"])["yield_tab"].first()          # 单产表原值，只用于敏感性
    agg = agg.join(tab, on=["name_cn", "year"])

    rs = pd.read_csv(RS / "rs_county_year_index.csv")[["name_cn", "prefecture_cn", "year", "cropland_km2",
                                                      "z_s2_ndvi_mean", "z_hdd_35"]]
    d = agg.merge(rs, on=["name_cn", "year"], how="inner")
    d = d[(d["year"] >= Y0) & (d["year"] <= Y1)]
    d["z_hdd_35"] = d["z_hdd_35"].fillna(0.0)
    mean_area = d.groupby("name_cn")["area_kha"].mean()
    d = d[d["name_cn"].isin(mean_area[mean_area >= MIN_AREA_KHA].index)].copy()
    d["cotton_share"] = d["name_cn"].map(mean_area) * 10 / d["cropland_km2"]     # 千公顷 → 平方公里 ×10
    for col, out in (("yield_kgha", "anom"), ("yield_tab", "anom_tab")):
        d[out] = d.groupby("name_cn", group_keys=False)[["year", col]].apply(
            lambda g: loo_dev(g.set_index("year")[col]).reindex(g["year"]).set_axis(g.index))
    cal = pd.read_csv(RS / "calibration_summary.csv").set_index("model").loc["M3_s2_hdd"]
    d["pred"] = cal["b_const"] + cal["b_z_s2_ndvi_mean"] * d["z_s2_ndvi_mean"] + cal["b_z_hdd_35"] * d["z_hdd_35"]
    return d.dropna(subset=["anom", "z_s2_ndvi_mean"])


def demean(d, col):
    w = d["area_kha"]
    m = (d[col] * w).groupby(d["year"]).sum() / w.groupby(d["year"]).sum()
    return d[col] - d["year"].map(m)


def stats(d, label, anom="anom"):
    d = d.dropna(subset=[anom]).copy()
    a, p = d[anom].to_numpy(), d["pred"].to_numpy()
    d["a_w"], d["p_w"] = demean(d, anom), demean(d, "pred")
    r_within = np.corrcoef(d["a_w"], d["p_w"])[0, 1]
    # 置换：每年内部打乱预测值
    perm = []
    groups = [g.index.to_numpy() for _, g in d.groupby("year")]
    pw = d["p_w"].copy()
    for _ in range(B):
        x = pw.copy()
        for idx in groups:
            x.loc[idx] = RNG.permutation(x.loc[idx].to_numpy())
        perm.append(np.corrcoef(d["a_w"], x)[0, 1])
    perm = np.array(perm)
    # 县级面板回归（年固定效应），留一年交叉验证的年内预测
    loo_pred = pd.Series(index=d.index, dtype=float)
    for y in d["year"].unique():
        tr, te = d[d["year"] != y], d[d["year"] == y]
        X = np.c_[demean(tr, "z_s2_ndvi_mean"), demean(tr, "z_hdd_35")]
        beta = np.linalg.lstsq(X, tr["a_w"], rcond=None)[0]
        loo_pred.loc[te.index] = np.c_[demean(te, "z_s2_ndvi_mean"), demean(te, "z_hdd_35")] @ beta
    Xall = np.c_[d["z_s2_ndvi_mean"] - d.groupby("year")["z_s2_ndvi_mean"].transform("mean"),
                 d["z_hdd_35"] - d.groupby("year")["z_hdd_35"].transform("mean")]
    beta_all = np.linalg.lstsq(Xall, d[anom] - d.groupby("year")[anom].transform("mean"), rcond=None)[0]
    by_year = d.groupby("year").apply(lambda g: g["a_w"].corr(g["p_w"], method="spearman"))
    return {
        "sample": label, "counties": d["name_cn"].nunique(), "obs": len(d),
        "pooled_corr": round(np.corrcoef(a, p)[0, 1], 3),
        "pooled_rmse_model": round(float(np.sqrt(np.mean((a - p) ** 2))), 4),
        "pooled_rmse_zero": round(float(np.sqrt(np.mean(a ** 2))), 4),
        "sign_hit": f"{int(np.sum(np.sign(a) == np.sign(p)))}/{len(a)}",
        "within_corr": round(r_within, 3),
        "within_perm_p": round(float((np.sum(perm >= r_within) + 1) / (B + 1)), 4),
        "within_rmse_model": round(float(np.sqrt(np.mean((d["a_w"] - d["p_w"]) ** 2))), 4),
        "within_rmse_zero": round(float(np.sqrt(np.mean(d["a_w"] ** 2))), 4),
        "panel_b_veg": round(float(beta_all[0]), 4), "panel_b_hdd": round(float(beta_all[1]), 4),
        "panel_loo_within_corr": round(float(np.corrcoef(d["a_w"], loo_pred)[0, 1]), 3),
        "spearman_by_year": "; ".join(f"{y}:{v:+.2f}" for y, v in by_year.items()),
    }


def main():
    d = load()
    d.to_csv(RS / "county_validation.csv", index=False)
    rows = [stats(d, "全部棉花县"),
            *[stats(d[d["cotton_share"] >= h], f"棉花占耕地≥{int(h * 100)}%") for h in HIGH_SHARE],
            stats(d[d["year"] != 2022], "去掉 2022 年"),
            stats(d, "2022 年改用单产表", anom="anom_tab")]
    s = pd.DataFrame(rows)
    s.to_csv(RS / "county_validation_summary.csv", index=False)
    pd.set_option("display.width", 250)
    print(s.drop(columns="spearman_by_year").to_string(index=False))
    print(s[["sample", "spearman_by_year"]].to_string(index=False))
    # 县级加总与全疆：地方各县面积加权的单产异常 vs 统计局全疆单产异常
    cal = pd.read_csv(RS / "calibration_xinjiang.csv").set_index("year")
    w = d.groupby("year").apply(lambda g: np.average(g["anom"], weights=g["area_kha"]))
    wp = d.groupby("year").apply(lambda g: np.average(g["pred"], weights=g["area_kha"]))
    print(pd.DataFrame({"县级加权实际": w, "县级加权预测": wp, "统计局全疆": cal["yield_anom"].reindex(w.index),
                        "全疆模型留一预测": cal["loo_M3_s2_hdd"].reindex(w.index)}).round(3).to_string())


if __name__ == "__main__":
    main()
