"""展示用地图：7 个棉花主产地州耕地上的 Sentinel-2 NDVI（2026 年 7–8 月峰值）。

口径与第四章一致（直接调用 code/10 的函数）：
  - Sentinel-2 L1C（COPERNICUS/S2_HARMONIZED）+ 云概率去云，NDVI 取 7 月 1 日至 8 月 31 日的 90% 分位（峰值）；
  - 耕地掩膜：ESA WorldCover 2021 耕地类（编码 40），只在耕地像元上算 NDVI；
  - 7 个地州：阿克苏、喀什、巴州、塔城、昌吉、博州、石河子（county_crosswalk.csv 的地州归属）。

导出两张栅格（GEE 后台任务写成资产，再分块下载到本地）：
  overview：7 个地州范围，200 米。NDVI 直接在 200 米上合成；另一波段是耕地占比（由 WorldCover 10 米像元算）。
            出图时只给耕地占比 ≥ 30% 的格子着色。
            （曾试过先在 10 米耕地像元上算再聚合到 250 米，范围太大，GEE 报 User memory limit exceeded。）
  inset：阿克苏—阿瓦提棉区一块约 55 × 45 公里的样区，20 米，能看清单块条田。

画图（图内不放标题）：左为全景，耕地格子按 NDVI 着色，非耕地留白，县界细灰线、地州界深灰线；
右为样区放大。另出一张只有全景的版本，方便单独放一页 PPT。

只画 7 个地州的县界，不画国界和新疆外轮廓；边界来自 geoBoundaries，属示意性质。

用法：
  python3 code/65_ndvi_map.py submit    提交导出任务
  python3 code/65_ndvi_map.py status    查看进度
  python3 code/65_ndvi_map.py fetch     下载栅格和县界到 data/processed/rs/map/
  python3 code/65_ndvi_map.py plot      出图到 figures/
"""

import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "processed" / "rs" / "map"
FIG = ROOT / "figures"
PPT = FIG
YEAR = 2026
PREFS = ["阿克苏地区", "喀什地区", "巴音郭楞蒙古自治州", "塔城地区", "昌吉回族自治州", "博尔塔拉蒙古自治州", "自治区直辖县级市"]
PREF_SHORT = {"阿克苏地区": "阿克苏", "喀什地区": "喀什", "巴音郭楞蒙古自治州": "巴州", "塔城地区": "塔城",
              "昌吉回族自治州": "昌吉", "博尔塔拉蒙古自治州": "博州", "自治区直辖县级市": "石河子"}
OV_SCALE, IN_SCALE = 200, 20
CROP_MIN = 0.30                               # 全景图只给耕地占比不低于 30% 的格子着色
INSET = [80.25, 40.30, 80.90, 40.72]          # 阿克苏—阿瓦提棉区（经度、纬度范围）


def ee_init():
    from ee_project import init
    return init()


def folder():
    from ee_project import asset_folder
    return asset_folder()


