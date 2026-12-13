"""从《新疆统计年鉴》提取各县（市）棉花播种面积、产量、单产，用于遥感指标的县级验证。

来源：data/raw/yearbook/
  2018、2020–2023 年版：Excel 原表（第 12 篇农业：各地、州、市、县(市)农作物播种面积 / 主要农产品产量 / 农作物单位面积产量）
    - 每本年鉴登上一年的数据；2020 年版同时登了 2018 年和 2019 年两年的表
    - 2019 年版的三张表与 2018 年版逐格相同（表头也写 2017 年），按重复文件处理
  2024 年版（2023 年数据）：只有扫描版 PDF，没有文字层。第 12-12、12-14、12-15 表（PDF 第 259–270 页）
    的棉花列逐个人工读出，存于 data/input/yearbook2024_cotton_manual.csv，并做了三项核对：
    各县加总 = 地州合计；全疆合计 = 统计局公告（2,369.3 千公顷、511.2 万吨）；产量 ÷ 面积 = 单产表。
口径：县级数字不含兵团（兵团单列一行“生产建设兵团”，部分年份没有），“总计”含兵团。
单位：面积 千公顷；产量 吨；单产 公斤/公顷（单产 = 产量 ÷ 面积，单产表的值只用来核对）。
另取农作物总播种面积（crop_area_kha，2017–2022），用于估计县界内地方耕地与兵团耕地的比重。

输出：data/processed/rs/yearbook_county_cotton.csv（年份 × 地区，长表）
"""

import glob
import re
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "yearbook"
OUT = ROOT / "data" / "processed" / "rs"

KIND = {"农作物播种面积": "area_kha", "主要农产品产量": "prod_t", "农作物单位面积产量": "yield_tab"}
PREFECTURES = {"总计", "乌鲁木齐市", "伊犁哈萨克自治州", "塔城地区", "阿勒泰地区", "克拉玛依市", "博尔塔拉蒙古自治州",
               "昌吉回族自治州", "哈密市", "吐鲁番市", "巴音郭楞蒙古自治州", "阿克苏地区", "克孜勒苏柯尔克孜自治州",
               "喀什地区", "和田地区", "生产建设兵团", "自治区直辖县级行政单位"}


def clean(x):
    return re.sub(r"\s", "", str(x)) if pd.notna(x) else ""


def parse_table(path, crop="棉花"):
    v = pd.read_excel(path, header=None)
    head = v.iloc[:8].map(clean)
    year = int(re.search(r"(20\d\d)年", " ".join(head.iloc[:4].to_numpy().ravel())).group(1))
    col = next(c for r in range(8) for c in range(v.shape[1]) if head.iat[r, c].startswith(crop))
    rows, started = [], False
    for r in range(v.shape[0]):
        name = clean(v.iat[r, 0]).lstrip("#")
        if name == "总计":
            started = True
        if not started:
            continue
        if not name or name.startswith("地区") or name.startswith("注"):
            break                                   # 2021 年版的第二段表从“地区”重新开始
        val = pd.to_numeric(v.iat[r, col], errors="coerce")
        rows.append((year, name, val))
    return year, pd.DataFrame(rows, columns=["year", "name", "value"])


def from_excel():
    frames, seen, log = [], {}, []
    for ed_dir in sorted(RAW.iterdir()):
        if not ed_dir.is_dir():
            continue
        ed = int(re.search(r"(20\d\d)", ed_dir.name.replace("%E5%B9%B4%E9%89%B4", "")).group(1))
        for f in sorted(glob.glob(str(ed_dir / "**" / "*"), recursive=True)):
            m = re.search(r"县\(市\)(农作物播种面积|主要农产品产量|农作物单位面积产量)", f)
            if not m or "特色" in f:
                continue
            kind = KIND[m.group(1)]
            year, t = parse_table(f)
            key = (year, kind)
            if key in seen:
                same = seen[key]["value"].fillna(-1).to_numpy().tolist() == t["value"].fillna(-1).to_numpy().tolist()
                log.append(f"{ed} 年版 {kind} {year} 年：与 {seen[key]['ed'].iat[0]} 年版{'相同，跳过' if same else '不同！保留先读到的'}")
                continue
            t["kind"], t["ed"] = kind, ed
            seen[key] = t
            frames.append(t)
            if kind == "area_kha":                      # 农作物总播种面积：用来估计县界内地方耕地的比重（兵团口径诊断）
                _, tt = parse_table(f, crop="农作物")
                tt["kind"], tt["ed"] = "crop_area_kha", ed
                frames.append(tt)
    return pd.concat(frames), log


