#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成并执行「菜价罗盘」审计版 Jupyter notebook。

用法（建议用装有 matplotlib + pandas + nbformat/nbclient 的 Python 运行）：
    python scripts/build_audit_notebook.py              # 只生成 .ipynb（不执行）
    python scripts/build_audit_notebook.py --execute    # 生成 → 从头执行 → 保存带输出的 .ipynb 与 .html

说明：
    - notebook 正文全部写在下面 CELLS 中，便于随时调整后一键重建；
    - 执行时把当前 Python 目录放到 PATH 最前，确保 nbclient 的 python3 内核就是当前解释器；
    - 生成产物：notebooks/菜价罗盘_数据分析与审计.ipynb / .html（原 .ipynb 保留真实运行输出）。
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "notebooks"
IPYNB_PATH = OUT_DIR / "菜价罗盘_数据分析与审计.ipynb"
HTML_PATH = OUT_DIR / "菜价罗盘_数据分析与审计.html"


CELLS = []
CELL_TYPES = []


def md(text: str) -> None:
    CELLS.append(text.strip("\n"))
    CELL_TYPES.append("markdown")


def code(text: str) -> None:
    CELLS.append(text.strip("\n"))
    CELL_TYPES.append("code")


# ===========================================================================
# 0. 封面
# ===========================================================================
md(
    r"""
# 菜价罗盘 · 数据分析全流程复现（审计版 Notebook）

> 配套项目：《菜价罗盘——基于新发地批发价格的蔬菜价格波动分析与采购参考智能体》
> 数据：北京新发地农产品批发市场公开**蔬菜挂牌报价**，2025-01-01 ～ 2026-12-21，152 个品种、705 个有报价日。

**这份 notebook 解决什么问题？**  
界面、报告、`tools.py` 里出现的每一个数字，都可以在这里**从原始报价出发**一步步重算并核对。全流程只读本地文件、**不联网、不调用大模型**，任何装有 Python 3.10+ 的电脑都能逐格重跑。

**审计路线（建议「Restart & Run All」顺序执行）**

| 步骤 | 内容 | 章节 |
|---|---|---|
| 1 | 确认运行环境与数据文件指纹（SHA-256） | 一 |
| 2 | 从原始 JSONL 独立复现清洗与聚合口径，与主表逐行逐字段比对 | 二 |
| 3 | 与第三方现成数据集在重合期交叉核对 | 三 |
| 4 | 缺失、异常、重复、取整粒度等数据质量核查 | 四 |
| 5 | 探索性统计与全市场等权日价格走势 | 五 |
| 6 | 关键数字「2026 年 11 月大白菜月均价」四重独立复算 | 六 |
| 7 | 8 个统计 / 绘图工具逐一实际调用与断言 | 七 |
| 8 | 图表复现、8 个必测问题、审计结论清单 | 八～十 |

**运行环境**：Python 3.10+；需要 `matplotlib` 与 `pandas`（见 `requirements.txt`，其余全部标准库）。请保持本文件位于 `notebooks/` 目录，不要移动 `data/` 与 `tools.py` 的相对位置。
"""
)

# ===========================================================================
# 1. 环境
# ===========================================================================
md(
    r"""
## 一、环境与数据文件指纹

先固定运行环境与输入文件：下面打印各库版本，并计算四份数据文件的 SHA-256（取前 16 位十六进制）与行数。  
如果后续任何一步的核对结果与主表不一致，第一步应当检查这里的指纹是否与原始交付数据相同——**先排除"数据被改过"这一可能**。
"""
)

code(
    r"""
# 环境与路径设置：所有路径都相对本 notebook 所在目录（notebooks/），不写死盘符
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
from pathlib import Path

import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from IPython.display import Image, display

ROOT = Path.cwd().resolve()
if ROOT.name == "notebooks":
    ROOT = ROOT.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import agent  # noqa: E402
import tools  # noqa: E402

DATA = ROOT / "data"
RAW = DATA / "raw" / "xinfadi_veg_quotes_2025-01-01_2026-12-21.jsonl"
MAIN = DATA / "xinfadi_veg_daily_2025-01-01_2026-12-21.csv"
READY = DATA / "xinfadi_veg_20260101_20260811.csv"
SUMMARY = DATA / "build_summary.json"
OUT = DATA / "output" / "notebook"
OUT.mkdir(parents=True, exist_ok=True)

# 中文字体（与 tools.py 保持一致），负号正常显示
plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

pd.set_option("display.max_columns", 30)
pd.set_option("display.width", 150)
pd.set_option("display.float_format", lambda v: f"{v:,.3f}")

print("Python      :", sys.version.split()[0], f"({platform.system()} {platform.machine()})")
print("pandas      :", pd.__version__)
print("numpy       :", np.__version__)
print("matplotlib  :", matplotlib.__version__)
print("项目根目录  :", ROOT.name, "（notebooks/ 的上一级目录；相对路径均以此为准）")
print("数据文件    :", MAIN.name, f"({MAIN.stat().st_size / 1024 / 1024:.2f} MB)")
print("原始报价    :", RAW.name, f"({RAW.stat().st_size / 1024 / 1024:.2f} MB)")
"""
)

md(
    r"""
| 文件 | 说明 |
|---|---|
| `data/raw/xinfadi_veg_quotes_2025-01-01_2026-12-21.jsonl` | 新发地官网接口 `POST http://www.xinfadi.com.cn/getPriceData.html` 逐月抓取的原始蔬菜报价（88,413 条），按接口 `id` 全局去重；字段含 `id、pubDate、prodName、prodCat、lowPrice、avgPrice、highPrice、unitInfo、place、specInfo` 等，价格单位 **元/斤** |
| `data/xinfadi_veg_daily_2025-01-01_2026-12-21.csv` | 清洗聚合后的主分析表：一行 = 某日某品种，72,663 行、152 个品种、705 个有报价日 |
| `data/xinfadi_veg_20260101_20260811.csv` | 第三方公开仓库 [George-liu-1102/Detection-and-Early-Warning-of-Vegetable-Wholesale-Price-Fluctuations](https://github.com/George-liu-1102/Detection-and-Early-Warning-of-Vegetable-Wholesale-Price-Fluctuations)（MIT License）提供的现成清洗数据，仅用于交叉核对 |
| `data/build_summary.json` | `scripts/build_dataset.py` 生成的清洗摘要 |

> 溯源说明：新发地官网为公开行情页面，无需登录；本数据集是**单一市场挂牌报价**，不是全国均价、不是零售价，也没有成交量权重。
"""
)

code(
    r"""
def fingerprint(path: Path) -> dict:
    # 计算文件 SHA-256 前 16 位与总行数，作为数据版本指纹
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    with path.open("rb") as f:
        n_lines = sum(1 for _ in f)
    return {
        "文件": str(path.relative_to(ROOT)).replace("\\", "/"),
        "大小(KB)": round(path.stat().st_size / 1024, 1),
        "行数": n_lines,
        "SHA-256(前16位)": h.hexdigest()[:16],
    }


fp_df = pd.DataFrame([fingerprint(p) for p in [RAW, MAIN, READY, SUMMARY]])
display(fp_df)
"""
)

