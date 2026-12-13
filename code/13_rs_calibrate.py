"""研究一：用统计局新疆单产校准遥感产量异常指数（全疆层面）。

做法：
  1. 只取棉花主产的 7 个地州（阿克苏、喀什、巴州、塔城、昌吉、博州、石河子），把县级指标按耕地面积加权汇总成年度序列。
     这些地州里也有种粮食为主的县，汇总口径只是“棉区耕地”的近似。全疆耕地口径一并算出作对照。
  2. 单产异常：统计局新疆单产，按留一法拟合线性趋势，算当年相对趋势的偏离（%）。
     统计局 2014 年起用遥感测面积，此前方法不同，所以基准期从 2014 年开始。
  3. 遥感异常：汇总序列的留一法去趋势 z 值，口径与 12_rs_anomaly.py 一致。只用 7–8 月的指标，9 月初就能拿到。
  4. 回归：单产异常对植被、高温异常做回归，用逐年留一交叉验证评估预测能力，和“只用趋势”（预测异常为 0）比较。
     样本只有 9–12 年，结果只能说明方向是否一致，不能当作精确的估产模型。
  5. 选定模型的留一预测值作为每个产季的信号，写到 rs_signal.csv，供研究二的动态套保比例使用。
     历史年份的信号都是不含当年数据拟合出来的，避免用到未来信息。

输出：data/processed/rs/
  calibration_xinjiang.csv  年度：单产与单产异常、汇总后的遥感指标与 z 值、各模型的留一预测
  calibration_summary.csv   各模型：样本年份、系数、拟合优度、留一预测误差、方向命中率、2026 年预测
  rs_signal.csv             产季信号（预测单产异常，小数），以及信号可得日期
"""

from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RS = ROOT / "data" / "processed" / "rs"
EXT = ROOT / "data" / "raw" / "ext"

COTTON_PREFS = ["阿克苏地区", "喀什地区", "巴音郭楞蒙古自治州", "塔城地区", "昌吉回族自治州",
                "博尔塔拉蒙古自治州", "自治区直辖县级市"]
VARS = ["s2_ndvi_mean", "s2_ndvi_p90", "s2jul_ndvi_mean", "modis_ndvi_mean", "hdd_35", "hot_days_35", "precip_mm"]
BASE0, BASE1 = 2014, 2025
MODELS = {                      # 模型名 → 解释变量
    "M1_modis": ["z_modis_ndvi_mean"],
    "M2_s2": ["z_s2_ndvi_mean"],
    "M3_s2_hdd": ["z_s2_ndvi_mean", "z_hdd_35"],
    "M4_hdd": ["z_hdd_35"],
    "M5_modis_hdd": ["z_modis_ndvi_mean", "z_hdd_35"],
}
SIGNAL_MODEL = "M3_s2_hdd"      # 主模型：植被和高温同时进入


def loo_trend_dev(s, y0, y1, relative=False):
    """留一法去趋势：用基准期内其他年份拟合线性趋势，返回当年偏离（relative=True 时为相对趋势的比例）以及残差标准差。"""
    base = s[(s.index >= y0) & (s.index <= y1)].dropna()
    dev, sd = {}, {}
    for y, v in s.items():
        ref = base.drop(y, errors="ignore")
        if len(ref) < 5 or pd.isna(v):
            dev[y], sd[y] = np.nan, np.nan
            continue
        b, a = np.polyfit(ref.index.to_numpy(float), ref.to_numpy(float), 1)
        fit = a + b * y
        resid = ref - (a + b * ref.index.to_numpy(float))
        dev[y] = (v - fit) / fit if relative else v - fit
        sd[y] = resid.std(ddof=2) / (fit if relative else 1)
    return pd.Series(dev), pd.Series(sd)


def aggregate(df, mask):
    d = df[mask]
    out = {}
    for c in VARS:
        ok = d[c].notna()
        out[c] = d[ok].groupby("year").apply(lambda g: np.average(g[c], weights=g["cropland_km2"]), include_groups=False)
    return pd.DataFrame(out)


def ols(X, y):
    X1 = np.column_stack([np.ones(len(X)), X])
    beta, *_ = np.linalg.lstsq(X1, y, rcond=None)
    return beta


