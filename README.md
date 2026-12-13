# 用卫星遥感提前估计新疆棉花单产

这个仓库是我们一项新疆棉花风险管理研究里**遥感部分**的全部代码和数据。问题很朴素：每年 9 月初，新疆棉花还没收、
统计局 12 月才公布产量，这时候能不能从卫星上看出“今年新疆棉花整体是好是坏”？

我们的答案是能，但只能看全疆，看不准每个县。主模型用 2017—2025 年的数据做逐年留一验证，单产预测误差是
**2.58%**，只用历史趋势外推是 3.90%；把年份顺序随机打乱 5,000 次做置换检验，p = 0.0016。
县级验证没有通过，原因我们排查过，写在下面。

![2026 年 7—8 月新疆 7 个棉花主产地州耕地上的 Sentinel-2 NDVI](docs/img/ndvi_map_2026.jpg)

*2026 年 7—8 月 Sentinel-2 NDVI 峰值。左：7 个主产地州，耕地占比不低于 30% 的 200 米格子；右：阿克苏—阿瓦提棉区样区，20 米。*

---

## 先说怎么复现（不需要任何账号）

仓库里已经放好了从 Google Earth Engine 导出的县级遥感指标表，所以复现分析结果只需要本地 Python：

```bash
git clone https://github.com/shanyuzhang/xinjiang-cotton-rs.git
cd xinjiang-cotton-rs
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
./run_all.sh
```

`run_all.sh` 依次跑完全部分析，最后用 `check_results.py` 把结果和 `expected/` 里的参考结果逐个比对，并打印关键数字：

```
关键数字（主模型：Sentinel-2 7–8 月 NDVI + 高温度日，2017–2025 年）
  留一预测误差（RMSE）        2.58%    报告：2.58%
  只用趋势的误差              3.90%    报告：3.90%
  方向命中                    8/9      报告：8/9
  置换检验 p 值               0.0016    报告：p < 0.01
  2026 年单产偏离预测         -2.4%    报告：-2.4%
  补贴保障比例 d 的误差        3.1 → 2.3 个百分点    报告：3.1 → 2.3
```

全部一致时退出码是 0。我们在 macOS、Python 3.12（numpy 1.26、pandas 2.3）上得到的结果和这里逐字节相同。
pandas 3 下我们修过一处写法上的不兼容，新版本应该也能跑，跑不通请开 issue。

想从卫星影像开始、自己重新取一遍数据，看下面的第一部分和 [docs/GEE_SETUP.md](docs/GEE_SETUP.md)。

---

## 整条流程

```
 第一部分：在 Google Earth Engine 上取数（需要 GEE 账号，可选）
   10_gee_county_index.py   Sentinel-2 / MODIS / ERA5-Land → 县 × 年的指标表      → data/processed/rs/rs_county_year_raw.csv  ✔ 已附
   11_county_crosswalk.py   geoBoundaries 拼音县名 → 中文县名、所属地州            → data/processed/rs/county_crosswalk.csv    ✔ 已附
                            （耕地面积表 county_cropland_area.csv 也由 10 号脚本导出）                                       ✔ 已附

 第二部分：本地分析（run_all.sh 跑的就是这些）
   12_rs_anomaly.py         县级指标 → 留一法去趋势的 z 值，按耕地面积汇总成全疆序列
   13_rs_calibrate.py       全疆单产异常 ~ 遥感 z 值，逐年留一验证，比较 5 个模型          ← 2.58% 出自这里
   18_permutation_test.py   置换检验                                                    ← p = 0.0016
   17_rs_leadtime.py        只用 7 月数据（8 月初就能算）要损失多少精度
   14_yearbook_county.py    从《新疆统计年鉴》提取分县棉花面积、产量
   15_county_validation.py  县级验证
   16_county_diagnostics.py 县级验证为什么失败：逐项排查
   41_subsidy_ratio.py      用遥感单产预估全疆总产，进而预估补贴保障比例 d

 第三部分：出图（需要 GEE 账号，可选）
   65_ndvi_map.py           上面那张 NDVI 地图
```

### 数据口径

| 数据 | 来源 | 用在哪 |
|---|---|---|
| Sentinel-2 L1C（`COPERNICUS/S2_HARMONIZED`）+ 云概率 | 欧空局，经 GEE | 7—8 月 NDVI（红光 B4、近红外 B8，10 米） |
| MODIS MOD13Q1 | NASA，经 GEE | 2010 年起的 250 米 NDVI，长序列对照 |
| ERA5-Land 日数据 | ECMWF，经 GEE | 7—8 月日最高温 ≥ 35℃ 的天数和累计度日 |
| ESA WorldCover 2021 | 欧空局，经 GEE | 耕地掩膜（编码 40） |
| geoBoundaries ADM2 | geoBoundaries，经 GEE | 县界 |
| 新疆棉花面积、单产、产量 | 国家统计局年度公告 | 模型的因变量（全疆单产） |
| 分县棉花面积、产量 | 《新疆统计年鉴》2018—2024 年版 | 县级验证 |
| 新疆棉花实播面积调查 | 国家棉花市场监测系统（公开转载） | 9 月初修正当年面积 |