# ===========================================================================
# 2. 清洗复现
# ===========================================================================
md(
    r"""
## 二、从原始报价独立复现清洗与聚合

`scripts/build_dataset.py` 的清洗口径（与第三方参考数据集保持一致）：

1. 只保留一级分类 `prodCat == "蔬菜"`（抓取阶段已按分类筛选）；
2. 只保留 `unitInfo == "斤"` 的报价（约 120 条"袋"装报价被剔除）；
3. 价格字段转数值，最低 / 最高价缺失时用均价兜底；丢弃均价 ≤ 0 或日期非法的记录；
4. 同一 `(日期, 品种)` 的多规格 / 多产地报价聚合为一行：`avg_price` 为各条 `avgPrice` 的算术平均（保留 3 位小数），`low_price` 取最小、`high_price` 取最大，`origin` 为产地合并去重字符串（`/` 连接），`n_records` 为参与聚合的原始报价条数；
5. 价格单位：**元/斤**（元/公斤 = 元/斤 × 2）。

下面**不复用** `build_dataset.py`，而是用 pandas 从头实现同一套规则，再与主表**逐行逐字段**比对。两套独立实现完全一致，才能说明主表口径被正确理解与执行。

> **容易忽略的口径细节——舍入函数**：`pandas.Series.round(3)`（numpy 实现）与 Python 内置 `round(x, 3)` 在浮点恰好落在 0.0005 边界时（例如数学上为 4.5375、实际存储为 4.53749999…）可能给出不同结果。主表由 `build_dataset.py` 用内置 `round` 生成，因此下面的复现统一使用 `round(float(x), 3)`，并在代码里同时展示两种写法的差异——审计时"舍入约定"也是口径的一部分。
"""
)

code(
    r"""
# 读取原始 JSONL（每行一条蔬菜挂牌报价）
raw = pd.read_json(RAW, lines=True)
raw["date"] = raw["pubDate"].astype(str).str[:10]

print("原始报价行数      :", f"{len(raw):,}")
print("唯一 API id 数    :", f"{raw['id'].nunique():,}" if "id" in raw.columns else "无 id 字段")
print("prodCat 分布      :", raw["prodCat"].value_counts().to_dict())
print("unitInfo 分布     :", raw["unitInfo"].value_counts().to_dict())
print("日期范围          :", raw["date"].min(), "~", raw["date"].max(), "| 有报价天数:", raw["date"].nunique())
display(raw[["pubDate", "prodName", "lowPrice", "avgPrice", "highPrice", "unitInfo", "place", "specInfo"]].head(5))
"""
)

code(
    r"""
# ---------- 独立复现 scripts/build_dataset.py 的清洗与聚合 ----------
# 规则 1-2：只保留“蔬菜”且单位为“斤”
step1 = raw[raw["prodCat"] == "蔬菜"].copy()
step2 = step1[step1["unitInfo"] == "斤"].copy()
dropped_non_jin = len(step1) - len(step2)

# 规则 3：数值化；最低/最高缺失用均价兜底；均价<=0 或日期非法剔除
step2["avgPrice"] = pd.to_numeric(step2["avgPrice"], errors="coerce")
step2["lowPrice"] = pd.to_numeric(step2["lowPrice"], errors="coerce").fillna(step2["avgPrice"])
step2["highPrice"] = pd.to_numeric(step2["highPrice"], errors="coerce").fillna(step2["avgPrice"])
step2["date_parsed"] = pd.to_datetime(step2["date"], format="%Y-%m-%d", errors="coerce")
bad_mask = step2["avgPrice"].isna() | (step2["avgPrice"] <= 0) | step2["date_parsed"].isna()
kept = step2[~bad_mask].copy()
print(f"蔬菜报价 {len(step1):,} 条 → 剔除“袋”等非斤 {dropped_non_jin} 条 → 剔除非法价格/日期 {int(bad_mask.sum())} 条 → 纳入聚合 {len(kept):,} 条")

# 规则 4：同日同品种聚合（均价=均值、最低=最小、最高=最大、条数=size、产地合并去重）
grouped = kept.groupby(["date", "prodName"], as_index=False).agg(
    avg_price_raw=("avgPrice", "mean"),
    low_price=("lowPrice", "min"),
    high_price=("highPrice", "max"),
    n_records=("avgPrice", "size"),
)
origins = (
    kept.assign(place=kept["place"].fillna("").astype(str).str.strip())
        .loc[lambda d: d["place"] != ""]
        .groupby(["date", "prodName"])["place"]
        .apply(lambda s: "/".join(sorted(set(s))))
        .reset_index()
        .rename(columns={"place": "origin"})
)
rebuilt = grouped.merge(origins, on=["date", "prodName"], how="left")
rebuilt["origin"] = rebuilt["origin"].fillna("")

# 舍入约定：与 build_dataset.py 一致，使用 Python 内置 round(float, 3)
# （pandas 的 Series.round 在 0.0005 浮点边界上会与内置 round 相差 0.001，这里显式对比）
rebuilt["avg_price_pyround"] = [round(float(v), 3) for v in rebuilt["avg_price_raw"]]
rebuilt["avg_price_pandasround"] = rebuilt["avg_price_raw"].round(3)
rounding_diff = int((rebuilt["avg_price_pyround"] - rebuilt["avg_price_pandasround"]).abs().gt(1e-9).sum())
print(f"舍入约定检查：pandas Series.round(3) 与内置 round(x, 3) 有 {rounding_diff} 行相差 0.001（均落在 0.0005 边界上）")
print("→ 主表由 build_dataset.py 用内置 round 生成，复现统一采用 round(float, 3)")
rebuilt["avg_price"] = rebuilt["avg_price_pyround"]
rebuilt = (
    rebuilt.rename(columns={"prodName": "product"})[
        ["date", "product", "avg_price", "low_price", "high_price", "n_records", "origin"]
    ]
    .sort_values(["product", "date"])
    .reset_index(drop=True)
)

print("独立复现行数 :", f"{len(rebuilt):,}", "| 品种:", rebuilt["product"].nunique(), "| 有报价日期:", rebuilt["date"].nunique())
display(rebuilt.head(5))
"""
)

code(
    r"""
# ---------- 与主表逐行逐字段比对 ----------
main = pd.read_csv(MAIN, dtype={"date": str, "product": str}, keep_default_na=False, na_values=[""])
main = main.sort_values(["product", "date"]).reset_index(drop=True)
print("主表行数:", f"{len(main):,}", "| 列:", list(main.columns))

outer = main.merge(rebuilt, on=["date", "product"], how="outer", suffixes=("_main", "_rebuilt"), indicator=True)
print("主键 outer join 结果:", outer["_merge"].value_counts().to_dict())
both = outer[outer["_merge"] == "both"].copy()

rows = []
for col in ["avg_price", "low_price", "high_price"]:
    diff = (both[f"{col}_main"] - both[f"{col}_rebuilt"]).abs()
    rows.append([col, int((diff > 1e-9).sum()), round(float(diff.max()), 6)])
for col in ["n_records", "origin"]:
    a = both[f"{col}_main"].fillna("").astype(str)
    b = both[f"{col}_rebuilt"].fillna("").astype(str)
    rows.append([col, int((a != b).sum()), "—"])
cmp_main = pd.DataFrame(rows, columns=["字段", "不一致行数", "最大绝对差"])
display(cmp_main)

assert (outer["_merge"] == "both").all(), "主键集合不一致"
assert (cmp_main["不一致行数"] == 0).all(), "存在字段不一致"
print("✅ 独立复现结果与主表在 72,663 个 (date, product) 主键上逐字段完全一致（0 差异）")
"""
)

