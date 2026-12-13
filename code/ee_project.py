"""读取 Google Earth Engine 的云项目 ID，所有用到 GEE 的脚本都从这里取。

用法：运行前设置环境变量 EE_PROJECT，例如
    export EE_PROJECT=my-gee-project
项目要先在 GEE 注册，见 docs/GEE_SETUP.md。资产（导出的中间表、栅格）放在
    projects/<EE_PROJECT>/assets/xj_cotton_rs/
"""

import os
import sys


def project():
    p = os.environ.get("EE_PROJECT", "").strip()
    if not p:
        sys.exit("没有设置 EE_PROJECT。先按 docs/GEE_SETUP.md 注册 GEE 项目，再运行：export EE_PROJECT=你的项目ID")
    return p


def asset_folder():
    return f"projects/{project()}/assets/xj_cotton_rs"


def init():
    import ee
    ee.Initialize(project=project())
    return ee
