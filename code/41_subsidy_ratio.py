"""研究三补充：9 月初用遥感信号预估当年补贴摊薄比例。

背景：2026—2028 年新疆棉花目标价格补贴按固定产量 510 万吨发放，约 90% 按交售量分配。
  每吨皮棉实际拿到的比例 d ≈ 0.9 × 510 ÷ 当年产量（产量用统计局口径代替交售量）。
  产量越高，d 越低，棉农和合作社自己承担的价格缺口 (1 − d) 越大。
  统计局 12 月才公布产量，补贴清算在次年 1 月；而棉农、合作社的套保决定集中在 9–11 月。
  遥感信号 9 月初就有（全疆单产相对趋势的偏离，code/13 的留一预测），可以提前估 d。

回测：假设 2018—2025 年每年都已实行“固定 510 万吨”的规则，在 9 月初估当年产量和 d：
  上年产量      Q̂ = 上年产量
  趋势          Q̂ = 面积 × 趋势单产
  趋势＋遥感    Q̂ = 面积 × 趋势单产 × (1 + 遥感信号)
  面积分两种情形：用上年面积（9 月初手里只有这个），以及用当年实际面积（假设面积已从别的渠道获知，
  例如国家棉花市场监测系统的种植面积调查或遥感面积识别；本研究的遥感只测单产，不测面积）。
  趋势单产 = 当年单产 ÷ (1 + 当年单产异常)，与 code/13 的留一法去趋势口径一致。
误差换算：d 的误差（百分点）乘以价差，就是每吨补贴的预估误差。价差取 3,600 元/吨（采价期均价 15,000 时）。
年份说明：2017 年用三农普修订后的面积 2,217.5 千公顷、产量 456.6 万吨。

面积调查（补充）：国家棉花市场监测系统每年 6 月底前后公布实播面积调查，9 月初已经公开。
  data/input/xinjiang_area_surveys.csv 收集了能在公开网页上核对到的年份（2022、2023、2025、2026，均为转载页）。
  调查的绝对面积口径比统计局大，且各年同比的基数被修订过，所以只用它的同比：面积 = 上年统计局面积 × (1 + 调查同比)。
  能核对的历史年份只有 3 个，逐年列出，不算汇总指标。

输出：data/processed/scheme/subsidy_ratio_forecast.csv（逐年）、subsidy_ratio_summary.csv（汇总）、subsidy_ratio_survey.csv（面积调查口径）
"""

from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "processed" / "scheme"
FIXED_QTY, SHARE = 510.0, 0.9          # 万吨；按交售量分配的比例
GAP = 3600.0                           # 元/吨，18,600 − 15,000
Y0, Y1 = 2018, 2025