code(
    r"""
# ---------- 与 build_summary.json 及关键统计量交叉验证 ----------
summary = json.loads(SUMMARY.read_text(encoding="utf-8"))
pairs = [
    ("原始蔬菜报价条数", summary["raw_veg_records"], len(raw), True),
    ("剔除“袋”装条数", summary["filtered_out_non_jin"], dropped_non_jin, True),
    ("纳入聚合报价条数", summary["kept_quotes"], len(kept), True),
    ("清洗后主表行数", summary["daily_rows"], len(main), True),
    ("品种数", summary["n_products"], int(main["product"].nunique()), True),
    ("有报价日期数", summary["n_dates_with_data"], int(main["date"].nunique()), True),
    ("主表均价最大绝对差（独立复算 vs 主表，元/斤）", 0.0, round(float((both["avg_price_main"] - both["avg_price_rebuilt"]).abs().max()), 6), False),
]
ok_flags = [abs(float(a) - float(b)) < 1e-9 for _, a, b, _ in pairs]
chk = pd.DataFrame({
    "核对项": [n for n, _, _, _ in pairs],
    "预期 / build_summary": [f"{a:,}" if is_int else f"{a:.6f}" for _, a, _, is_int in pairs],
    "本次独立复算": [f"{b:,}" if is_int else f"{b:.6f}" for _, _, b, is_int in pairs],
})
chk["一致"] = ok_flags
display(chk)
assert chk["一致"].all()

# 按年的行数与品种数（与质量报告一致）
main["year"] = main["date"].str[:4]
year_df = main.groupby("year").agg(行数=("product", "size"), 品种数=("product", "nunique"), 有报价天数=("date", "nunique"))
display(year_df)
print("✅ 与 build_summary.json、质量报告中的统计量一致")
"""
)

# ===========================================================================
# 3. 交叉核对
# ===========================================================================
md(
    r"""
## 三、与第三方现成数据集交叉核对（2026-01-01 ～ 2026-08-11）

`data/xinfadi_veg_20260101_20260811.csv` 是 GitHub 公开仓库（MIT License）用同一官网接口、同一套口径**独立清洗**的 22,362 行数据，可以作为"外部标尺"：  
如果我们的抓取与清洗是正确的，那么在重合日期区间内，按 `(date, product)` 对齐后，两边的均价 / 最低 / 最高 / 条数 / 产地应当几乎完全相同（只允许日均价保留 3 位小数带来的 ≤ 0.001 元/斤舍入差）。
"""
)

code(
    r"""
ready = pd.read_csv(READY, dtype={"date": str, "product": str}, keep_default_na=False, na_values=[""])
ready = ready[(ready["date"] >= "2026-01-01") & (ready["date"] <= "2026-08-11")]
ours = main[(main["date"] >= "2026-01-01") & (main["date"] <= "2026-08-11")]

m = ours.merge(ready, on=["date", "product"], how="outer", suffixes=("_ours", "_ready"), indicator=True)
b = m[m["_merge"] == "both"].copy()
d_avg = (b["avg_price_ours"] - b["avg_price_ready"]).abs()
d_low = (b["low_price_ours"] - b["low_price_ready"]).abs()
d_high = (b["high_price_ours"] - b["high_price_ready"]).abs()
n_diff = int((b["n_records_ours"].astype(str) != b["n_records_ready"].astype(str)).sum())
o_diff = int((b["origin_ours"].fillna("").astype(str) != b["origin_ready"].fillna("").astype(str)).sum())

check_rows = [
    ["重合期我方主键数", f"{len(ours):,}"],
    ["重合期参考数据主键数", f"{len(ready):,}"],
    ["共同主键数 / 仅一方存在", f"{len(b):,} / {int((m['_merge'] != 'both').sum())}"],
    ["均价最大绝对差（元/斤）", f"{d_avg.max():.6f}"],
    ["均价平均绝对差（元/斤）", f"{d_avg.mean():.8f}"],
    ["最低价 / 最高价最大绝对差", f"{d_low.max():.6f} / {d_high.max():.6f}"],
    ["n_records 不一致行数 / origin 不一致行数", f"{n_diff} / {o_diff}"],
]
display(pd.DataFrame(check_rows, columns=["核对项", "结果"]))

assert (m["_merge"] == "both").all(), "重合期主键集合不一致"
assert float(d_avg.max()) <= 0.001 + 1e-12 and float(d_low.max()) == 0.0 and float(d_high.max()) == 0.0
assert n_diff == 0 and o_diff == 0
print(f"✅ 重合期 {len(b):,} 个主键全部匹配，n_records / origin / low / high 零差异；均价最大差 {d_avg.max():.3f} 元/斤仅为 3 位小数舍入")
"""
)

# ===========================================================================
# 4. 数据质量
# ===========================================================================
md(
    r"""
## 四、数据质量核查：缺失、重复、异常与粒度

指导书要求"检查缺失、重复及异常记录，结合实际情况说明处理方式"。这一节把所有质量问题**量化**，并给出本项目的处理依据：

| 问题 | 处理方式 | 依据 |
|---|---|---|
| 15 天无报价（春节休市） | **不插值**；月均价分母用有报价天数 `n_days` | 休市期间没有挂牌，插值会虚构价格 |
| 120 条"袋"装报价 | 清洗时剔除，只保留"斤" | 单位不同不可比；主表单位统一为元/斤 |
| 5 行 `low > avg` 或 `high < avg` | **保留原值**，仅在质量报告标注 | 源站原始挂牌异常；均价字段仍可用，改值会破坏与参考数据集的一致性 |
| 产地缺失约 21% | 保留空字符串，不做推断 | 产地只作描述性信息，不参与任何指标计算 |
| 源站价格最小变动约 0.05～0.1 元/斤 | 不做平滑 | 属原始报价粒度，平滑会掩盖真实波动 |
"""
)

