# 在自己电脑上用 Google Earth Engine

只想复现分析结果的话不用读这一篇，仓库里已经附了 GEE 导出的数据，直接跑 `./run_all.sh` 就行。
这一篇是写给想从卫星影像开始、自己重新取一遍数据的人。

## 先弄清楚 GEE 是怎么工作的

我们没有下载任何一景卫星影像。几年、上千景 Sentinel-2 影像都存在谷歌的服务器上，计算也在那边做：

```
你的电脑（Python 脚本）                         谷歌的服务器（Earth Engine）
────────────────────────                        ─────────────────────────────
earthengine-api 把“要算什么”写成指令   ──────▶   按指令筛影像、去云、算 NDVI、按县求平均
                                                 结果存成你项目下的“资产”（asset）
从资产把结果表读回本地               ◀──────     一张几百 KB 的县 × 年表格
```

所以本地只需要装一个 Python 包、登录一次；真正的计算量都在 GEE 那边。代价是要有一个注册过的 GEE 项目。

## 第一步：注册一个 GEE 云项目

GEE 现在要挂在一个 Google Cloud 项目下面用。

1. 用 Google 账号打开 <https://console.cloud.google.com/earth-engine/configuration>，新建或选择一个 Cloud 项目。
   项目 ID 是一串小写字母、数字和连字符（比如 `my-cotton-rs`），后面要用。
2. 页面会提示你给这个项目开通 **Earth Engine API**，照着点就行；也可以直接到
   <https://console.cloud.google.com/apis/library/earthengine.googleapis.com> 开通。
3. 登记用途。学术研究、教学选**非商业（noncommercial）**，免费；谷歌会审核，之后隔一段时间要重新确认一次。
   非商业项目每月有免费的计算额度，用完会进入受限模式，不会扣费。部分非商业档位需要绑定一个结算账号做身份核验。
   商业用途要选付费方案。

你在这个项目上需要 Owner、Editor、Earth Engine Admin 或 Earth Engine Resource Writer 之一的角色，自己新建的项目默认就是 Owner。

## 第二步：装 Python 包

```bash
pip install -r requirements.txt        # 已经包含 earthengine-api
```

单独装的话是 `pip install earthengine-api`。我们用的是 1.5.7 版。

## 第三步：登录（只需要一次）

```bash
earthengine authenticate
```

会打开浏览器让你用 Google 账号授权。授权完，凭证存在 `~/.config/earthengine/credentials`，以后的脚本都会自动读取，
不用再登录。在 Python 里等价的写法是 `import ee; ee.Authenticate()`。

几种常见情况：

- **服务器或远程机器上没有浏览器**：用 `earthengine authenticate --auth_mode=notebook`，它会给出一个网址，
  在任意一台有浏览器的电脑上打开、授权、拿到验证码，再贴回终端。装了 gcloud 的话也可以用 `--auth_mode=gcloud`。
- **想换账号或者授权出了问题**：`earthengine authenticate --force` 重新来一遍。
- **这个凭证权限不小**：默认授权范围包括 Earth Engine、Google Cloud，以及 Google Drive。不用了可以删掉这个文件，
  或者在 Google 账号的“第三方应用访问权限”里撤销。别把它提交到 Git 里。

## 第四步：告诉脚本用哪个项目

我们的脚本统一从环境变量 `EE_PROJECT` 读项目 ID（见 `code/ee_project.py`）：

```bash
export EE_PROJECT=my-cotton-rs         # 换成你自己的项目 ID
```

验证一下能不能连上：

```bash
python -c "import ee; ee.Initialize(project='my-cotton-rs'); print(ee.Number(1).add(1).getInfo())"
```

打印出 `2` 就通了。脚本会把导出的中间结果存到 `projects/<你的项目ID>/assets/xj_cotton_rs/`，第一次运行时自动建这个文件夹。

## 第五步：取数

```bash
python code/10_gee_county_index.py submit                 # 提交后台任务（默认 2010—2026 年）
python code/10_gee_county_index.py status                 # 查看进度，全部 COMPLETED 再往下
python code/10_gee_county_index.py collect                # 读回结果，合并成县 × 年的表
python code/11_county_crosswalk.py                        # 拼音县名 → 中文县名、所属地州
./run_all.sh                                              # 本地分析
```

只想取几年的话加 `--years 2017-2026`。

为什么要“提交后台任务”而不是直接算：新疆面积大，Sentinel-2 一个夏天就有几百景，交互式请求超过 5 分钟会被 GEE 掐掉。
后台任务没有这个限制，一般几十分钟跑完。也可以在 <https://code.earthengine.google.com/tasks> 网页上看进度。

`10_gee_county_index.py` 里每一步做了什么，文件开头的说明写得比较细，这里列个要点：

- **Sentinel-2**：`COPERNICUS/S2_HARMONIZED`（L1C）配 `COPERNICUS/S2_CLOUD_PROBABILITY`，云概率 ≥ 40% 的像元和 QA60
  标记为云、卷云的像元去掉；每个像元取 7 月 1 日至 8 月 31 日 NDVI 的均值和 90% 分位，再在县内耕地上平均（100 米尺度）。
  另算一个只用 7 月的版本。
- **MODIS**：`MODIS/061/MOD13Q1`，7—8 月 NDVI，只留质量标记 ≤ 1 的观测。
- **ERA5-Land**：`ECMWF/ERA5_LAND/DAILY_AGGR`，7—8 月日最高温 ≥ 35℃ 的天数和超过 35℃ 的累计度日，
  以及 4 月 15 日至 9 月 30 日的积温和降水。
- **耕地掩膜**：`ESA/WorldCover/v200` 编码 40，各年共用。
- **县界**：`WM/geoLab/geoBoundaries/600/ADM2`，取中心点在新疆境内的县级单元。

## 第六步（可选）：画 README 里那张地图

```bash
python code/65_ndvi_map.py submit     # 两张栅格：7 个地州全景 200 米、阿克苏—阿瓦提样区 20 米
python code/65_ndvi_map.py status
python code/65_ndvi_map.py fetch      # 分块下载到 data/processed/rs/map/
python code/65_ndvi_map.py plot       # 出图到 figures/
```

我们最初试过先在 10 米耕地像元上算再聚合到 250 米，范围太大，GEE 报 `User memory limit exceeded`，所以现在全景直接在 200 米上合成。

## 常见报错

| 报错 | 原因和办法 |
|---|---|
| `Not signed up for Earth Engine or project is not registered` | 没传项目，或项目没注册 GEE。检查 `EE_PROJECT`，回到第一步。 |
| `Earth Engine API has not been used in project ... or it is disabled` | 项目没开通 Earth Engine API，回到第一步第 2 条。 |
| `Asset ... does not exist` | 后台任务还没跑完或失败了，先 `status` 看看。 |
| `User memory limit exceeded` | 一次算的范围太大或分辨率太细，调大导出尺度或缩小范围。 |
| 网络超时、`Failed to resolve oauth2.googleapis.com` | 本地连不上谷歌服务。后台任务不受影响，网络恢复后重新 `status` 即可。 |

## 和我们附的数据比，结果会一样吗

大体一样，不会逐字节一样。欧空局会对历史影像做重处理，GEE 上的数据集也会更新版本（比如 geoBoundaries 的县界），
这些都会让县级数值有细小差别。我们附的 `rs_county_year_raw.csv` 是 2026 年 11 月 5 日前后取的数，
离线复现请以它为准。