def gee_mod():
    spec = importlib.util.spec_from_file_location("g", ROOT / "code" / "10_gee_county_index.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def counties(ee):
    cw = pd.read_csv(ROOT / "data" / "processed" / "rs" / "county_crosswalk.csv", encoding="utf-8-sig")
    cw = cw[cw["prefecture_cn"].isin(PREFS)]
    fc = ee.FeatureCollection("WM/geoLab/geoBoundaries/600/ADM2").filter(ee.Filter.inList("shapeID", cw["shapeID"].tolist()))
    return fc, cw


def images(ee):
    g = gee_mod()
    fc, _ = counties(ee)
    region = fc.geometry().bounds(1000)
    crop = g.cropland()
    ndvi_all = (g.s2_collection(region, f"{YEAR}-07-01", f"{YEAR}-09-01").select("ndvi")
                .reduce(ee.Reducer.percentile([90])).rename("ndvi"))
    ndvi = ndvi_all.updateMask(crop)
    proj10 = ee.Projection("EPSG:4326").atScale(10)
    ov_ndvi = ndvi_all                         # 在导出尺度（200 米）上直接合成
    frac = (crop.unmask(0).setDefaultProjection(proj10).reduceResolution(ee.Reducer.mean(), maxPixels=1024)
            .reproject(ee.Projection("EPSG:4326").atScale(OV_SCALE)).rename("crop_frac"))
    # 存成整数以减小体积：NDVI × 10000，耕地占比 × 1000；无数据记 -1
    ov = ov_ndvi.multiply(10000).addBands(frac.multiply(1000)).round().toInt16().unmask(-1).clip(fc.geometry())
    box = ee.Geometry.Rectangle(INSET)
    ins = ndvi.multiply(10000).round().toInt16().unmask(-1).addBands(crop.unmask(0).toInt16().rename("crop")).clip(box)
    return {"overview": (ov, region, OV_SCALE), "inset": (ins, box, IN_SCALE)}


def submit():
    ee = ee_init()
    g = gee_mod()
    g.ensure_folder(folder())
    for name, (img, region, scale) in images(ee).items():
        asset = f"{folder()}/ndvimap_{name}_{YEAR}"
        try:
            ee.data.getAsset(asset)
            print("已存在，跳过", asset)
            continue
        except ee.EEException:
            pass
        t = ee.batch.Export.image.toAsset(image=img, description=f"xj_ndvimap_{name}", assetId=asset, region=region,
                                          scale=scale, crs="EPSG:4326", maxPixels=1e10)
        t.start()
        print("已提交", name)


def status():
    ee = ee_init()
    for t in ee.data.getTaskList()[:20]:
        if t.get("description", "").startswith("xj_ndvimap"):
            print(f"{t['description']:<24} {t['state']} {t.get('error_message', '')[:120]}")


def fetch_raster(ee, asset, out):
    """按块用 computePixels 读回整张资产（单次请求有大小上限）。"""
    info = ee.data.getAsset(asset)
    img = ee.Image(asset)
    bands = [b["id"] for b in info["bands"]]
    tf = info["bands"][0]["grid"]["affineTransform"]
    W, H = info["bands"][0]["grid"]["dimensions"]["width"], info["bands"][0]["grid"]["dimensions"]["height"]
    step = 2048
    arr = np.full((len(bands), H, W), -1, dtype=np.int16)
    for y0 in range(0, H, step):
        for x0 in range(0, W, step):
            w, h = min(step, W - x0), min(step, H - y0)
            req = {"expression": img, "fileFormat": "NUMPY_NDARRAY",
                   "grid": {"dimensions": {"width": w, "height": h},
                            "affineTransform": {"scaleX": tf["scaleX"], "shearX": 0, "shearY": 0, "scaleY": tf["scaleY"],
                                                "translateX": tf["translateX"] + x0 * tf["scaleX"],
                                                "translateY": tf["translateY"] + y0 * tf["scaleY"]},
                            "crsCode": "EPSG:4326"}}
            block = ee.data.computePixels(req)
            for i, b in enumerate(bands):
                arr[i, y0:y0 + h, x0:x0 + w] = block[b]
    np.savez_compressed(out, data=arr, bands=np.array(bands), transform=np.array(
        [tf["translateX"], tf["scaleX"], tf["translateY"], tf["scaleY"]]))
    print("写入", out.name, arr.shape)


def fetch():
    ee = ee_init()
    OUT.mkdir(parents=True, exist_ok=True)
    for name in ("overview", "inset"):
        fetch_raster(ee, f"{folder()}/ndvimap_{name}_{YEAR}", OUT / f"ndvi_{name}_{YEAR}.npz")
    fc, cw = counties(ee)
    gj = fc.map(lambda f: f.simplify(maxError=300)).select(["shapeID", "shapeName"]).getInfo()
    for f in gj["features"]:
        row = cw[cw["shapeID"] == f["properties"]["shapeID"]].iloc[0]
        f["properties"].update({"name_cn": row["name_cn"], "prefecture_cn": row["prefecture_cn"]})
    (OUT / "counties_7pref.geojson").write_text(json.dumps(gj, ensure_ascii=False))
    print("写入 counties_7pref.geojson", len(gj["features"]))


# ---------------- 画图 ----------------

def load_npz(name):
    z = np.load(OUT / f"ndvi_{name}_{YEAR}.npz")
    x0, sx, y0, sy = z["transform"]
    d = z["data"].astype(float)
    d[d < 0] = np.nan
    H, W = d.shape[1:]
    return dict(zip(z["bands"], d)), (x0, x0 + sx * W, y0 + sy * H, y0)


def plot():
    import geopandas as gpd
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LinearSegmentedColormap
    from matplotlib.patches import Rectangle
    from mpl_toolkits.axes_grid1.inset_locator import inset_axes

    INK, INK2, GRAY2 = "#1d1d1b", "#52514e", "#b5b4ae"
    plt.rcParams.update({"font.family": "sans-serif", "font.sans-serif": ["PingFang SC", "Heiti SC", "Arial Unicode MS"],
                         "axes.unicode_minus": False, "svg.fonttype": "none", "pdf.fonttype": 42, "font.size": 9,
                         "savefig.dpi": 300, "figure.facecolor": "white"})
    # 单一色相的顺序色阶（浅黄绿→深绿），NDVI 越高越深
    cmap = LinearSegmentedColormap.from_list("ndvi", ["#f3eecb", "#d6e3a0", "#a3cf7a", "#5fae5c", "#2b8a4a", "#0f5f37", "#073d24"])
    cmap.set_bad((1, 1, 1, 0))
    VMIN, VMAX = 0.3, 0.85

    ov, ext_ov = load_npz("overview")
    ins, ext_in = load_npz("inset")
    ndvi_ov = ov["ndvi"] / 10000
    frac = ov["crop_frac"] / 1000
    ndvi_ov[(frac < CROP_MIN) | np.isnan(frac)] = np.nan       # 格子值含非耕地像元，只画耕地为主的格子
    ndvi_in = ins["ndvi"] / 10000
    ndvi_in[ins["crop"] != 1] = np.nan

    cty = gpd.read_file(OUT / "counties_7pref.geojson")
    pref = cty.dissolve("prefecture_cn").reset_index()
    # 资产里的 clip 在读回时没有保留，这里按 7 个地州的县界在本地再裁一次
    from rasterio.features import geometry_mask
    from rasterio.transform import from_origin
    H, W = ndvi_ov.shape
    tf = from_origin(ext_ov[0], ext_ov[3], (ext_ov[1] - ext_ov[0]) / W, (ext_ov[3] - ext_ov[2]) / H)
    outside = geometry_mask(cty.geometry, out_shape=(H, W), transform=tf)
    ndvi_ov[outside] = np.nan
    lat_mid = np.mean(ext_ov[2:])
    aspect = 1 / np.cos(np.radians(lat_mid))

    def draw_overview(ax, with_box=True, labels=True):
        ax.set_facecolor("white")
        cty.boundary.plot(ax=ax, color=GRAY2, lw=0.25, zorder=2)
        pref.boundary.plot(ax=ax, color=INK2, lw=0.7, zorder=3)
        im = ax.imshow(ndvi_ov, extent=ext_ov, cmap=cmap, vmin=VMIN, vmax=VMAX, interpolation="nearest", zorder=4)
        if labels:
            rp = {r.prefecture_cn: (r.geometry.representative_point().x, r.geometry.representative_point().y)
                  for r in pref.itertuples()}
            rp["自治区直辖县级市"] = (86.05, 44.55)      # 石河子面积小，标在边界旁
            for p, (x, y) in rp.items():
                ax.text(x, y, PREF_SHORT[p], fontsize=8.5, color=INK, ha="center", va="center", zorder=6,
                        bbox=dict(fc="white", ec="none", alpha=0.75, pad=1.0))
        if with_box:
            x0, y0, x1, y1 = INSET
            ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, fill=False, ec="#eb6834", lw=1.3, zorder=7))
        ax.set_aspect(aspect)
        ax.set_xlim(ext_ov[0], ext_ov[1])
        ax.set_ylim(ext_ov[2], ext_ov[3])
        ax.set_xticks([])
        ax.set_yticks([])
        for s in ax.spines.values():
            s.set_visible(False)
        # 比例尺：100 公里
        km = 100 / (111.32 * np.cos(np.radians(37.2)))
        xs, ys = ext_ov[0] + 0.6, ext_ov[2] + 0.5
        ax.plot([xs, xs + km], [ys, ys], color=INK, lw=2.2, solid_capstyle="butt", zorder=8)
        ax.text(xs + km / 2, ys + 0.18, "100 km", ha="center", va="bottom", fontsize=7.5, color=INK, zorder=8)
        # 指北针
        ax.annotate("N", xy=(ext_ov[1] - 0.6, ext_ov[3] - 0.4), xytext=(ext_ov[1] - 0.6, ext_ov[3] - 1.4),
                    ha="center", va="center", fontsize=8.5, color=INK,
                    arrowprops=dict(arrowstyle="-|>", color=INK, lw=1.0), zorder=8)
        return im

    def colorbar(fig, im, cax):
        cb = fig.colorbar(im, cax=cax, orientation="horizontal", extend="both")
        note = "左图为耕地占比 ≥ 30% 的 200 米格子，右图为 20 米耕地像元"
        cb.set_label(f"{YEAR} 年 7—8 月 Sentinel-2 NDVI 峰值（{note}）", fontsize=8, color=INK2)
        cb.ax.tick_params(labelsize=7.5, colors=INK2, length=2)
        cb.outline.set_linewidth(0.4)

    PPT.mkdir(parents=True, exist_ok=True)
    FIG.mkdir(exist_ok=True)

    # 版本一：全景 + 样区放大（16:9，适合整页）
    fig = plt.figure(figsize=(13.33, 7.0))
    ax = fig.add_axes([0.01, 0.10, 0.60, 0.88])
    im = draw_overview(ax)
    ax2 = fig.add_axes([0.63, 0.20, 0.36, 0.70])
    ax2.imshow(ndvi_in, extent=ext_in, cmap=cmap, vmin=VMIN, vmax=VMAX, interpolation="nearest")
    ax2.set_aspect(1 / np.cos(np.radians(np.mean(INSET[1::2]))))
    ax2.set_facecolor("#f6f5f1")
    ax2.set_xticks([])
    ax2.set_yticks([])
    for s in ax2.spines.values():
        s.set_color("#eb6834")
        s.set_linewidth(1.3)
    km = 10 / (111.32 * np.cos(np.radians(np.mean(INSET[1::2]))))
    xs, ys = INSET[0] + 0.03, INSET[1] + 0.025
    ax2.plot([xs, xs + km], [ys, ys], color=INK, lw=2.2, solid_capstyle="butt")
    ax2.text(xs + km / 2, ys + 0.012, "10 km", ha="center", va="bottom", fontsize=7.5, color=INK,
             bbox=dict(fc="white", ec="none", pad=1.0))
    ax2.text(0.0, 1.02, "阿克苏—阿瓦提棉区样区（20 米分辨率）", transform=ax2.transAxes, fontsize=9, color=INK)
    colorbar(fig, im, fig.add_axes([0.66, 0.10, 0.30, 0.025]))
    for ext in ("png", "pdf"):
        fig.savefig(PPT / f"新疆7地州_Sentinel2_NDVI_耕地_{YEAR}.{ext}", bbox_inches="tight", facecolor="white")
    plt.close(fig)

    # 版本二：只有全景
    fig = plt.figure(figsize=(10, 7.2))
    ax = fig.add_axes([0.0, 0.08, 1.0, 0.92])
    im = draw_overview(ax, with_box=False)
    colorbar(fig, im, fig.add_axes([0.30, 0.05, 0.40, 0.025]))
    fig.savefig(PPT / f"新疆7地州_NDVI全景_{YEAR}.png", bbox_inches="tight", facecolor="white")
    plt.close(fig)

    # 版本三：只有样区放大
    fig, ax2 = plt.subplots(figsize=(8, 7))
    imi = ax2.imshow(ndvi_in, extent=ext_in, cmap=cmap, vmin=VMIN, vmax=VMAX, interpolation="nearest")
    ax2.set_aspect(1 / np.cos(np.radians(np.mean(INSET[1::2]))))
    ax2.set_facecolor("#f6f5f1")
    ax2.set_xticks([])
    ax2.set_yticks([])
    for s in ax2.spines.values():
        s.set_visible(False)
    ax2.plot([xs, xs + km], [ys, ys], color=INK, lw=2.2, solid_capstyle="butt")
    ax2.text(xs + km / 2, ys + 0.012, "10 km", ha="center", va="bottom", fontsize=8, color=INK,
             bbox=dict(fc="white", ec="none", pad=1.0))
    cb = fig.colorbar(imi, ax=ax2, orientation="horizontal", fraction=0.04, pad=0.03, extend="both")
    cb.set_label(f"{YEAR} 年 7—8 月 Sentinel-2 NDVI 峰值（耕地像元，20 米）", fontsize=8, color=INK2)
    cb.outline.set_linewidth(0.4)
    fig.savefig(PPT / f"阿克苏阿瓦提样区_NDVI_{YEAR}.png", bbox_inches="tight", facecolor="white")
    plt.close(fig)

    v = ndvi_ov[~np.isnan(ndvi_ov)]
    print("全景：着色格子", v.size, "NDVI 中位数", round(float(np.median(v)), 3), "5%/95% 分位",
          np.round(np.quantile(v, [0.05, 0.95]), 3))
    w = ndvi_in[~np.isnan(ndvi_in)]
    print("样区：耕地像元", w.size, "NDVI 中位数", round(float(np.median(w)), 3), "耕地占比",
          round(float(np.mean(ins["crop"] == 1)), 3))


if __name__ == "__main__":
    {"submit": submit, "status": status, "fetch": fetch, "plot": plot}[sys.argv[1]]()