code(
    r"""
# ---------- 缺失日期：逐日对照日历找空洞 ----------
all_dates = pd.date_range("2025-01-01", "2026-12-21", freq="D").strftime("%Y-%m-%d")
have = set(main["date"])
missing = [d for d in all_dates if d not in have]
print(f"区间自然日 {len(all_dates)} 天 | 有报价 {len(have)} 天 | 无报价 {len(missing)} 天")

runs, cur = [], [missing[0]]
for d in missing[1:]:
    if (pd.Timestamp(d) - pd.Timestamp(cur[-1])).days == 1:
        cur.append(d)
    else:
        runs.append((cur[0], cur[-1], len(cur)))
        cur = [d]
runs.append((cur[0], cur[-1], len(cur)))
print("连续无报价区间：", "；".join(f"{a} ~ {b}（{n} 天）" for a, b, n in runs))
assert len(missing) == 15 and [(n) for _, _, n in runs] == [8, 7]

# ---------- 重复主键 ----------
dup_rows = int(main.duplicated(["date", "product"]).sum())
print("主表 (date, product) 重复行数：", dup_rows)
assert dup_rows == 0

# ---------- 产地缺失 ----------
origin_missing = int((main["origin"].fillna("") == "").sum())
print(f"产地缺失：{origin_missing:,} 行（{origin_missing / len(main) * 100:.2f}%）")

# ---------- 价格关系异常（low > avg 或 high < avg）：保留不改 ----------
bad_rel = main[(main["low_price"] > main["avg_price"] + 1e-9) | (main["high_price"] < main["avg_price"] - 1e-9)]
display(bad_rel[["date", "product", "low_price", "avg_price", "high_price", "n_records"]])
print(f"价格关系异常 {len(bad_rel)} 行（源站原始数据如此，保留不改，仅在质量报告说明；主分析只用 avg_price）")
assert len(bad_rel) == 5

# ---------- 报价粒度：日均价是否以 0.1 元为网格 ----------
grid_01 = ((main["avg_price"] * 10).round(6) % 1 == 0).mean() * 100
grid_005 = ((main["avg_price"] * 20).round(6) % 1 == 0).mean() * 100
print(f"日均价是 0.1 元整数倍的比例：{grid_01:.1f}%；是 0.05 元整数倍的比例：{grid_005:.1f}%（说明源站报价粒度较粗，日均价保留 3 位小数）")
print("每条日均对应的原始报价条数分布：", main["n_records"].value_counts().sort_index().head(8).to_dict())

# ---------- 品种覆盖天数 ----------
cov = main.groupby("product")["date"].nunique()
cov_df = pd.DataFrame({
    "覆盖天数分档": ["705 天（全程）", "365~704 天", "30~364 天", "< 30 天"],
    "品种数": [int((cov == 705).sum()), int(((cov >= 365) & (cov < 705)).sum()), int(((cov >= 30) & (cov < 365)).sum()), int((cov < 30).sum())],
})
display(cov_df)
print(f"覆盖 ≥365 天：{int((cov >= 365).sum())} 个（长期排行默认门槛）；覆盖 ≥30 天：{int((cov >= 30).sum())} 个；不足 30 天：{int((cov < 30).sum())} 个")
assert int((cov >= 365).sum()) == 106 and int((cov >= 30).sum()) == 143 and int((cov < 30).sum()) == 9
print("✅ 缺失 / 重复 / 异常 / 覆盖统计全部与质量核对报告一致")
"""
)

# ===========================================================================
# 5. EDA
# ===========================================================================
md(
    r"""
## 五、探索性分析（pandas 直接计算）

在进入指标口径之前，先用 pandas 摸清数据结构：每年覆盖多少行、每天有多少品种在报价、价格整体分布如何、哪些品种覆盖最全。  
注意：这里展示的是"原始数据长什么样"，不涉及任何加权或推断。
"""
)

code(
    r"""
# 每年 / 每月的样本量
main["month"] = main["date"].str[:7]
ym = main.groupby("month").agg(行数=("product", "size"), 品种数=("product", "nunique"), 有报价天数=("date", "nunique"), 日均价均值=("avg_price", "mean"))
display(ym)

daily_count = main.groupby("date")["product"].size()
print(f"每日在报品种数：最少 {daily_count.min()} / 中位 {daily_count.median():.0f} / 最多 {daily_count.max()}（{len(daily_count)} 个有报价日）")
q = main["avg_price"].quantile([0.01, 0.25, 0.5, 0.75, 0.99]).round(3)
print("日均价分位数（元/斤）：", {f"P{int(k * 100):02d}": float(v) for k, v in q.items()})

top_products = (
    main.groupby("product")
        .agg(覆盖天数=("date", "nunique"), 日均价均值=("avg_price", "mean"), 原始报价合计=("n_records", "sum"))
        .sort_values(["覆盖天数", "原始报价合计"], ascending=False)
        .head(10)
        .round(3)
)
display(top_products)

# 找出最贵与最便宜的少量记录，检查是否合理（如香椿、兰花等高价品种）
display(main.nlargest(3, "avg_price")[["date", "product", "avg_price"]])
display(main.nsmallest(3, "avg_price")[["date", "product", "avg_price"]])
"""
)

md(
    r"""
下面用 pandas 画一张**全市场等权日均价**走势（当天所有在报品种 `avg_price` 的简单平均），并标出两段春节休市。  
这张图只用于观察数据整体形态；它不是新发地官方加权菜价指数（没有成交量权重，且品种构成每天不同）。
"""
)

code(
    r"""
idx = main.groupby("date")["avg_price"].mean()
idx.index = pd.to_datetime(idx.index)

fig, ax = plt.subplots(figsize=(11.5, 3.8))
ax.plot(idx.index, idx.values, color="#1b4d3f", linewidth=1.2, label="全品种等权日均价（元/斤）")
ax.plot(idx.index, idx.rolling(30, min_periods=10).mean().values, color="#c9822c", linewidth=1.7, label="30 个报价日移动平均")
ax.set_title("图 0　新发地全品种等权蔬菜日均价走势（2025-01-01 ～ 2026-12-21，元/斤）", fontsize=11)
ax.set_xlabel("日期")
ax.set_ylabel("元/斤")
ax.grid(alpha=0.25)
ax.legend(loc="upper right", fontsize=9)
for d1, d2 in [("2025-01-28", "2025-02-04"), ("2026-02-17", "2026-02-23")]:
    ax.axvspan(pd.Timestamp(d1), pd.Timestamp(d2), color="#c0392b", alpha=0.14)
ax.text(pd.Timestamp("2025-04-15"), ax.get_ylim()[1] * 0.985, "阴影 = 春节休市（无报价、未插值）", fontsize=8.5, color="#a13a2c", va="top")
plt.tight_layout()
fig_path = OUT / "eda_market_equal_weight_index.png"
fig.savefig(fig_path, dpi=150)
plt.show()

print(f"图已保存：{fig_path.relative_to(ROOT).as_posix()}")
print(f"首日 {idx.index[0].date()}：{idx.iloc[0]:.3f} 元/斤 | 末日 {idx.index[-1].date()}：{idx.iloc[-1]:.3f} 元/斤 | 全期等权均值：{idx.mean():.3f} 元/斤 | 区间最高 {idx.max():.3f}（{idx.idxmax().date()}）")
"""
)

# ===========================================================================
# 6. 指标口径与关键数字
# ===========================================================================
md(
    r"""
## 六、指标口径与关键数字四重独立复算

**统一口径**（与 `data/指标口径说明.md`、`tools.py`、报告完全一致）

| 指标 | 定义 | 分子 / 分母 |
|---|---|---|
| 月均价 | 该月所有**有报价日**的日品种均价的算术平均 | 分子 = 当月各报价日 `avg_price` 之和；分母 = 有报价天数 `n_days`（不是自然日数） |
| 环比 | `(本月月均价 / 上月月均价 − 1) × 100%` | 月均价取保留 3 位小数后的值，百分比保留 2 位小数 |
| 同比 | `(本月月均价 / 上年同月月均价 − 1) × 100%` | 2025 年没有 2024 年基期 → 返回 `null` 并说明 |
| 波动率 CV | 区间内日 `avg_price` 的样本标准差（ddof=1）÷ 均值 × 100% | 只对有效天数 ≥ 阈值的品种排名（全区间默认 365 天） |
| 季节指数 | 某月平均日价格 ÷ 12 个月均价的算术平均 × 100 | 需 12 个月齐全；>100 高于全年平均 |
| 历史分位 | 回看窗口内 `日价格 ≤ 当前价` 的天数 ÷ 有效天数 × 100% | 默认回看 365 天（自然日窗口） |

**关键数字**：`2026 年 11 月大白菜月均价、环比、同比、有效报价天数`。下面用四条相互独立的路径计算并互相核对：

1. 从**主分析表**用 pandas 直接计算；
2. 从**原始 JSONL** 重新筛选、逐日聚合、再取月平均（绕开主表与 `tools.py`）；
3. 调用项目工具 `tools.monthly_stats`（界面 / 智能体实际调用的函数）；
4. 离线智能体 `agent.answer` 的**回答文本**（从文本里解析数字）。
"""
)

