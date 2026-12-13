"""给 GEE 县界（geoBoundaries ADM2，拼音县名）配上中文县名和所属地州，方便和统计年鉴合并。

geoBoundaries 的拼音有系统性错误（如“苏”拼成 shu、“什”拼成 shen、“子”拼成 zhi），
自动模糊匹配错误率太高，所以这里逐县人工对照，再用两种方式复核：
  1. 把中文名转成拼音（考虑多音字，并把 sh/s、zh/z、ch/c 视为相同），与 geoBoundaries 名称比较；
  2. 输出每个县的中心点经纬度，便于对照地图核实。
这套边界年代较早：库车、沙湾已改设为市，哈密市、吐鲁番市、米泉市已改为区，
石河子以外的兵团城市（阿拉尔、图木舒克、五家渠等）没有单列，它们的耕地落在所在县的边界内。

输出：data/processed/rs/county_crosswalk.csv
"""

import itertools
import re
from pathlib import Path

import ee
import pandas as pd
from pypinyin import Style, pinyin

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "processed" / "rs"

# geoBoundaries 名称 → (中文名, 所属地州, 备注)
MAP = {
    "Aheqixian": ("阿合奇县", "克孜勒苏柯尔克孜自治州", ""),
    "Akeshushi": ("阿克苏市", "阿克苏地区", ""),
    "Aletaishi": ("阿勒泰市", "阿勒泰地区", ""),
    "Anketaoxian": ("阿克陶县", "克孜勒苏柯尔克孜自治州", ""),
    "Atushenshi": ("阿图什市", "克孜勒苏柯尔克孜自治州", ""),
    "Awatixian": ("阿瓦提县", "阿克苏地区", ""),
    "Bachuxian": ("巴楚县", "喀什地区", ""),
    "Baichengxian": ("拜城县", "阿克苏地区", ""),
    "Balikunhashakezizhixian": ("巴里坤哈萨克自治县", "哈密市", ""),
    "Bohuxian": ("博湖县", "巴音郭楞蒙古自治州", ""),
    "Boleshi": ("博乐市", "博尔塔拉蒙古自治州", ""),
    "Buerjinxian": ("布尔津县", "阿勒泰地区", ""),
    "Celexian": ("策勒县", "和田地区", ""),
    "Chabuchaerxibozuzizhixian": ("察布查尔锡伯自治县", "伊犁哈萨克自治州", ""),
    "Changjishi": ("昌吉市", "昌吉回族自治州", ""),
    "Erminxian": ("额敏县", "塔城地区", ""),
    "Fuhaixian": ("福海县", "阿勒泰地区", ""),
    "Fukangshi": ("阜康市", "昌吉回族自治州", ""),
    "Fuyunxian": ("富蕴县", "阿勒泰地区", ""),
    "Gongliuxian": ("巩留县", "伊犁哈萨克自治州", ""),
    "Habahexian": ("哈巴河县", "阿勒泰地区", ""),
    "Hamishi": ("哈密市", "哈密市", "今伊州区"),
    "Hebukesaiermengguzizhixian": ("和布克赛尔蒙古自治县", "塔城地区", ""),
    "Hejingxian": ("和静县", "巴音郭楞蒙古自治州", ""),
    "Heshuoxian": ("和硕县", "巴音郭楞蒙古自治州", ""),
    "Hetianshi": ("和田市", "和田地区", ""),
    "Hetianxian": ("和田县", "和田地区", ""),
    "Huochengxian": ("霍城县", "伊犁哈萨克自治州", "含霍尔果斯市"),
    "Hutubixian": ("呼图壁县", "昌吉回族自治州", ""),
    "Jiashixian": ("伽师县", "喀什地区", ""),
    "Jimunaixian": ("吉木乃县", "阿勒泰地区", ""),
    "Jimushaerxian": ("吉木萨尔县", "昌吉回族自治州", ""),
    "Jinghexian": ("精河县", "博尔塔拉蒙古自治州", ""),
    "Kelamayishi": ("克拉玛依市", "克拉玛依市", "地级市整体"),
    "Kepingxian": ("柯坪县", "阿克苏地区", ""),
    "Keshishi": ("喀什市", "喀什地区", ""),
    "Kuchexian": ("库车县", "阿克苏地区", "今库车市"),
    "Kuerleshi": ("库尔勒市", "巴音郭楞蒙古自治州", ""),
    "Kuitunshi": ("奎屯市", "伊犁哈萨克自治州", ""),
    "Luntaixian": ("轮台县", "巴音郭楞蒙古自治州", ""),
    "Luopuxian": ("洛浦县", "和田地区", ""),
    "Maigaitixian": ("麦盖提县", "喀什地区", ""),
    "Manashixian": ("玛纳斯县", "昌吉回族自治州", ""),
    "Minfengxian": ("民丰县", "和田地区", ""),
    "Miquanshi": ("米泉市", "乌鲁木齐市", "今米东区"),
    "Moyuxian": ("墨玉县", "和田地区", ""),
    "Muleihashakezizhixian": ("木垒哈萨克自治县", "昌吉回族自治州", ""),
    "Nilekexian": ("尼勒克县", "伊犁哈萨克自治州", ""),
    "Pishanxian": ("皮山县", "和田地区", ""),
    "Qiemoxian": ("且末县", "巴音郭楞蒙古自治州", ""),
    "Qinghexian": ("青河县", "阿勒泰地区", ""),
    "Qishanxian": ("鄯善县", "吐鲁番市", "拼音有误，按中心点位置判定"),
    "Qitaixian": ("奇台县", "昌吉回族自治州", ""),
    "Ruoqiangxian": ("若羌县", "巴音郭楞蒙古自治州", ""),
    "Shachexian": ("莎车县", "喀什地区", ""),
    "Shawanxian": ("沙湾县", "塔城地区", "今沙湾市"),
    "Shayaxian": ("沙雅县", "阿克苏地区", ""),
    "Shihezhishi": ("石河子市", "自治区直辖县级市", "兵团第八师"),
    "Shufuxian": ("疏附县", "喀什地区", ""),
    "Shulexian": ("疏勒县", "喀什地区", ""),
    "Tachengshi": ("塔城市", "塔城地区", ""),
    "Tashenkuergantajike": ("塔什库尔干塔吉克自治县", "喀什地区", ""),
    "Tekeshixian": ("特克斯县", "伊犁哈萨克自治州", ""),
    "Tulufanshi": ("吐鲁番市", "吐鲁番市", "今高昌区"),
    "Tuokexunxian": ("托克逊县", "吐鲁番市", ""),
    "Tuolixian": ("托里县", "塔城地区", ""),
    "Weilixian": ("尉犁县", "巴音郭楞蒙古自治州", ""),
    "Wenquanxian": ("温泉县", "博尔塔拉蒙古自治州", ""),
    "Wenshuxian": ("温宿县", "阿克苏地区", ""),
    "Wulumuqishi": ("乌鲁木齐市", "乌鲁木齐市", "市辖区合并"),
    "Wulumuqixian": ("乌鲁木齐县", "乌鲁木齐市", ""),
    "Wuqiaxian": ("乌恰县", "克孜勒苏柯尔克孜自治州", ""),
    "Wushenxian": ("乌什县", "阿克苏地区", ""),
    "Wushuxian": ("乌苏市", "塔城地区", ""),
    "Xinhexian": ("新和县", "阿克苏地区", ""),
    "Xinyuanxian": ("新源县", "伊犁哈萨克自治州", ""),
    "Yanqihuizuzizhixian": ("焉耆回族自治县", "巴音郭楞蒙古自治州", ""),
    "Yechengxian": ("叶城县", "喀什地区", ""),
    "Yingjishaxian": ("英吉沙县", "喀什地区", ""),
    "Yiningshi": ("伊宁市", "伊犁哈萨克自治州", ""),
    "Yiningxian": ("伊宁县", "伊犁哈萨克自治州", ""),
    "Yiwuxian": ("伊吾县", "哈密市", ""),
    "Yuepuhuxian": ("岳普湖县", "喀什地区", ""),
    "Yuminxian": ("裕民县", "塔城地区", ""),
    "Yutianxian": ("于田县", "和田地区", ""),
    "Zepuxian": ("泽普县", "喀什地区", ""),
    "Zhaoshuxian": ("昭苏县", "伊犁哈萨克自治州", ""),
}