def main():
    ex, log = from_excel()
    wide = ex.pivot_table(index=["year", "name"], columns="kind", values="value", aggfunc="first").reset_index()
    wide["source"] = wide["year"].map(lambda y: f"新疆统计年鉴{y + 1}（Excel）")
    man = pd.read_csv(ROOT / "data" / "input" / "yearbook2024_cotton_manual.csv")
    man["year"], man["source"] = 2023, "新疆统计年鉴2024（扫描 PDF，人工读数）"
    man = man.rename(columns={"yield_kgha": "yield_tab"})
    # 2024 年版温宿县与库车市两行的数据疑似印反：2017–2022 年温宿 34–40、库车 110–123 千公顷，
    # 2023 年印成温宿 115.3、库车 32.4。三张表彼此一致（同一处错误），这里按历年规模对调回来，并在 source 中注明。
    sw = man["name"].isin(["温宿县", "库车市"])
    man.loc[sw, "name"] = man.loc[sw, "name"].map({"温宿县": "库车市", "库车市": "温宿县"})
    man.loc[sw, "source"] += "；温宿县与库车市两行对调（原表疑似印反）"
    d = pd.concat([wide, man], ignore_index=True)
    d["yield_kgha"] = d["prod_t"] / d["area_kha"]           # 吨/千公顷 = 公斤/公顷
    d["is_prefecture"] = d["name"].isin(PREFECTURES)
    d = d[["year", "name", "is_prefecture", "area_kha", "prod_t", "yield_kgha", "yield_tab", "crop_area_kha", "source"]]
    d.to_csv(OUT / "yearbook_county_cotton.csv", index=False)

    print("\n".join(log))
    # 核对 1：全疆总计与统计局公告
    nbs = pd.read_csv(ROOT / "data" / "raw" / "ext" / "nbs_xinjiang_cotton.csv")
    print(nbs.columns.tolist())
    tot = d[d["name"] == "总计"].set_index("year")[["area_kha", "prod_t", "yield_kgha"]]
    print("\n总计：\n", tot.round(1).to_string())
    # 核对 2：单产 = 产量 ÷ 面积，与单产表比较（面积小的县四舍五入误差大，只看面积 ≥ 1 千公顷）
    c = d[(d["area_kha"] >= 1) & d["yield_tab"].notna()]
    dev = (c["yield_kgha"] / c["yield_tab"] - 1).abs()
    print(f"\n单产核对：{len(c)} 个县年，偏差中位数 {dev.median():.4f}，最大 {dev.max():.4f}")
    print(c.loc[dev > 0.02, ["year", "name", "area_kha", "prod_t", "yield_kgha", "yield_tab"]].to_string())
    # 核对 3：地方各县合计 + 兵团 ≈ 总计（只能粗看，因为地州行与县行混在一起）
    county = d[~d["is_prefecture"]].groupby("year")["area_kha"].sum()
    bt = d[d["name"] == "生产建设兵团"].set_index("year")["area_kha"]
    print("\n县级合计 / 兵团 / 总计（千公顷）：")
    print(pd.DataFrame({"县级合计": county, "兵团": bt, "总计": tot["area_kha"]}).round(1).to_string())


if __name__ == "__main__":
    main()