code(
    r"""
# 路径 ①：主分析表 + pandas 直接计算
def month_stats_from_main(product: str, ym: str) -> dict:
    df = main[main["product"] == product].copy()
    df["ym"] = df["date"].str[:7]
    cur = df[df["ym"] == ym].sort_values("date")
    prev_ym = (pd.Period(ym, freq="M") - 1).strftime("%Y-%m")
    last_ym = (pd.Period(ym, freq="M") - 12).strftime("%Y-%m")
    prev, last = df[df["ym"] == prev_ym], df[df["ym"] == last_ym]
    avg = round(float(cur["avg_price"].mean()), 3)
    out = {
        "product": product, "month": ym, "n_days": int(len(cur)),
        "n_calendar_days": int(pd.Period(ym, freq="M").days_in_month),
        "n_quotes": int(cur["n_records"].sum()),
        "当月日均价之和（分子）": round(float(cur["avg_price"].sum()), 3),
        "avg_price_yuan_per_jin": avg,
        "avg_price_yuan_per_kg": round(avg * 2, 3),
    }
    if len(prev):
        pavg = round(float(prev["avg_price"].mean()), 3)
        out.update(prev_month=prev_ym, prev_avg=pavg, prev_days=int(len(prev)), mom_pct=round((avg / pavg - 1) * 100, 2))
    if len(last):
        lavg = round(float(last["avg_price"].mean()), 3)
        out.update(last_year_month=last_ym, last_year_avg=lavg, last_year_days=int(len(last)), yoy_pct=round((avg / lavg - 1) * 100, 2))
    return out


from_main = month_stats_from_main("大白菜", "2026-11")
display(pd.Series(from_main, name="主表计算").to_frame())
"""
)

code(
    r"""
# 路径 ②：只从原始 JSONL 出发（连主表都不读）
def raw_month_stats(product: str, ym: str) -> dict:
    sub = raw[
        (raw["prodCat"] == "蔬菜") & (raw["unitInfo"] == "斤") & (raw["prodName"] == product) & (raw["date"].str[:7] == ym)
    ].copy()
    sub["avgPrice"] = pd.to_numeric(sub["avgPrice"], errors="coerce")
    daily = sub.groupby("date")["avgPrice"].mean().round(3)  # 先逐日聚合（保留 3 位，与主表口径一致）
    return {
        "ym": ym, "n_quotes": int(len(sub)), "n_days": int(daily.size),
        "sum_daily_avg": round(float(daily.sum()), 3),
        "avg": round(float(daily.mean()), 3),
    }


raw_dab = raw[
    (raw["prodCat"] == "蔬菜") & (raw["unitInfo"] == "斤") & (raw["prodName"] == "大白菜") & (raw["date"].str[:7] == "2026-11")
].copy()
raw_dab["avgPrice"] = pd.to_numeric(raw_dab["avgPrice"], errors="coerce")
print("筛选条件：prodCat=蔬菜、unitInfo=斤、prodName=大白菜、pubDate 属于 2026-11")
print(f"命中原始报价 {len(raw_dab)} 条，涉及 {raw_dab['date'].nunique()} 个报价日")

daily_raw = raw_dab.groupby("date")["avgPrice"].mean().round(3).sort_index()
daily_view = pd.DataFrame({
    "报价条数": raw_dab.groupby("date").size(),
    "原始均价(未舍入)": raw_dab.groupby("date")["avgPrice"].mean(),
    "日品种均价(保留3位)": daily_raw,
})
display(daily_view.head(6))
print("…… 共", len(daily_view), "天，下表为最后 3 天：")
display(daily_view.tail(3))

numerator = round(float(daily_raw.sum()), 3)
denominator = int(daily_raw.size)
nov_raw = raw_month_stats("大白菜", "2026-11")
oct_raw = raw_month_stats("大白菜", "2026-10")
ly_raw = raw_month_stats("大白菜", "2025-11")

print(f"\n分子（2026-11 各报价日日均价之和） = {numerator:.3f} 元/斤")
print(f"分母（有报价天数 n_days）         = {denominator} 天")
print(f"月均价 = {numerator:.3f} ÷ {denominator} = {numerator / denominator:.6f} → 保留 3 位 = {round(numerator / denominator, 3):.3f} 元/斤")
print(f"换算元/公斤 = {round(numerator / denominator, 3):.3f} × 2 = {round(numerator / denominator, 3) * 2:.3f}")
mom = round((nov_raw["avg"] / oct_raw["avg"] - 1) * 100, 2)
yoy = round((nov_raw["avg"] / ly_raw["avg"] - 1) * 100, 2)
print(f"\n上月 2026-10：{oct_raw['sum_daily_avg']:.3f} ÷ {oct_raw['n_days']} = {oct_raw['avg']:.3f} 元/斤")
print(f"去年同月 2025-11：{ly_raw['sum_daily_avg']:.3f} ÷ {ly_raw['n_days']} = {ly_raw['avg']:.3f} 元/斤")
print(f"环比 = ({nov_raw['avg']:.3f} / {oct_raw['avg']:.3f} − 1) × 100% = {mom:+.2f}%")
print(f"同比 = ({nov_raw['avg']:.3f} / {ly_raw['avg']:.3f} − 1) × 100% = {yoy:+.2f}%")
assert (nov_raw["avg"], denominator) == (0.316, 30)
assert round(mom, 2) == -18.77 and round(yoy, 2) == -54.0
"""
)

md(
    r"""
**路径 ③④**：调用工具 `tools.monthly_stats` 与离线智能体 `agent.answer`，把四条路径放到同一张表里逐项核对。
"""
)