def evaluate(tab, name, cols):
    d = tab.dropna(subset=cols + ["yield_anom"])
    d = d[(d.index >= BASE0) & (d.index <= BASE1)]
    X, y = d[cols].to_numpy(), d["yield_anom"].to_numpy()
    beta = ols(X, y)
    fitted = np.column_stack([np.ones(len(X)), X]) @ beta
    r2 = 1 - np.sum((y - fitted) ** 2) / np.sum((y - y.mean()) ** 2)
    loo = np.array([np.r_[1, X[i]] @ ols(np.delete(X, i, 0), np.delete(y, i)) for i in range(len(y))])
    pred = pd.Series(loo, index=d.index)
    # 2026 年：用全部年份拟合
    x26 = tab.loc[2026, cols].to_numpy(float) if 2026 in tab.index else np.full(len(cols), np.nan)
    p26 = float(np.r_[1, x26] @ beta) if np.all(np.isfinite(x26)) else np.nan
    row = {"model": name, "vars": "+".join(cols), "years": f"{d.index.min()}–{d.index.max()}", "n": len(y),
           **{f"b_{c}": round(b, 4) for c, b in zip(["const"] + cols, beta)},
           "r2_in_sample": round(r2, 3),
           "loo_rmse": round(float(np.sqrt(np.mean((y - loo) ** 2))), 4),
           "trend_only_rmse": round(float(np.sqrt(np.mean(y ** 2))), 4),
           "loo_sign_hit": f"{int(np.sum(np.sign(loo) == np.sign(y)))}/{len(y)}",
           "loo_corr": round(float(np.corrcoef(loo, y)[0, 1]), 3),
           "pred_2026": round(p26, 4)}
    return row, pred


def main():
    df = pd.read_csv(RS / "rs_county_year_index.csv")
    df = df[~df["small_cropland"]]
    nbs = pd.read_csv(EXT / "nbs_xinjiang_cotton.csv").set_index("year")

    agg = {"cotton": aggregate(df, df["prefecture_cn"].isin(COTTON_PREFS)),
           "all": aggregate(df, df["prefecture_cn"].notna())}
    tab = agg["cotton"].copy()
    # 统计局有、遥感没有的年份（2010 年以前等）也要留在表里，单产去趋势要用
    tab = tab.reindex(tab.index.union(nbs.index))
    tab["yield_kg_ha"] = nbs["yield_kg_per_ha"]
    tab = tab.sort_index()
    tab["yield_anom"], tab["yield_anom_sd"] = loo_trend_dev(tab["yield_kg_ha"], BASE0, BASE1, relative=True)
    for c in VARS:
        y0 = BASE0 if c.startswith("modis") else 2017
        dev, sd = loo_trend_dev(tab[c], y0, BASE1)
        tab[f"z_{c}"] = dev / sd
        dev_all, sd_all = loo_trend_dev(agg["all"][c], y0, BASE1)
        tab[f"zall_{c}"] = dev_all / sd_all

    rows, preds = [], {}
    for name, cols in MODELS.items():
        r, p = evaluate(tab, name, cols)
        rows.append(r)
        preds[name] = p
        tab[f"loo_{name}"] = p
    # 对照：全疆耕地口径的 M3
    alt = tab.rename(columns={"zall_s2_ndvi_mean": "za", "zall_hdd_35": "zb"})
    r, _ = evaluate(alt, "M3_all_cropland", ["za", "zb"])
    rows.append(r)
    summ = pd.DataFrame(rows)

    tab.round(4).to_csv(RS / "calibration_xinjiang.csv", index_label="year")
    summ.to_csv(RS / "calibration_summary.csv", index=False)

    sig = pd.DataFrame({"season": tab.index, "signal": tab[f"loo_{SIGNAL_MODEL}"].round(4)})
    full = summ.set_index("model").loc[SIGNAL_MODEL, "pred_2026"]
    sig.loc[sig["season"] == 2026, "signal"] = full
    sig["model"] = SIGNAL_MODEL
    sig["available"] = sig["season"].map(lambda y: f"{y}-09-05")   # 7–8 月影像和气象数据 9 月初即可汇总
    sig = sig.dropna(subset=["signal"])
    sig.to_csv(RS / "rs_signal.csv", index=False)

    show = ["yield_kg_ha", "yield_anom", "z_modis_ndvi_mean", "z_s2_ndvi_mean", "z_hdd_35"] + [f"loo_{m}" for m in MODELS]
    print(tab.loc[tab.index >= 2014, show].round(3).to_string())
    print(summ.to_string(index=False))
    print(sig.to_string(index=False))


if __name__ == "__main__":
    main()
