#!/usr/bin/env bash
# 离线复现：从仓库里已有的 GEE 导出表和年鉴表出发，重跑全部分析，再和 expected/ 里的参考结果比对。
# 不需要 GEE 账号，几十秒跑完。
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p logs
PY=${PYTHON:-python3}

for s in 12_rs_anomaly 13_rs_calibrate 18_permutation_test 14_yearbook_county \
         15_county_validation 16_county_diagnostics 17_rs_leadtime 41_subsidy_ratio; do
  echo "==> code/$s.py"
  "$PY" "code/$s.py" > "logs/$s.log" 2>&1 || { echo "失败，见 logs/$s.log"; exit 1; }
done
"$PY" check_results.py