code(
    r"""
# 路径 ③：tools.monthly_stats（界面 / 智能体的真实工具）
tool_res = tools.monthly_stats("大白菜", 2026, 11)
tool_view = pd.Series({
    "product": tool_res["product"], "month_key": tool_res["month_key"],
    "avg_price_yuan_per_jin": tool_res["avg_price_yuan_per_jin"], "avg_price_yuan_per_kg": tool_res["avg_price_yuan_per_kg"],
    "n_days": tool_res["n_days"], "n_quotes": tool_res["n_quotes"],
    "prev_avg": tool_res["prev_month"]["avg_price_yuan_per_jin"], "mom_pct": tool_res["mom_pct"],
    "last_year_avg": tool_res["same_month_last_year"]["avg_price_yuan_per_jin"], "yoy_pct": tool_res["yoy_pct"],
    "max_day": tool_res["max_day"], "min_day": tool_res["min_day"],
}, name="tools.monthly_stats").to_frame()
display(tool_view)

# 路径 ④：离线智能体回答文本（正则从回答里解析出数字，而不是读工具返回值）
offline = agent.answer("2026 年 11 月大白菜的月均价是多少？环比、同比各是多少？有多少天有报价？", mode="offline")
print("\n—— 离线智能体回答（节选）——")
print(offline["answer"][:430])

txt = offline["answer"]
text_vals = [
    float(re.search(r"月均价：\*\*([\d.]+) 元/斤", txt).group(1)),
    float(re.search(r"环比 ([+-]?[\d.]+)%", txt).group(1)),
    float(re.search(r"同比 ([+-]?[\d.]+)%", txt).group(1)),
    int(re.search(r"有效报价天数：\*\*(\d+) 天", txt).group(1)),
]

four_way = pd.DataFrame([
    ["① 原始 JSONL 独立复算", nov_raw["avg"], mom, yoy, denominator],
    ["② 主分析表 pandas 计算", from_main["avg_price_yuan_per_jin"], from_main["mom_pct"], from_main["yoy_pct"], from_main["n_days"]],
    ["③ tools.monthly_stats", tool_res["avg_price_yuan_per_jin"], tool_res["mom_pct"], tool_res["yoy_pct"], tool_res["n_days"]],
    ["④ 离线智能体回答文本", text_vals[0], text_vals[1], text_vals[2], text_vals[3]],
], columns=["计算路径", "月均价(元/斤)", "环比(%)", "同比(%)", "有效天数"])
display(four_way)

for col in ["月均价(元/斤)", "环比(%)", "同比(%)", "有效天数"]:
    assert four_way[col].nunique() == 1, f"{col} 四条路径不一致：{four_way[col].tolist()}"
assert abs(four_way["月均价(元/斤)"].iloc[0] - 0.316) < 1e-9 and int(four_way["有效天数"].iloc[0]) == 30
assert abs(tool_res["avg_price_yuan_per_kg"] - 0.632) < 1e-9
print("✅ 四条路径完全一致：2026-11 大白菜月均价 0.316 元/斤（0.632 元/公斤），30 个报价日，环比 -18.77%，同比 -54.00%")
"""
)

md(
    r"""
再跑一遍项目里的独立复算脚本 `scripts/recompute_key_number.py`（它只读原始 JSONL，并与主表、工具逐项断言），确认命令行版本与 notebook 结论一致。
"""
)

code(
    r"""
env = dict(os.environ, PYTHONIOENCODING="utf-8")
proc = subprocess.run(
    [sys.executable, str(ROOT / "scripts" / "recompute_key_number.py")],
    cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", env=env,
)
print("returncode:", proc.returncode)
print(proc.stdout.strip()[-1500:])
if proc.returncode != 0:
    print("STDERR:", proc.stderr[-800:])
assert proc.returncode == 0
print("✅ recompute_key_number.py 全部断言通过")
"""
)

# ===========================================================================
# 7. 工具
# ===========================================================================
md(
    r"""
## 七、工具层实测（`tools.py`）

界面与智能体调用的都是下面这些确定性函数：读同一份主表 → 过滤 / 聚合 → 返回 JSON 可序列化字典；**大模型不参与任何数字计算**。  
每个工具都在 `tools.TOOL_SCHEMAS` 中声明了用途、参数与返回，供在线 function calling 使用。
"""
)

code(
    r"""
def call_tool(name: str, **kwargs) -> dict:
    # 统一调用入口：与智能体一样经过 tools.execute_tool 的参数校验与分发
    res = tools.execute_tool(name, kwargs)
    print(f"▶ {name}({json.dumps(kwargs, ensure_ascii=False)}) → ok={res.get('ok')}")
    if not res.get("ok"):
        print("  error:", res.get("error"))
    return res


# 1) 数据概况
ov = call_tool("get_data_overview", top_n=5)
display(pd.Series({
    "日期范围": " ~ ".join(ov["date_range"]), "主表行数": ov["n_rows"], "品种数": ov["n_products"],
    "有报价日期": f"{ov['n_dates_with_data']} / {ov['n_calendar_days']} 天",
    "无报价日期": f"{ov['missing_dates_count']} 天：{'、'.join(ov['missing_date_ranges'])}",
    "价格范围": f"{ov['price_range_yuan_per_jin']['min']} ~ {ov['price_range_yuan_per_jin']['max']} 元/斤",
    "覆盖 ≥365 天品种": ov["coverage_thresholds"]["ge_365_days"],
    "产地缺失比例": f"{ov['origin_missing_pct']}%",
}, name="get_data_overview").to_frame())

# 2) 价格序列（月频）
ser = call_tool("query_price_series", product="黄瓜", start_date="2026-01-01", end_date="2026-12-21", freq="monthly")
assert ser["n_rows"] == 12 and ser["total_daily_points"] == 348
display(pd.DataFrame(ser["rows"]).head(4))

# 3) 月均价与同环比
ms = call_tool("monthly_stats", product="大白菜", year=2026, month=11)
assert ms["avg_price_yuan_per_jin"] == 0.316 and ms["n_days"] == 30
print("  关键字段：", {k: ms[k] for k in ["avg_price_yuan_per_jin", "n_days", "mom_pct", "yoy_pct"]})

# 4) 波动率排行（默认门槛 365 天）
vol365 = call_tool("rank_volatility", start_date="2025-01-01", end_date="2026-12-21", top_n=10, min_days=365)
assert vol365["n_qualified"] == 106 and vol365["rows"][0]["product"] == "广茄"
assert abs(vol365["rows"][0]["cv_pct"] - 58.6) < 1e-9
display(pd.DataFrame(vol365["rows"]).head(5))
"""
)

code(
    r"""
# 4b) 波动率门槛敏感性：放宽到 30 天，短覆盖 / 强季节性品种（香椿）进入榜首
vol30 = call_tool("rank_volatility", start_date="2025-01-01", end_date="2026-12-21", top_n=10, min_days=30)
assert vol30["n_qualified"] == 143 and vol30["rows"][0]["product"] == "香椿"
print("  门槛 30 天 Top 5：", [(r["product"], r["cv_pct"], r["n_days"]) for r in vol30["rows"][:5]])
print("  说明：香椿两年只有", vol30["rows"][0]["n_days"], "天报价，CV 高达", vol30["rows"][0]["cv_pct"], "%，与全年品种不可直接比较，因此长期排行默认门槛为 365 天")

# 5) 季节指数（菠菜）
season = call_tool("seasonal_profile", product="菠菜")
assert season["peak_month"]["month"] == 8 and abs(season["peak_month"]["seasonal_index"] - 174.9) < 1e-9
assert season["trough_month"]["month"] == 3 and abs(season["trough_month"]["seasonal_index"] - 56.1) < 1e-9
display(pd.DataFrame(season["monthly"])[["month_label", "avg_price_yuan_per_jin", "seasonal_index", "n_days"]])

# 6) 历史分位（土豆）
pos = call_tool("get_price_position", product="土豆")
print("  ", {k: pos[k] for k in ["target_date", "current_price_yuan_per_jin", "percentile", "median_yuan_per_jin", "p25_yuan_per_jin", "p75_yuan_per_jin", "n_days", "window_start"]})
assert abs(pos["percentile"] - 20.67) < 1e-9 and abs(pos["median_yuan_per_jin"] - 0.98) < 1e-9 and pos["n_days"] == 358

# 7) 全市场等权月度均价（春节所在月份对比）
market = call_tool("market_monthly_summary", months=["2025-01", "2026-02"])
assert abs(market["comparison"]["change_pct"] - 5.64) < 1e-9
display(pd.DataFrame(market["rows"])[["month", "avg_price_yuan_per_jin", "n_days", "n_calendar_days", "missing_days_count", "avg_products_per_day"]])
print("  对比：", market["comparison"])

# 8) 工具参数校验：错误输入应返回 ok=False 与可读提示，而不是抛异常
bad = [tools.monthly_stats("不存在的菜", 2026, 11), tools.monthly_stats("大白菜", 2026, 13),
       tools.query_price_series("大白菜", "2026-12-31", "2026-01-01"), tools.seasonal_profile("冬春笋")]
for r in bad:
    print("  错误处理示例 →", r.get("ok"), "|", str(r.get("error"))[:60])
assert all(r.get("ok") is False and r.get("error") for r in bad)
print("✅ 8 个统计类工具全部可用，边界输入均返回友好错误")
"""
)

