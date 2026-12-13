"""把重跑得到的结果和 expected/ 里的参考结果逐个比对，并打印报告里引用的几个关键数字。

比对规则：同名 CSV 的行列必须一致，数值允许 1e-6 的相对误差（不同机器的浮点差异），文字必须完全一致。
全部通过时退出码为 0，任何一处不一致退出码为 1，方便脚本或 agent 判断。
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
EXP = ROOT / "expected"
GOT = ROOT / "data" / "processed"


def same(a, b):
    if a.shape != b.shape or list(a.columns) != list(b.columns):
        return False
    for c in a.columns:
        x, y = a[c], b[c]
        if pd.api.types.is_numeric_dtype(x) and pd.api.types.is_numeric_dtype(y):
            if not np.allclose(x.to_numpy(float), y.to_numpy(float), rtol=1e-6, atol=1e-9, equal_nan=True):
                return False
        elif not x.fillna("<NA>").astype(str).equals(y.fillna("<NA>").astype(str)):
            return False
    return True


def main():
    ok = True
    for f in sorted(EXP.rglob("*.csv")):
        rel = f.relative_to(EXP)
        g = GOT / rel
        if not g.exists():
            print(f"缺少   {rel}")
            ok = False
            continue
        match = same(pd.read_csv(f), pd.read_csv(g))
        ok &= match
        print(f"{'一致' if match else '不一致'}   {rel}")

    cal = pd.read_csv(GOT / "rs" / "calibration_summary.csv").set_index("model").loc["M3_s2_hdd"]
    perm = pd.read_csv(GOT / "rs" / "permutation_rs.csv").set_index("model").loc["M3_s2_hdd"]
    sub = pd.read_csv(GOT / "scheme" / "subsidy_ratio_summary.csv").set_index("forecast")
    print("\n关键数字（主模型：Sentinel-2 7–8 月 NDVI + 高温度日，2017–2025 年）")
    print(f"  留一预测误差（RMSE）        {cal['loo_rmse']:.2%}    报告：2.58%")
    print(f"  只用趋势的误差              {cal['trend_only_rmse']:.2%}    报告：3.90%")
    print(f"  方向命中                    {cal['loo_sign_hit']}      报告：8/9")
    print(f"  置换检验 p 值               {perm['p_value']:.4f}    报告：p < 0.01")
    print(f"  2026 年单产偏离预测         {cal['pred_2026']:+.1%}    报告：-2.4%")
    r = sub.loc["趋势＋遥感（当年面积）"]
    t = sub.loc["趋势（当年面积）"]
    print(f"  补贴保障比例 d 的误差        {t['d_rmse_pp']:.1f} → {r['d_rmse_pp']:.1f} 个百分点    报告：3.1 → 2.3")
    print("\n全部一致" if ok else "\n有不一致的文件，见上")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
