"""置换检验：遥感模型的留一误差是不是碰巧得来的。

做法：把全疆单产异常在年份之间随机打乱 5,000 次，每次重新做留一回归，算留一误差；
看实际误差在打乱后的分布里排第几。p 值 = (打乱后误差 ≤ 实际误差的次数 + 1) / (5,000 + 1)。

这段代码原本放在主项目的稳健性脚本里，排在一组回测重抽样之后，和它共用同一个随机数生成器。
为了让这里的 p 值和报告完全一致，先按原顺序“空抽”同样多次（5,000 次、每次从 7 个产季里有放回抽 7 个），
再做置换。去掉这一步，p 值会在小数点后第四位上略有不同，结论不变。

输入：data/processed/rs/calibration_xinjiang.csv（code/13 的输出）
输出：data/processed/rs/permutation_rs.csv
"""

import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RS = ROOT / "data" / "processed" / "rs"
B = 5000
SEED = 20261106
N_SEASONS = 7          # 主项目回测里的产季数，只用来复现随机数序列

spec = importlib.util.spec_from_file_location("cal", ROOT / "code" / "13_rs_calibrate.py")
cal = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cal)


def main():
    rng = np.random.default_rng(SEED)
    for _ in range(B):                      # 复现原脚本中排在前面的重抽样所消耗的随机数
        rng.choice(np.arange(N_SEASONS), N_SEASONS, replace=True)
    tab = pd.read_csv(RS / "calibration_xinjiang.csv").set_index("year")
    rows = []
    for name in ("M1_modis", "M2_s2", "M3_s2_hdd"):
        cols = cal.MODELS[name]
        d = tab.dropna(subset=cols + ["yield_anom"])
        d = d[(d.index >= cal.BASE0) & (d.index <= cal.BASE1)]
        X, y = d[cols].to_numpy(), d["yield_anom"].to_numpy()

        def loo_rmse(yy):
            pred = np.array([np.r_[1, X[i]] @ cal.ols(np.delete(X, i, 0), np.delete(yy, i)) for i in range(len(yy))])
            return np.sqrt(np.mean((yy - pred) ** 2))

        actual = loo_rmse(y)
        perm = np.array([loo_rmse(rng.permutation(y)) for _ in range(B)])
        rows.append({"model": name, "n": len(y), "loo_rmse": round(actual, 4),
                     "perm_median": round(float(np.median(perm)), 4),
                     "p_value": round(float((np.sum(perm <= actual) + 1) / (B + 1)), 4)})
    out = pd.DataFrame(rows)
    out.to_csv(RS / "permutation_rs.csv", index=False)
    print(out.to_string(index=False))


if __name__ == "__main__":
    main()