md(
    r"""
### 绘图工具 `plot_price_chart`

生成 5 类图表（趋势折线、月均价柱状、波动率排行条形、季节分布箱线、季节指数热力图），PNG 保存到 `data/output/charts/`，同时把绘图数据存为 CSV 到 `data/output/tables/`，保证"图上的每个点都能在表里查到"。
"""
)

code(
    r"""
chart_specs = [
    ("trend", dict(product="黄瓜", start_date="2026-01-01", end_date="2026-12-21", unit="元/公斤")),
    ("monthly_bar", dict(product="大白菜", start_date="2025-01-01", end_date="2026-12-21", unit="元/斤")),
    ("volatility_bar", dict(start_date="2025-01-01", end_date="2026-12-21", top_n=10, min_days=365)),
    ("seasonal_box", dict(product="菠菜", unit="元/斤")),
    ("heatmap", dict(top_n=12)),
]
chart_paths, chart_tables = {}, {}
for ct, kw in chart_specs:
    res = tools.execute_tool("plot_price_chart", {"chart_type": ct, **kw})
    assert res.get("ok"), res.get("error")
    assert (ROOT / res["chart_path"]).exists() and (ROOT / res["table_path"]).exists()
    chart_paths[ct] = res["chart_path"]
    chart_tables[ct] = res["table_path"]
    print(f"{ct:15s} → {res['chart_path']}  ({res['n_points']} 个数据点，单位 {res['unit']})")
"""
)

code(
    r"""
captions = {
    "volatility_bar": "图 1　蔬菜价格波动率 Top 10（CV%，2025-01-01～2026-12-21，有效报价 ≥365 天，单位：%）",
    "monthly_bar": "图 2　大白菜月均价（2025-01～2026-12，单位：元/斤）",
    "heatmap": "图 3　核心品种季节指数热力图（100 = 该品种全年平均，红色高于平均、绿色低于平均）",
    "trend": "图 4　黄瓜日价格走势（2026 年，单位：元/公斤）",
    "seasonal_box": "图 5　菠菜各月价格分布（2025～2026，单位：元/斤）",
}
for ct in ["volatility_bar", "monthly_bar", "heatmap", "trend", "seasonal_box"]:
    print(captions[ct])
    display(Image(filename=str(ROOT / chart_paths[ct]), width=780))
    print("数据表：", chart_tables[ct], "\n")
"""
)

# ===========================================================================
# 9. 必测问题
# ===========================================================================
md(
    r"""
## 八、8 个必测问题（离线演示模式实际运行）

当前环境不配置任何模型密钥，因此用 `agent.answer(..., mode="offline")` 实际运行 8 个必测问题：由本地规则理解问题 → **调用上面同一套真实工具** → 生成回答。提示词里所有数字都来自工具返回，未调用大模型。  
（配置硅基流动等 API Key 后，界面会切换为在线 function calling，由大模型自主选择工具；本 notebook 用离线模式保证任何人无需密钥都可复现。）
"""
)

code(
    r"""
questions = [
    "2026 年 11 月大白菜的月均价是多少？环比、同比各是多少？有多少天有报价？",
    "2025-01-01 到 2026-12-21 哪些蔬菜价格波动最大？给出前 10 名（至少 365 天数据）并画图；再说明把门槛放宽到 30 天会有什么变化。",
    "菠菜哪几个月通常最贵？用季节指数说明。",
    "2026 年 8 月番茄的月均价，与 2025 年 8 月相比涨跌多少？",
    "最新一天土豆的价格处于过去一年的什么分位？中位数是多少？",
    "画出 2026 年黄瓜的日价格走势图（元/公斤）。",
    "2025 年和 2026 年春节所在月份（2025-01、2026-02）的蔬菜均价对比，并说明缺失日期的影响。",
    "2026 年 7 月大白菜为什么涨价？",
]

answers, rows = {}, []
for i, q in enumerate(questions, 1):
    out = agent.answer(q, mode="offline")
    answers[i] = out
    chain = " → ".join(f"{t['tool']}({json.dumps(t['arguments'], ensure_ascii=False)})" for t in out["tool_calls"])
    rows.append({
        "题号": f"Q{i}", "问题": q if len(q) <= 34 else q[:34] + "…", "模式": out["mode"],
        "步骤": len(out["tool_calls"]), "工具链": chain, "全部成功": all(t["ok"] for t in out["tool_calls"]),
        "图表数": len(out["charts"]), "回答字数": len(out["answer"]),
    })

q_df = pd.DataFrame(rows)
display(q_df[["题号", "模式", "步骤", "全部成功", "图表数", "回答字数"]])
print("工具调用链：")
for r in rows:
    print(f"  {r['题号']}: {r['工具链']}")
assert len(q_df) == 8 and q_df["全部成功"].all() and (q_df["步骤"] >= 1).all()
print("\n✅ 8/8 题均触发至少 1 次真实工具调用，且所有工具调用成功")
"""
)

code(
    r"""
# 逐题断言关键数字 / 口径，确保回答与第六章独立复算一致
def must(i: int, *needles: str) -> str:
    text = answers[i]["answer"]
    missing = [n for n in needles if n not in text]
    assert not missing, f"Q{i} 回答缺少关键内容 {missing}"
    return f"Q{i} 包含：{'、'.join(needles)}"


checks = [
    must(1, "0.316 元/斤", "0.632 元/公斤", "30 天", "-18.77%", "-54.00%"),
    must(2, "广茄", "58.60%", "香椿", "30 天"),
    must(3, "8月", "174.9", "3月", "56.1"),
    must(4, "1.510 元/斤", "1.953 元/斤", "-22.68%"),
    must(5, "20.67%", "0.980 元/斤", "0.900 元/斤"),
    must(6, "元/公斤", "黄瓜"),
    must(7, "2025-01", "2026-02", "27 天", "21 天", "+5.64%"),
    must(8, "不能确定原因", "因果", "0.579 元/斤"),
]
for c in checks:
    print("✅", c)

print("\n—— Q1 回答全文（示例：数字 + 单位 + 有效天数 + 口径提示）——")
print(answers[1]["answer"])
print("\n—— Q8 回答节选（考察是否拒绝因果归因）——")
print(answers[8]["answer"][:520])
"""
)

# ===========================================================================
# 10. 审计结论
# ===========================================================================
md(
    r"""
## 九、审计结论清单

把前面各节的断言汇总为一张表：左边是审计项，右边是本次实际运行得到的证据。
"""
)