几个可能会让人疑惑的选择：

- **用 L1C（大气层顶反射率）而不是 L2A（地表反射率）**。新疆 2017—2018 年的 L2A 在 GEE 里不全，为了各年口径一致统一用 L1C。
- **只用耕地掩膜，没有识别棉田**。WorldCover 的耕地类里混有小麦、玉米。7 个主产地州棉花占比高，全疆汇总时这点影响不大，
  但到县一级就成了问题（见下）。
- **为什么是 10 米的 Sentinel-2，不用亚米级商业影像**。我们要的是全疆、逐年、口径一致的信号，覆盖范围和历史存档比清晰度要紧。
  新疆条田大，10 米像元已经能落在地块内部。
- **模型就是两个变量的线性回归**（植被 z 值、高温 z 值）。校准样本只有 9 个年度，再复杂的模型都会过拟合。

### 关于县级验证

全疆能测准，县级不行：35 个棉花县、2017—2023 年，同一年内各县的预测和实际几乎不相关。16 号脚本逐项排查后，主要原因是
**两边口径对不上**：遥感的县界里包含兵团团场的耕地，年鉴的县级数字不含兵团；耕地掩膜又混入了非棉作物。
所以这套信号只适合全疆总量，不适合做县级预警。

### 用遥感估补贴比例 d

2026—2028 年新疆棉花目标价格补贴按固定产量 510 万吨发放，约九成按交售量分配，所以每吨实际拿到的比例约为
d = 0.9 × 510 ÷ 当年产量。产量 12 月才公布，41 号脚本试的是 9 月初能不能先估出来：总产 = 面积 × 单产，
单产用遥感，面积用上年统计局数加 6 月底实播面积调查的同比修正。面积已知时，叠加遥感单产能把 d 的误差从
3.1 个百分点降到 2.3 个百分点。面积这一环是短板：能核对到原文的实播面积调查只有 3 年。

---

## 仓库里有什么

```
code/                  全部脚本，编号即运行顺序；ee_project.py 负责读取 GEE 项目 ID
data/raw/ext/          统计局新疆棉花面积、单产、产量（2010—2025）
data/raw/yearbook/     《新疆统计年鉴》2018—2023 年版里用到的三张农业表（Excel 原表）
data/input/            2024 年版年鉴的人工读数（原书只有扫描 PDF）、实播面积调查记录（每条附来源网址）
data/processed/rs/     GEE 导出的县级指标表、耕地面积、县名对照表 —— 离线复现的起点
expected/              参考结果，check_results.py 用它比对
docs/GEE_SETUP.md      怎么在自己电脑上用 GEE
AGENTS.md              给 AI 编程助手看的复现说明
```

2024 年版年鉴原书是 243 MB 的扫描 PDF，没有放进来；我们人工读出的棉花数据在 `data/input/yearbook2024_cotton_manual.csv`，
读数时做了三项核对（各县加总等于地州合计、全疆合计等于统计局公告、产量 ÷ 面积等于单产表），写在 14 号脚本开头。

## 从头取数

看 [docs/GEE_SETUP.md](docs/GEE_SETUP.md)。简单说：注册 GEE、设好 `EE_PROJECT` 环境变量，然后

```bash
python code/10_gee_county_index.py submit     # 提交后台任务，GEE 上跑几十分钟
python code/10_gee_county_index.py status     # 看进度
python code/10_gee_county_index.py collect    # 读回结果，写 data/processed/rs/rs_county_year_raw.csv
python code/11_county_crosswalk.py            # 县名对照
./run_all.sh
```

重新取数的结果会和我们附的表有细小差别：欧空局会对历史影像做重处理，GEE 的数据集也会更新。主结论应该不受影响，
但不能指望逐字节一致。

## 许可

代码以 MIT 许可发布。`data/` 下的表是我们从公开数据整理、汇总而来，使用时请同时遵守原数据的条款：
Sentinel-2 和 WorldCover 来自 Copernicus（免费开放，需注明来源），MODIS 来自 NASA，ERA5-Land 来自 Copernicus 气候变化服务，
geoBoundaries 为 CC BY 4.0，统计数据来自国家统计局和新疆维吾尔自治区统计局。

地图里的县界来自 geoBoundaries，只画了 7 个地州，没有画国界，属示意性质。