# 拼音复核不一致、但已按中心点经纬度与该县实际位置核对无误的县
LOCATION_VERIFIED = {"Chabuchaerxibozuzizhixian", "Anketaoxian", "Qishanxian", "Keshishi",
                     "Tashenkuergantajike", "Wushuxian", "Erminxian", "Weilixian"}


def norm(s):
    s = re.sub(r"[^a-z]", "", s.lower())
    for a, b in (("zh", "z"), ("ch", "c"), ("sh", "s")):
        s = s.replace(a, b)
    return s


def pinyin_variants(cn, limit=64):
    readings = pinyin(cn, style=Style.NORMAL, heteronym=True)
    combos = itertools.islice(itertools.product(*readings), limit)
    return {norm("".join(c)) for c in combos}


def main():
    from ee_project import project
    ee.Initialize(project=project())
    adm1 = ee.FeatureCollection("WM/geoLab/geoBoundaries/600/ADM1")
    xj = adm1.filter(ee.Filter.stringContains("shapeName", "Xinjiang")).geometry()
    adm2 = ee.FeatureCollection("WM/geoLab/geoBoundaries/600/ADM2")
    sel = (adm2.map(lambda f: f.set("in_xj", xj.contains(f.geometry().centroid(1000), 1000)))
           .filter(ee.Filter.eq("in_xj", True))
           .map(lambda f: f.set("lon_lat", f.geometry().centroid(1000).coordinates())))
    info = sel.select(["shapeID", "shapeName", "lon_lat"]).getInfo()["features"]

    rows = []
    for f in info:
        p = f["properties"]
        name = p["shapeName"]
        cn, pref, note = MAP.get(name, ("", "", "未对照"))
        ok = norm(name) in pinyin_variants(cn) if cn else False
        rows.append({"shapeID": p["shapeID"], "shapeName": name, "name_cn": cn, "prefecture_cn": pref,
                     "note": note, "lon": round(p["lon_lat"][0], 3), "lat": round(p["lon_lat"][1], 3),
                     "pinyin_check": "一致" if ok else "不一致，已按位置核对" if name in LOCATION_VERIFIED else "不一致"})
    cw = pd.DataFrame(rows).sort_values(["prefecture_cn", "name_cn"])
    OUT.mkdir(parents=True, exist_ok=True)
    cw.to_csv(OUT / "county_crosswalk.csv", index=False, encoding="utf-8-sig")
    print(f"{len(cw)} 个县；未对照 {(cw['name_cn'] == '').sum()} 个；拼音复核一致 {(cw['pinyin_check'] == '一致').sum()} 个")
    print(cw[cw["pinyin_check"] != "一致"][["shapeName", "name_cn", "prefecture_cn", "lon", "lat", "pinyin_check"]].to_string(index=False))
    missing = set(MAP) - set(cw["shapeName"])
    if missing:
        print("对照表里有、边界里没有：", missing)


if __name__ == "__main__":
    main()