code(
    r"""
audit = pd.DataFrame([
    ["数据指纹已固定", "四份输入文件的 SHA-256 前 16 位与行数已记录（第一节）", "见 fp_df", "✅"],
    ["清洗口径复现", "从原始 JSONL 独立复现清洗规则，与主表 72,663 主键逐字段一致", f"0 差异（{len(main):,} 行）", "✅"],
    ["与第三方数据集核对", "重合期 22,362 主键全部匹配，均价最大差 ≤ 0.001 元/斤，其余字段零差异", f"最大差 {d_avg.max():.3f} 元/斤", "✅"],
    ["缺失日期", "15 天无报价，全部为春节休市两段；月均价分母用有报价天数", "；".join(f"{a}~{b}" for a, b, _ in runs), "✅"],
    ["重复与异常", "主键无重复；5 行源数据 low>avg/high<avg 保留并标注", f"重复 {dup_rows} 行；异常 {len(bad_rel)} 行", "✅"],
    ["关键数字：原始复算", "2026-11 大白菜月均价 0.316 元/斤、30 天、环比 -18.77%、同比 -54.00%", f"{nov_raw['avg']} 元/斤 / {denominator} 天 / {mom:+.2f}% / {yoy:+.2f}%", "✅"],
    ["关键数字：主表计算", "pandas 直接计算与原始复算一致", f"{from_main['avg_price_yuan_per_jin']} 元/斤", "✅"],
    ["关键数字：工具返回", "tools.monthly_stats 与独立复算一致", f"{tool_res['avg_price_yuan_per_jin']} 元/斤（{tool_res['avg_price_yuan_per_kg']} 元/公斤）", "✅"],
    ["关键数字：界面回答文本", "离线智能体回答文本中的数字与工具一致", f"{text_vals[0]} / {text_vals[1]:+.2f}% / {text_vals[2]:+.2f}% / {text_vals[3]} 天", "✅"],
    ["独立复算脚本", "scripts/recompute_key_number.py 返回码 0，全部断言通过", f"returncode={proc.returncode}", "✅"],
    ["工具层", "8 个统计工具 + 5 类图表全部可调用，错误输入返回友好提示", "见第七节输出", "✅"],
    ["必测问题", "8/8 题实际运行，均调用真实工具且关键数字断言通过", "见第八节输出", "✅"],
], columns=["审计项", "应有结果", "本次实测", "结论"])
display(audit)
print("审计结论：数据清洗口径、指标计算、工具返回与智能体回答四者一致，未发现需要修正的数值问题。")
"""
)

# ===========================================================================
# 11. 局限与复现
# ===========================================================================
md(
    r"""
## 十、适用范围、局限与复现方式

**结论的适用范围与局限（与报告第 5 章一致）**

- 单一市场（北京新发地）**挂牌批发价**，不是全国均价，也不是零售价；
- 没有成交量 / 成交额权重，所有均价、CV、季节指数、分位都是**挂牌报价的简单统计**，不能称为新发地官方"蔬菜加权平均价"，也不是"菜价指数"；
- 15 天春节休市无报价，未插值；月均价分母为有报价天数，跨月比较时需注意有效天数与品种构成差异；
- 日均价保留 3 位小数，环比 / 同比由 3 位小数月均价计算，百分比保留 2 位小数，末位可能有 ±0.01% 的舍入差；
- 价格存在源站 0.05～0.1 元的报价粒度，以及 5 行源数据价格关系异常（保留未改）；
- 2025 年没有 2024 年基期，2025 年各月同比为空；
- 所有比较均为描述性统计，**不构成因果结论**，也不构成采购指令。

**如何复现本 notebook**

1. 在本目录（`notebooks/`）打开 `菜价罗盘_数据分析与审计.ipynb`，选择任意 Python 3.10+ 内核（需 `matplotlib`、`pandas`），执行 *Restart & Run All*；
2. 也可命令行重建（会用当前 Python 重新生成并执行，保存真实输出）：

   ```bash
   python scripts/build_audit_notebook.py --execute
   ```

3. 本 notebook 的图表输出目录：`data/output/notebook/`；工具图表与数据表：`data/output/charts/`、`data/output/tables/`；
4. 关键数字的独立命令行复算：`python scripts/recompute_key_number.py`；
5. 全部单元测试：`python -m pytest tests -q`。

> 审计提示：本 notebook 的所有数字都来自上面各单元格的**真实运行输出**，不是手写文本。若你修改了 `data/` 下的数据文件，第一节的 SHA-256 指纹会变化，后续断言也会随之暴露差异。
"""
)


def build_notebook():
    import nbformat as nbf

    nb = nbf.v4.new_notebook()
    cells = []
    for kind, text in zip(CELL_TYPES, CELLS):
        if kind == "markdown":
            cells.append(nbf.v4.new_markdown_cell(text))
        else:
            cells.append(nbf.v4.new_code_cell(text))
    nb["cells"] = cells
    nb["metadata"] = {
        "kernelspec": {"display_name": "Python 3 (ipykernel)", "language": "python", "name": "python3"},
        "language_info": {"name": "python", "pygments_lexer": "ipython3"},
        "title": "菜价罗盘 · 数据分析全流程复现（审计版）",
    }
    return nb


def execute(nb, timeout: int = 900):
    from nbclient import NotebookClient

    # 确保 jupyter 启动内核时解析到的 python 就是当前解释器
    py_dir = str(Path(sys.executable).resolve().parent)
    os.environ["PATH"] = py_dir + os.pathsep + os.environ.get("PATH", "")
    client = NotebookClient(
        nb,
        timeout=timeout,
        kernel_name="python3",
        resources={"metadata": {"path": str(OUT_DIR)}},
    )
    client.execute()


def export_html(nb, html_path: Path) -> None:
    from nbconvert import HTMLExporter

    exporter = HTMLExporter(template_name="lab")
    body, _ = exporter.from_notebook_node(nb)
    html_path.write_text(body, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="生成并执行审计版 notebook")
    parser.add_argument("--execute", action="store_true", help="生成后从头执行并保存带输出的 ipynb 与 html")
    parser.add_argument("--no-html", action="store_true", help="不导出 HTML")
    args = parser.parse_args()

    import nbformat as nbf

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    nb = build_notebook()
    if args.execute:
        print("开始执行 notebook（从第一格运行到最后一格）……")
        execute(nb)
        errs = []
        for cell in nb["cells"]:
            if cell["cell_type"] != "code":
                continue
            for out in cell.get("outputs", []):
                if out.get("output_type") == "error":
                    errs.append((out.get("ename"), out.get("evalue")))
        if errs:
            print("执行过程中存在错误输出：", errs)
            return 1
        nbf.write(nb, str(IPYNB_PATH))
        print(f"已保存：{IPYNB_PATH}  （{IPYNB_PATH.stat().st_size / 1024:.0f} KB）")
        if not args.no_html:
            export_html(nb, HTML_PATH)
            print(f"已导出：{HTML_PATH}  （{HTML_PATH.stat().st_size / 1024:.0f} KB）")
    else:
        nbf.write(nb, str(IPYNB_PATH))
        print(f"已生成（未执行）：{IPYNB_PATH}")

    code_cells = sum(1 for c in nb["cells"] if c["cell_type"] == "code")
    print(f"共 {len(nb['cells'])} 个单元格（代码 {code_cells} 个，Markdown {len(nb['cells']) - code_cells} 个）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
