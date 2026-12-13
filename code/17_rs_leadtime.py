"""研究一补充：遥感信号最早什么时候能用？

主模型（code/13 的 M3）用 7–8 月的 Sentinel-2 植被指数和高温度日，9 月初可得。
这里只用 7 月的植被指数（8 月初可得，比主模型早一个月），用同样的留一法评估，看提前一个月要付出多少精度。
7 月单月的高温度日没有单独提取（现有气象指标是 7–8 月合计），所以 7 月模型只有植被一个变量。
置换检验与 code/18 相同：把单产异常的年份顺序打乱 5,000 次，看留一预测误差不高于实际值的比例。

输出：data/processed/rs/leadtime.csv
"""

import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RS = ROOT / "data" / "processed" / "rs"
spec = importlib.util.spec_from_file_location("c13", ROOT / "code" / "13_rs_calibrate.py")
c13 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c13)
RNG = np.random.default_rng(20261109)
B = 5000
MODELS = {
    "只用趋势": (None, "—"),
    "7 月植被指数": (["z_s2jul_ndvi_mean"], "8 月初"),
    "7–8 月植被指数": (["z_s2_ndvi_mean"], "9 月初"),
    "7–8 月植被指数＋高温度日（主模型）": (["z_s2_ndvi_mean", "z_hdd_35"], "9 月初"),
}


def loo_rmse(X, y):
    loo = np.array([np.r_[1, X[i]] @ c13.ols(np.delete(X, i, 0), np.delete(y, i)) for i in range(len(y))])
    return float(np.sqrt(np.mean((y - loo) ** 2))), loo


def main():
    tab = pd.read_csv(RS / "calibration_xinjiang.csv").set_index("year")
    d = tab[(tab.index >= 2017) & (tab.index <= c13.BASE1)].dropna(subset=["z_s2jul_ndvi_mean", "z_s2_ndvi_mean", "z_hdd_35", "yield_anom"])
    y = d["yield_anom"].to_numpy()
    rows, preds = [], {"year": d.index, "yield_anom": y}
    for name, (cols, avail) in MODELS.items():
        if cols is None:
            rows.append({"model": name, "available": avail, "n": len(y), "loo_rmse_pct": round(float(np.sqrt(np.mean(y ** 2))) * 100, 2)})
            continue
        X = d[cols].to_numpy()
        rmse, loo = loo_rmse(X, y)
        perm = np.array([loo_rmse(X, RNG.permutation(y))[0] for _ in range(B)])
        preds[name] = loo.round(4)
        rows.append({"model": name, "available": avail, "n": len(y), "loo_rmse_pct": round(rmse * 100, 2),
                     "loo_corr": round(float(np.corrcoef(loo, y)[0, 1]), 3),
                     "sign_hit": f"{int(np.sum(np.sign(loo) == np.sign(y)))}/{len(y)}",
                     "perm_p": round(float((np.sum(perm <= rmse) + 1) / (B + 1)), 4),
                     "pred_2026_pct": round(float(np.r_[1, tab.loc[2026, cols].to_numpy(float)] @ c13.ols(X, y)) * 100, 2)})
    out = pd.DataFrame(rows)
    out.to_csv(RS / "leadtime.csv", index=False)
    pd.set_option("display.width", 200)
    print(out.to_string(index=False))
    print(pd.DataFrame(preds).round(4).to_string(index=False))
    print("7 月与 7–8 月植被 z 值的相关：", round(float(np.corrcoef(d["z_s2jul_ndvi_mean"], d["z_s2_ndvi_mean"])[0, 1]), 3))


if __name__ == "__main__":
    main()