def d_of(q):
    return SHARE * FIXED_QTY / q


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    nbs = pd.read_csv(ROOT / "data" / "raw" / "ext" / "nbs_xinjiang_cotton.csv").set_index("year")
    nbs.loc[2017, ["area_khm2", "yield_kg_per_ha", "output_10kt"]] = [2217.5, 2059.0, 456.6]   # 三农普修订值
    cal = pd.read_csv(ROOT / "data" / "processed" / "rs" / "calibration_xinjiang.csv").set_index("year")
    sig = pd.read_csv(ROOT / "data" / "processed" / "rs" / "rs_signal.csv").set_index("season")["signal"]

    rows = []
    for y in range(Y0, Y1 + 1):
        q, a, a_prev, q_prev = nbs.at[y, "output_10kt"], nbs.at[y, "area_khm2"], nbs.at[y - 1, "area_khm2"], nbs.at[y - 1, "output_10kt"]
        trend_y = nbs.at[y, "yield_kg_per_ha"] / (1 + cal.at[y, "yield_anom"])
        s = sig.at[y]
        f = {"上年产量": q_prev,
             "趋势（上年面积）": a_prev * trend_y / 1e4, "趋势＋遥感（上年面积）": a_prev * trend_y * (1 + s) / 1e4,
             "趋势（当年面积）": a * trend_y / 1e4, "趋势＋遥感（当年面积）": a * trend_y * (1 + s) / 1e4}
        row = {"year": y, "output_10kt": q, "d_actual": round(d_of(q), 4), "rs_signal": s,
               "yield_anom": round(cal.at[y, "yield_anom"], 4), "area_change": round(a / a_prev - 1, 4)}
        for k, qq in f.items():
            row[f"Q_{k}"] = round(qq, 1)
            row[f"d_err_{k}"] = round(d_of(qq) - d_of(q), 4)
        rows.append(row)
    t = pd.DataFrame(rows)
    t.to_csv(OUT / "subsidy_ratio_forecast.csv", index=False)

    summ = []
    for k in ("上年产量", "趋势（上年面积）", "趋势＋遥感（上年面积）", "趋势（当年面积）", "趋势＋遥感（当年面积）"):
        e = t[f"d_err_{k}"]
        qe = t[f"Q_{k}"] / t["output_10kt"] - 1
        summ.append({"forecast": k, "Q_rmse_pct": round(float(np.sqrt(np.mean(qe ** 2))) * 100, 2),
                     "d_rmse_pp": round(float(np.sqrt(np.mean(e ** 2))) * 100, 2),
                     "d_maxabs_pp": round(float(e.abs().max()) * 100, 2),
                     "subsidy_rmse_yuan": round(float(np.sqrt(np.mean(e ** 2))) * GAP),
                     "better_than_trend_years": None})
    s = pd.DataFrame(summ).set_index("forecast")
    for base, rs in (("趋势（上年面积）", "趋势＋遥感（上年面积）"), ("趋势（当年面积）", "趋势＋遥感（当年面积）")):
        s.at[rs, "better_than_trend_years"] = f"{int((t[f'd_err_{rs}'].abs() < t[f'd_err_{base}'].abs()).sum())}/{len(t)}"
    s.reset_index().to_csv(OUT / "subsidy_ratio_summary.csv", index=False)

    pd.set_option("display.width", 220)
    cols = ["year", "output_10kt", "d_actual", "area_change", "yield_anom", "rs_signal"] + [c for c in t.columns if c.startswith("d_err_")]
    print(t[cols].to_string(index=False))
    print()
    print(s.to_string())
    # 2026 年：9 月初的预估
    a25, y26trend_base = nbs.at[2025, "area_khm2"], None
    hist = nbs.loc[2014:2025, "yield_kg_per_ha"]
    b, c = np.polyfit(hist.index.to_numpy(float), hist.to_numpy(float), 1)
    tr26 = c + b * 2026
    s26 = sig.at[2026]
    for lab, q in (("趋势（2025 年面积）", a25 * tr26 / 1e4), ("趋势＋遥感（2025 年面积）", a25 * tr26 * (1 + s26) / 1e4)):
        print(f"2026 年 {lab}：产量 {q:.1f} 万吨，d = {d_of(q):.3f}")

    # 面积调查口径：上年统计局面积 × (1 + 调查同比)
    sv = pd.read_csv(ROOT / "data" / "input" / "xinjiang_area_surveys.csv")
    sv = sv[(sv["org"] == "国家棉花市场监测系统") & (sv["survey_type"] == "实播")].dropna(subset=["xj_area_yoy_pct"]).set_index("year")
    rows = []
    for y, r in sv.iterrows():
        yoy = r["xj_area_yoy_pct"] / 100
        if y <= Y1:
            a_prev, trend_y, sg, q = nbs.at[y - 1, "area_khm2"], nbs.at[y, "yield_kg_per_ha"] / (1 + cal.at[y, "yield_anom"]), sig.at[y], nbs.at[y, "output_10kt"]
            actual_yoy = nbs.at[y, "area_khm2"] / a_prev - 1
        else:
            a_prev, trend_y, sg, q, actual_yoy = a25, tr26, s26, np.nan, np.nan
        row = {"year": y, "publish_date": r["publish_date"], "survey_area_yoy": round(yoy, 4), "nbs_area_yoy": round(actual_yoy, 4),
               "output_10kt": q, "d_actual": round(d_of(q), 4) if q == q else np.nan}
        for lab, qq in (("上年面积", a_prev * trend_y * (1 + sg) / 1e4), ("调查面积", a_prev * (1 + yoy) * trend_y * (1 + sg) / 1e4)):
            row[f"Q_趋势＋遥感（{lab}）"] = round(qq, 1)
            row[f"d_趋势＋遥感（{lab}）"] = round(d_of(qq), 4)
            row[f"d_err_趋势＋遥感（{lab}）"] = round(d_of(qq) - d_of(q), 4) if q == q else np.nan
        rows.append(row)
    v = pd.DataFrame(rows)
    v.to_csv(OUT / "subsidy_ratio_survey.csv", index=False)
    print("\n面积调查口径（实播面积同比 × 上年统计局面积）：")
    print(v.to_string(index=False))


if __name__ == "__main__":
    main()
