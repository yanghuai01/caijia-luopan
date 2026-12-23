#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""菜价罗盘 · 分析工具层（tools.py）

本模块把常用的蔬菜价格分析操作封装成确定性函数，供智能体（agent.py）根据用户的
自然语言需求自主选择与调用。所有数值均由本模块从 data/ 下的真实数据计算得出，
大语言模型只负责选择工具、传入参数和解读结果，不做心算。

数据文件（相对项目根目录）：
    data/xinfadi_veg_daily_2025-01-01_2026-12-21.csv

价格单位：
    原始/主表单位为“元/斤”；所有返回结果同时给出“元/公斤”（1 斤 = 0.5 公斤，×2）。

口径要点：
    - 主表一行 = 某日某蔬菜品种的聚合报价（同日同品多规格/多产地取 avgPrice 的算术平均）；
    - 月均价 = 该月所有“有报价日”的日品种均价的算术平均，分母为有报价天数 n_days；
    - 环比/同比 = 用保留 3 位小数后的月均价计算，百分比保留 2 位小数；
    - 波动率 CV = 样本标准差(ddof=1) / 均值 × 100%；
    - 季节指数 = 某月均价 / 12 个月均价的平均 × 100；
    - 历史分位 = 窗口内日价格 ≤ 当前价的天数 / 有效天数 × 100%；
    - 无成交量权重，以上均为挂牌报价的简单平均/统计，不是官方“加权平均价”。
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import statistics
from collections import defaultdict
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent
DATA_CSV = ROOT / "data" / "xinfadi_veg_daily_2025-01-01_2026-12-21.csv"
RAW_JSONL = ROOT / "data" / "raw" / "xinfadi_veg_quotes_2025-01-01_2026-12-21.jsonl"
OUTPUT_DIR = ROOT / "data" / "output"
CHARTS_DIR = OUTPUT_DIR / "charts"
TABLES_DIR = OUTPUT_DIR / "tables"

UNIT_NOTE = "主单位为元/斤（换算元/公斤需×2）；均为新发地挂牌报价的简单平均，非官方加权平均价。"
SIMPLE_AVG_NOTE = "无成交量权重，月均价/均价均为挂牌报价的简单平均，不能称为官方加权平均价，也不能据此做因果推断。"


# ---------------------------------------------------------------------------
# 数据加载与通用辅助
# ---------------------------------------------------------------------------
_DATA_CACHE: Optional[Dict[str, Any]] = None


def _load_data() -> Dict[str, Any]:
    """读取主分析表并按品种建立索引（只读一次，结果缓存）。"""
    global _DATA_CACHE
    if _DATA_CACHE is not None:
        return _DATA_CACHE
    if not DATA_CSV.exists():
        raise FileNotFoundError(f"找不到数据文件：{DATA_CSV}")

    rows: List[Dict[str, Any]] = []
    by_product: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    with DATA_CSV.open("r", encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            row = {
                "date": r["date"],
                "product": r["product"],
                "avg_price": float(r["avg_price"]),
                "low_price": float(r["low_price"]),
                "high_price": float(r["high_price"]),
                "n_records": int(float(r["n_records"])),
                "origin": r.get("origin") or "",
            }
            rows.append(row)
            by_product[row["product"]].append(row)

    for p in by_product:
        by_product[p].sort(key=lambda x: x["date"])

    dates = sorted({r["date"] for r in rows})
    _DATA_CACHE = {
        "rows": rows,
        "by_product": dict(by_product),
        "products": sorted(by_product),
        "dates": dates,
        "min_date": dates[0] if dates else None,
        "max_date": dates[-1] if dates else None,
        "n_rows": len(rows),
    }
    return _DATA_CACHE


def reload_data() -> None:
    """清空数据缓存（测试或数据更新后使用）。"""
    global _DATA_CACHE
    _DATA_CACHE = None


def _r(x: float, nd: int = 3) -> float:
    """四舍五入封装（保留 nd 位小数）。"""
    return round(float(x) + 0.0, nd)


def _parse_date(s: str) -> date:
    return datetime.strptime(str(s).strip(), "%Y-%m-%d").date()


def _validate_date_range(start_date: str, end_date: str) -> Tuple[Optional[date], Optional[date], Optional[Dict[str, Any]]]:
    """校验日期区间，返回 (start, end, error_dict)。"""
    data = _load_data()
    try:
        s = _parse_date(start_date)
        e = _parse_date(end_date)
    except Exception:
        return None, None, {
            "ok": False,
            "error": "日期格式错误，请使用 YYYY-MM-DD，例如 2026-11-01。",
            "data_range": [data["min_date"], data["max_date"]],
        }
    if e < s:
        return None, None, {"ok": False, "error": "结束日期不能早于开始日期。", "start_date": start_date, "end_date": end_date}
    if e < _parse_date(data["min_date"]) or s > _parse_date(data["max_date"]):
        return None, None, {
            "ok": False,
            "error": f"日期超出数据范围（{data['min_date']} ~ {data['max_date']}）。",
            "data_range": [data["min_date"], data["max_date"]],
        }
    return s, e, None


def _resolve_product(product: str) -> Tuple[Optional[str], Optional[Dict[str, Any]]]:
    """校验品种名是否存在；不存在时给出名称建议。"""
    data = _load_data()
    name = str(product or "").strip()
    if name in data["by_product"]:
        return name, None
    import difflib
    suggestions = difflib.get_close_matches(name, data["products"], n=5, cutoff=0.3)
    return None, {
        "ok": False,
        "error": f"数据中没有品种“{name}”。请使用数据中的准确名称，例如：{'、'.join(data['products'][:8])} 等。",
        "suggestions": suggestions,
    }


def _month_key(year: int, month: int) -> str:
    if not (1 <= int(month) <= 12):
        raise ValueError("month 必须在 1~12 之间")
    if not (1900 <= int(year) <= 2200):
        raise ValueError("year 不合理")
    return f"{int(year):04d}-{int(month):02d}"


def _shift_month(key: str, delta: int) -> str:
    y, m = int(key[:4]), int(key[5:7])
    idx = y * 12 + (m - 1) + delta
    ny, nm = divmod(idx, 12)
    return f"{ny:04d}-{nm + 1:02d}"


def _month_days(year: int, month: int) -> int:
    import calendar
    return calendar.monthrange(year, month)[1]


def _quantile(sorted_vals: List[float], q: float) -> Optional[float]:
    """线性插值分位数（与 numpy 默认 linear 口径一致）。"""
    n = len(sorted_vals)
    if n == 0:
        return None
    if n == 1:
        return sorted_vals[0]
    pos = (n - 1) * q
    lo = int(math.floor(pos))
    hi = min(lo + 1, n - 1)
    frac = pos - lo
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac


def _compress_ranges(dates: Iterable[str]) -> List[str]:
    """把连续日期压缩成“起~止”区间描述。"""
    ds = sorted(_parse_date(d) for d in dates)
    if not ds:
        return []
    out = []
    start = prev = ds[0]
    for d in ds[1:]:
        if d == prev + timedelta(days=1):
            prev = d
        else:
            out.append(f"{start.isoformat()}~{prev.isoformat()}" if start != prev else start.isoformat())
            start = prev = d
    out.append(f"{start.isoformat()}~{prev.isoformat()}" if start != prev else start.isoformat())
    return out


def _month_product_stats(product: str, month_key: str) -> Optional[Dict[str, Any]]:
    """某品种某月的内部统计（供 monthly_stats 与其他工具复用）。"""
    data = _load_data()
    rows = [r for r in data["by_product"].get(product, []) if r["date"][:7] == month_key]
    if not rows:
        return None
    prices = [r["avg_price"] for r in rows]
    avg = sum(prices) / len(prices)
    hi = max(rows, key=lambda r: r["avg_price"])
    lo = min(rows, key=lambda r: r["avg_price"])
    return {
        "month": month_key,
        "avg_price": _r(avg, 3),
        "avg_price_yuan_per_jin": _r(avg, 3),
        "avg_price_yuan_per_kg": _r(avg * 2, 3),
        "n_days": len(rows),
        "n_calendar_days": _month_days(int(month_key[:4]), int(month_key[5:7])),
        "n_quotes": sum(r["n_records"] for r in rows),
        "max_day": {"date": hi["date"], "avg_price_yuan_per_jin": _r(hi["avg_price"], 3)},
        "min_day": {"date": lo["date"], "avg_price_yuan_per_jin": _r(lo["avg_price"], 3)},
    }


# ---------------------------------------------------------------------------
# 工具 1：数据概况
# ---------------------------------------------------------------------------
def get_data_overview(top_n: int = 10) -> Dict[str, Any]:
    """返回数据集概况。

    用途：了解数据覆盖范围、品种数、有报价日期、缺失日期、单位与字段，用于回答
    “数据包含哪些品种/时间范围/有没有缺失”等问题。

    参数：
        top_n: 返回覆盖天数最多的前 top_n 个品种，默认 10。

    返回：
        dict，包含 ok、date_range、n_rows、n_products、n_dates_with_data、
        missing_dates_count、missing_date_ranges、unit、fields、price_range_yuan_per_jin、
        daily_rows_min/median/max、origin_missing_pct、coverage_thresholds、
        top_products_by_days、notes。
    """
    data = _load_data()
    all_dates = []
    cur = _parse_date(data["min_date"])
    end = _parse_date(data["max_date"])
    while cur <= end:
        all_dates.append(cur.isoformat())
        cur += timedelta(days=1)
    have = set(data["dates"])
    missing = [d for d in all_dates if d not in have]

    daily_counts = defaultdict(int)
    prod_days = defaultdict(int)
    for r in data["rows"]:
        daily_counts[r["date"]] += 1
        prod_days[r["product"]] += 1
    counts = list(daily_counts.values())
    prices = [r["avg_price"] for r in data["rows"]]
    origin_missing = sum(1 for r in data["rows"] if not r["origin"])

    top_products = sorted(prod_days.items(), key=lambda kv: (-kv[1], kv[0]))[: max(1, int(top_n))]
    return {
        "ok": True,
        "dataset": "北京新发地蔬菜挂牌报价（日×品种聚合表）",
        "date_range": [data["min_date"], data["max_date"]],
        "n_rows": data["n_rows"],
        "n_products": len(data["products"]),
        "n_dates_with_data": len(data["dates"]),
        "n_calendar_days": len(all_dates),
        "missing_dates_count": len(missing),
        "missing_date_ranges": _compress_ranges(missing),
        "missing_dates": missing,
        "unit": "元/斤（元/公斤=元/斤×2）",
        "fields": {
            "date": "日期 YYYY-MM-DD",
            "product": "蔬菜品名",
            "avg_price": "当日该品种均价（元/斤），同日多规格/多产地报价的算术平均",
            "low_price": "当日该品种最低价（元/斤）",
            "high_price": "当日该品种最高价（元/斤）",
            "n_records": "参与聚合的原始报价条数",
            "origin": "产地合并字符串（缺失为空）",
        },
        "price_range_yuan_per_jin": {"min": _r(min(prices), 3), "max": _r(max(prices), 3)},
        "daily_rows_min_median_max": [min(counts), statistics.median(counts), max(counts)],
        "origin_missing_pct": _r(origin_missing / len(data["rows"]) * 100, 2),
        "coverage_thresholds": {
            "ge_30_days": sum(1 for v in prod_days.values() if v >= 30),
            "ge_365_days": sum(1 for v in prod_days.values() if v >= 365),
            "under_30_days": sum(1 for v in prod_days.values() if v < 30),
        },
        "top_products_by_days": [{"product": p, "n_days": n} for p, n in top_products],
        "notes": [
            "数据为单一市场（北京新发地）挂牌批发价，不是全国均价或零售价。",
            "15 天无报价全部为春节休市，未做插值，月均价分母为有报价天数。",
            "价格单位为元/斤；无成交量权重，均为挂牌报价的简单平均。",
        ],
    }


# ---------------------------------------------------------------------------
# 工具 2：价格序列查询
# ---------------------------------------------------------------------------
def query_price_series(product: str, start_date: str, end_date: str, freq: str = "daily",
                       max_rows: int = 200) -> Dict[str, Any]:
    """查询指定品种在日期区间内的价格序列（日/周/月）。

    用途：查看某品种在区间内的价格走势明细；freq 支持 daily、weekly、monthly。

    参数：
        product: 蔬菜品名（必须与数据中的名称完全一致，例如“大白菜”）。
        start_date / end_date: YYYY-MM-DD，闭区间。
        freq: daily | weekly | monthly，默认 daily。
        max_rows: daily 序列最多返回多少行（超过时等间隔抽样并给出 truncated 提示），默认 200。

    返回：
        dict，包含 ok、product、start_date、end_date、freq、n_rows、rows、summary、unit_note。
    """
    data = _load_data()
    name, err = _resolve_product(product)
    if err:
        return err
    s, e, err = _validate_date_range(start_date, end_date)
    if err:
        return err
    # 统一为补零的 ISO 字符串（接受 2026-1-1 这类未补零输入，避免与主表 YYYY-MM-DD 字符串比较失败）
    start_date, end_date = s.isoformat(), e.isoformat()
    freq = str(freq or "daily").lower().strip()
    if freq not in {"daily", "weekly", "monthly"}:
        return {"ok": False, "error": "freq 只能是 daily、weekly 或 monthly。"}

    rows = [r for r in data["by_product"][name] if start_date <= r["date"] <= end_date]
    if not rows:
        return {"ok": False, "error": f"品种“{name}”在 {start_date} ~ {end_date} 没有报价记录。", "product": name}

    truncated = False
    total_points = len(rows)
    if freq == "daily":
        points = [{
            "date": r["date"],
            "avg_price_yuan_per_jin": _r(r["avg_price"], 3),
            "avg_price_yuan_per_kg": _r(r["avg_price"] * 2, 3),
            "n_records": r["n_records"],
            "origin": r["origin"],
        } for r in rows]
        if max_rows and len(points) > max_rows:
            # 等间隔抽样，保留首尾，并明确标注 truncated；完整走势请用 plot_price_chart
            step = (len(points) - 1) / (max_rows - 1)
            idxs = sorted({int(round(i * step)) for i in range(max_rows)})
            points = [points[i] for i in idxs]
            truncated = True
        out_rows = points
    elif freq == "monthly":
        groups = defaultdict(list)
        for r in rows:
            groups[r["date"][:7]].append(r)
        out_rows = []
        for m in sorted(groups):
            g = groups[m]
            avg = sum(x["avg_price"] for x in g) / len(g)
            out_rows.append({
                "month": m,
                "avg_price_yuan_per_jin": _r(avg, 3),
                "avg_price_yuan_per_kg": _r(avg * 2, 3),
                "n_days": len(g),
                "n_quotes": sum(x["n_records"] for x in g),
            })
    else:  # weekly
        groups = defaultdict(list)
        for r in rows:
            iso = _parse_date(r["date"]).isocalendar()
            groups[(iso[0], iso[1])].append(r)
        out_rows = []
        for (iso_y, iso_w) in sorted(groups):
            g = groups[(iso_y, iso_w)]
            avg = sum(x["avg_price"] for x in g) / len(g)
            out_rows.append({
                "week": f"{iso_y}-W{iso_w:02d}",
                "start_date": g[0]["date"],
                "end_date": g[-1]["date"],
                "avg_price_yuan_per_jin": _r(avg, 3),
                "avg_price_yuan_per_kg": _r(avg * 2, 3),
                "n_days": len(g),
                "n_quotes": sum(x["n_records"] for x in g),
            })

    prices = [r["avg_price"] for r in rows]
    return {
        "ok": True,
        "product": name,
        "start_date": start_date,
        "end_date": end_date,
        "freq": freq,
        "n_rows": len(out_rows),
        "total_daily_points": total_points,
        "truncated": truncated,
        "rows": out_rows,
        "summary": {
            "first_date": rows[0]["date"],
            "last_date": rows[-1]["date"],
            "n_days": len(rows),
            "mean_yuan_per_jin": _r(sum(prices) / len(prices), 3),
            "min_yuan_per_jin": _r(min(prices), 3),
            "max_yuan_per_jin": _r(max(prices), 3),
        },
        "unit_note": UNIT_NOTE,
        "truncated_note": "结果超过 max_rows，已等间隔抽样；完整序列见 plot_price_chart 生成的图表数据。" if truncated else None,
    }


# ---------------------------------------------------------------------------
# 工具 3：月均价与同环比
# ---------------------------------------------------------------------------
def monthly_stats(product: str, year: int, month: int) -> Dict[str, Any]:
    """计算某品种某月的月均价、有效报价天数、环比和同比。

    用途：回答“某年某月某品种月均价是多少、涨跌多少、有几天报价”等问题。

    口径：
        - 月均价 = 该月所有有报价日的日品种均价（avg_price）的算术平均，保留 3 位小数；
        - 环比 = (本月月均价 / 上月月均价 - 1) × 100%，上月无数据返回 null；
        - 同比 = (本月月均价 / 上年同月月均价 - 1) × 100%，无上年同月数据返回 null
          （2025 年没有 2024 年基期数据）。

    参数：
        product: 蔬菜品名。
        year: 年份（整数，如 2026）。
        month: 月份（1~12）。

    返回：
        dict，包含 ok、product、year、month、avg_price_yuan_per_jin、
        avg_price_yuan_per_kg、n_days、prev_month、mom_pct、same_month_last_year、
        yoy_pct、max_day、min_day、notes。
    """
    data = _load_data()
    name, err = _resolve_product(product)
    if err:
        return err
    try:
        key = _month_key(int(year), int(month))
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"年月参数错误：{exc}"}

    cur = _month_product_stats(name, key)
    if cur is None:
        return {
            "ok": False,
            "error": f"品种“{name}”在 {key} 没有报价数据（可能当天/当月源站休市，或品种当月未上市）。",
            "product": name, "month": key,
        }

    notes = []
    prev_key = _shift_month(key, -1)
    prev = _month_product_stats(name, prev_key)
    mom_pct = None
    if prev is not None:
        mom_pct = _r((cur["avg_price"] / prev["avg_price"] - 1) * 100, 2)
        prev_out = {"month": prev_key, "avg_price_yuan_per_jin": prev["avg_price"], "n_days": prev["n_days"]}
    else:
        prev_out = None
        notes.append(f"上月 {prev_key} 无报价数据，环比无法计算。")

    ly_key = f"{int(year) - 1:04d}-{int(month):02d}"
    ly = _month_product_stats(name, ly_key)
    yoy_pct = None
    if ly is not None:
        yoy_pct = _r((cur["avg_price"] / ly["avg_price"] - 1) * 100, 2)
        ly_out = {"month": ly_key, "avg_price_yuan_per_jin": ly["avg_price"], "n_days": ly["n_days"]}
    else:
        ly_out = None
        if int(year) == 2025:
            notes.append("数据从 2025-01 开始，没有 2024 年同月数据，2025 年同比无法计算。")
        else:
            notes.append(f"上年同月 {ly_key} 无报价数据，同比无法计算。")

    return {
        "ok": True,
        "product": name,
        "year": int(year),
        "month": int(month),
        "month_key": key,
        "avg_price_yuan_per_jin": cur["avg_price_yuan_per_jin"],
        "avg_price_yuan_per_kg": cur["avg_price_yuan_per_kg"],
        "n_days": cur["n_days"],
        "n_calendar_days": cur["n_calendar_days"],
        "n_quotes": cur["n_quotes"],
        "prev_month": prev_out,
        "mom_pct": mom_pct,
        "same_month_last_year": ly_out,
        "yoy_pct": yoy_pct,
        "max_day": cur["max_day"],
        "min_day": cur["min_day"],
        "notes": notes + [
            "月均价分母为该月有报价天数 n_days，不是自然日天数。",
            "环比/同比由保留 3 位小数后的月均价计算，百分比保留 2 位小数。",
            SIMPLE_AVG_NOTE,
        ],
        "unit_note": UNIT_NOTE,
    }


# ---------------------------------------------------------------------------
# 工具 4：波动率排行
# ---------------------------------------------------------------------------
def rank_volatility(start_date: str, end_date: str, top_n: int = 10, min_days: int = 365) -> Dict[str, Any]:
    """按价格变异系数（CV）对蔬菜品种做波动率排行。

    用途：回答“哪些蔬菜价格波动最大/最稳定”。只在区间内有效报价天数 >= min_days 的
    品种中排名，避免短覆盖/季节性品种造成误判。

    口径：
        CV = 样本标准差(ddof=1) / 均值 × 100%，基于区间内每日 avg_price 计算。

    参数：
        start_date / end_date: YYYY-MM-DD。
        top_n: 返回前 N 名，默认 10。
        min_days: 最少有效报价天数，全区间默认 365（短区间可传 30 或区间长度的 50%）。

    返回：
        dict，包含 ok、start_date、end_date、min_days、n_products_total、n_qualified、
        rows（rank、product、cv_pct、mean_price_yuan_per_jin/kg、min、max、n_days）、notes。
    """
    data = _load_data()
    s, e, err = _validate_date_range(start_date, end_date)
    if err:
        return err
    start_date, end_date = s.isoformat(), e.isoformat()
    try:
        top_n = int(top_n)
        min_days = int(min_days)
    except Exception:
        return {"ok": False, "error": "top_n 与 min_days 必须是整数。"}
    if top_n <= 0 or min_days < 2:
        return {"ok": False, "error": "top_n 需大于 0，min_days 至少为 2。"}

    candidates = []
    for p, plist in data["by_product"].items():
        vals = [r["avg_price"] for r in plist if start_date <= r["date"] <= end_date]
        if len(vals) < min_days or len(vals) < 2:
            continue
        mean = sum(vals) / len(vals)
        if mean <= 0:
            continue
        std = statistics.stdev(vals)
        candidates.append({
            "product": p,
            "cv_pct": _r(std / mean * 100, 2),
            "mean_price_yuan_per_jin": _r(mean, 3),
            "mean_price_yuan_per_kg": _r(mean * 2, 3),
            "min_price_yuan_per_jin": _r(min(vals), 3),
            "max_price_yuan_per_jin": _r(max(vals), 3),
            "n_days": len(vals),
        })
    candidates.sort(key=lambda x: (-x["cv_pct"], x["product"]))
    for i, row in enumerate(candidates, 1):
        row["rank"] = i
    short_days = sum(1 for p, plist in data["by_product"].items()
                     if 0 < len([r for r in plist if start_date <= r["date"] <= end_date]) < min_days)
    return {
        "ok": True,
        "start_date": start_date,
        "end_date": end_date,
        "min_days": min_days,
        "top_n": top_n,
        "n_products_total": len(data["products"]),
        "n_qualified": len(candidates),
        "n_excluded_short_coverage": short_days,
        "rows": candidates[:top_n],
        "definition": "CV = 样本标准差(ddof=1) / 区间均值 × 100%；样本为区间内每个有报价日的 avg_price。",
        "threshold_note": (
            f"仅统计区间内有效报价天数 >= {min_days} 天的品种；放宽 min_days 会让覆盖时间短或"
            "季节性上市的品种（如香椿）进入榜单，比较时应披露 n_days 与阈值。"
        ),
        "notes": [SIMPLE_AVG_NOTE],
    }


# ---------------------------------------------------------------------------
# 工具 5：季节指数
# ---------------------------------------------------------------------------
def seasonal_profile(product: str, years: Optional[Any] = None) -> Dict[str, Any]:
    """计算某品种 12 个月的月均价与季节指数。

    用途：回答“哪几个月通常最贵/最便宜、季节性如何”。

    口径：
        按月汇总该品种在指定年份（默认全部年份）的日价格，得到 1~12 月各月均价；
        季节指数 = 某月均价 / 12 个月均价的算术平均 × 100；
        要求 12 个月都有数据，否则返回不可用并说明缺哪些月份。

    参数：
        product: 蔬菜品名。
        years: 可选，None/"" 表示全部年份；可传 2025、[2025, 2026] 或 "2025,2026"。

    返回：
        dict，包含 ok、product、years_used、monthly（12 行：month、avg_price_yuan_per_jin、
        avg_price_yuan_per_kg、seasonal_index、n_days、by_year）、peak_month、trough_month、
        annual_mean_yuan_per_jin、notes。
    """
    data = _load_data()
    name, err = _resolve_product(product)
    if err:
        return err

    year_filter: Optional[List[int]] = None
    if years not in (None, "", []):
        try:
            if isinstance(years, (list, tuple, set)):
                year_filter = sorted(int(y) for y in years)
            elif isinstance(years, str):
                year_filter = sorted(int(x.strip()) for x in years.replace("，", ",").split(",") if x.strip())
            else:
                year_filter = [int(years)]
        except Exception:
            return {"ok": False, "error": "years 参数格式错误，可传 2025、[2025, 2026] 或 '2025,2026'。"}

    rows = [r for r in data["by_product"][name] if (year_filter is None or int(r["date"][:4]) in year_filter)]
    if not rows:
        return {"ok": False, "error": f"品种“{name}”在所选年份没有数据。"}

    by_month: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    years_seen = set()
    for r in rows:
        by_month[int(r["date"][5:7])].append(r)
        years_seen.add(int(r["date"][:4]))
    missing_months = [m for m in range(1, 13) if not by_month.get(m)]
    if missing_months:
        return {
            "ok": False,
            "error": f"品种“{name}”在所选年份缺少 {missing_months} 月的数据，无法计算完整的 12 个月季节指数。",
            "available_months": sorted(by_month.keys()),
            "years_used": sorted(years_seen),
        }

    month_avgs = {}
    for m in range(1, 13):
        vals = [r["avg_price"] for r in by_month[m]]
        month_avgs[m] = sum(vals) / len(vals)
    annual_mean = sum(month_avgs.values()) / 12.0

    monthly = []
    for m in range(1, 13):
        vals = [r["avg_price"] for r in by_month[m]]
        by_year: Dict[str, Any] = {}
        for y in sorted(years_seen):
            yv = [r["avg_price"] for r in by_month[m] if int(r["date"][:4]) == y]
            if yv:
                by_year[str(y)] = _r(sum(yv) / len(yv), 3)
        monthly.append({
            "month": m,
            "month_label": f"{m}月",
            "avg_price_yuan_per_jin": _r(month_avgs[m], 3),
            "avg_price_yuan_per_kg": _r(month_avgs[m] * 2, 3),
            "seasonal_index": _r(month_avgs[m] / annual_mean * 100, 1) if annual_mean else None,
            "n_days": len(vals),
            "by_year": by_year,
        })
    peak = max(monthly, key=lambda x: x["seasonal_index"])
    trough = min(monthly, key=lambda x: x["seasonal_index"])
    return {
        "ok": True,
        "product": name,
        "years_used": sorted(years_seen),
        "annual_mean_yuan_per_jin": _r(annual_mean, 3),
        "annual_mean_yuan_per_kg": _r(annual_mean * 2, 3),
        "monthly": monthly,
        "peak_month": {"month": peak["month"], "month_label": peak["month_label"], "seasonal_index": peak["seasonal_index"]},
        "trough_month": {"month": trough["month"], "month_label": trough["month_label"], "seasonal_index": trough["seasonal_index"]},
        "definition": "季节指数 = 某月多年（或指定年份）平均的日价格 / 12 个月均价的算术平均 × 100；>100 表示高于全年平均，<100 表示低于全年平均。",
        "notes": [
            "月均价分母为各月有报价天数；春节休市日期无报价不参与计算。",
            "季节指数只反映该品种在数据年份内的月度高低规律，不代表未来必然重复，也不构成因果解释。",
            SIMPLE_AVG_NOTE,
        ],
        "unit_note": UNIT_NOTE,
    }


# ---------------------------------------------------------------------------
# 工具 6：历史分位
# ---------------------------------------------------------------------------
def get_price_position(product: str, target_date: Optional[str] = None, lookback_days: int = 365) -> Dict[str, Any]:
    """计算某品种某日价格在近 lookback 天内的历史分位。

    用途：回答“现在的价格算贵还是便宜、处于历史什么位置”。

    口径：
        窗口 = [目标报价日 - (lookback_days-1) 天, 目标报价日]；
        分位 = 窗口内日价格 <= 当前价的天数 / 有效天数 × 100%；
        分位越高表示当前价在窗口内越靠前（越贵）。P25/P75/中位数用线性插值分位数。

    参数：
        product: 蔬菜品名。
        target_date: YYYY-MM-DD，默认该品种最新有报价日；若该日无报价，取该日或之前最近报价日。
        lookback_days: 回看自然日数，默认 365。

    返回：
        dict，包含 ok、product、target_date（实际报价日）、current_price_yuan_per_jin/kg、
        percentile、median、p25、p75、n_days、window_start、window_end、notes。
    """
    data = _load_data()
    name, err = _resolve_product(product)
    if err:
        return err
    try:
        lookback_days = int(lookback_days)
    except Exception:
        return {"ok": False, "error": "lookback_days 必须是整数。"}
    if lookback_days < 2:
        return {"ok": False, "error": "lookback_days 至少为 2。"}

    plist = data["by_product"][name]
    if target_date in (None, ""):
        actual = _parse_date(plist[-1]["date"])
    else:
        try:
            td = _parse_date(target_date)
        except Exception:
            return {"ok": False, "error": "target_date 格式错误，请使用 YYYY-MM-DD。"}
        eligible = [r for r in plist if _parse_date(r["date"]) <= td]
        if not eligible:
            return {"ok": False, "error": f"品种“{name}”在 {target_date} 及之前没有报价记录。", "first_date": plist[0]["date"]}
        actual = _parse_date(eligible[-1]["date"])
    actual_str = actual.isoformat()
    requested_str = td.isoformat() if target_date not in (None, "") else None
    start = actual - timedelta(days=lookback_days - 1)
    window = [r for r in plist if start.isoformat() <= r["date"] <= actual_str]
    if len(window) < 2:
        return {"ok": False, "error": f"品种“{name}”在 {start.isoformat()} ~ {actual_str} 的有效报价不足 2 天，无法计算分位。"}
    current_row = window[-1]
    vals = sorted(r["avg_price"] for r in window)
    current = current_row["avg_price"]
    n = len(vals)
    percentile = sum(1 for v in vals if v <= current) / n * 100
    median = _quantile(vals, 0.5)
    p25 = _quantile(vals, 0.25)
    p75 = _quantile(vals, 0.75)
    return {
        "ok": True,
        "product": name,
        "target_date": actual_str,
        "requested_date": requested_str,
        "date_note": None if not requested_str or actual_str == requested_str else f"指定日期无报价，使用此前最近报价日 {actual_str}。",
        "current_price_yuan_per_jin": _r(current, 3),
        "current_price_yuan_per_kg": _r(current * 2, 3),
        "percentile": _r(percentile, 2),
        "median_yuan_per_jin": _r(median, 3),
        "median_yuan_per_kg": _r(median * 2, 3),
        "p25_yuan_per_jin": _r(p25, 3),
        "p75_yuan_per_jin": _r(p75, 3),
        "price_vs_median_pct": _r((current / median - 1) * 100, 2) if median else None,
        "n_days": n,
        "window_start": start.isoformat(),
        "window_end": actual_str,
        "lookback_days": lookback_days,
        "definition": "分位 = 窗口内日价格 ≤ 当前价的天数 / 有效天数 × 100%；数值越高代表当前价在窗口内相对越高。",
        "notes": [SIMPLE_AVG_NOTE],
        "unit_note": UNIT_NOTE,
    }


# ---------------------------------------------------------------------------
# 工具 7：全市场月度概览（补充工具，用于回答“某月蔬菜整体均价/春节月份对比”）
# ---------------------------------------------------------------------------
def market_monthly_summary(months: Any) -> Dict[str, Any]:
    """计算指定月份的全品种等权蔬菜均价（含有效天数与缺失日期）。

    用途：回答“某两个月份蔬菜整体均价对比”“春节所在月份均价如何”等问题。
    口径：先对每个有报价日计算当日全部在报价蔬菜品种 avg_price 的算术平均（日市场等权均价），
    再对该月各报价日取算术平均得到月市场等权均价；同时返回日均值的中位数。
    该指标为等权简单平均，受每天在报价品种构成影响，**不是**新发地官方加权平均价。

    参数：
        months: 月份列表，如 ["2025-01", "2026-02"]；也接受逗号分隔字符串 "2025-01,2026-02"。

    返回：
        dict，包含 ok、months、rows（month、n_days、n_calendar_days、missing_days_count、
        avg_price_yuan_per_jin/kg、median_daily_avg_yuan_per_jin、avg_products_per_day、
        n_quotes、missing_dates）、comparison（两个月时给出变化率）等。
    """
    data = _load_data()
    if isinstance(months, str):
        months = [m.strip() for m in months.replace("，", ",").split(",") if m.strip()]
    if not isinstance(months, (list, tuple)) or not months:
        return {"ok": False, "error": "months 请传入月份列表，如 ['2025-01', '2026-02']。"}

    rows_out = []
    for mk in months:
        mk = str(mk).strip()
        try:
            y, m = int(mk[:4]), int(mk[5:7])
            _month_key(y, m)
        except Exception:
            return {"ok": False, "error": f"月份格式错误：{mk}，应为 YYYY-MM。"}
        mrows = [r for r in data["rows"] if r["date"][:7] == mk]
        if not mrows:
            return {"ok": False, "error": f"{mk} 没有报价数据。", "data_range": [data["min_date"], data["max_date"]]}
        by_day: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for r in mrows:
            by_day[r["date"]].append(r)
        day_means = []
        prod_counts = []
        for d in sorted(by_day):
            vals = [r["avg_price"] for r in by_day[d]]
            day_means.append(sum(vals) / len(vals))
            prod_counts.append(len(vals))
        month_avg = sum(day_means) / len(day_means)
        cal_days = _month_days(y, m)
        missing = [f"{mk}-{dd:02d}" for dd in range(1, cal_days + 1) if f"{mk}-{dd:02d}" not in by_day]
        rows_out.append({
            "month": mk,
            "year": y,
            "month_num": m,
            "avg_price_yuan_per_jin": _r(month_avg, 3),
            "avg_price_yuan_per_kg": _r(month_avg * 2, 3),
            "median_daily_avg_yuan_per_jin": _r(statistics.median(day_means), 3),
            "n_days": len(by_day),
            "n_calendar_days": cal_days,
            "missing_days_count": len(missing),
            "missing_dates": missing,
            "avg_products_per_day": _r(sum(prod_counts) / len(prod_counts), 1),
            "n_quotes": sum(r["n_records"] for r in mrows),
        })

    comparison = None
    if len(rows_out) == 2:
        a, b = rows_out
        comparison = {
            "from_month": a["month"],
            "to_month": b["month"],
            "change_pct": _r((b["avg_price_yuan_per_jin"] / a["avg_price_yuan_per_jin"] - 1) * 100, 2),
            "note": "两个月份在报价天数、在报价品种构成上可能不同，变化率仅作描述比较，不能归因于单一因素（如春节）。",
        }
    return {
        "ok": True,
        "months": [r["month"] for r in rows_out],
        "rows": rows_out,
        "comparison": comparison,
        "definition": "月市场等权均价 = 当月各报价日的“全品种 avg_price 算术平均”再对报价日取算术平均；分母为有报价天数。",
        "notes": [
            "这是全品种等权简单平均，不是新发地官方蔬菜加权平均价；品种构成变化会影响均值。",
            "春节休市等无报价日期不参与平均，但会使当月有效天数减少；比较时需披露 n_days 与缺失日期。",
            SIMPLE_AVG_NOTE,
        ],
        "unit_note": UNIT_NOTE,
    }


# ---------------------------------------------------------------------------
# 工具 8：绘图
# ---------------------------------------------------------------------------
def _setup_matplotlib():
    """延迟导入 matplotlib 并配置中文字体；返回 pyplot 模块。"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Arial Unicode MS", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    return plt


def _unit_factor(unit: str) -> Tuple[str, float, str]:
    u = str(unit or "元/斤").strip().lower()
    if u in {"元/斤", "yuan_per_jin", "jin", "元每斤"}:
        return "元/斤", 1.0, "jin"
    if u in {"元/公斤", "yuan_per_kg", "kg", "元每公斤"}:
        return "元/公斤", 2.0, "kg"
    raise ValueError("unit 只支持 '元/斤' 或 '元/公斤'。")


def _chart_stem(chart_type: str, params: Dict[str, Any]) -> str:
    sig = json.dumps({"type": chart_type, "params": params}, ensure_ascii=False, sort_keys=True)
    h = hashlib.md5(sig.encode("utf-8")).hexdigest()[:8]
    return f"{chart_type}_{h}"


def _save_table(rows: List[Dict[str, Any]], table_path: Path) -> None:
    table_path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        return
    keys = list(rows[0].keys())
    with table_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        for r in rows:
            w.writerow(r)


def plot_price_chart(chart_type: str, product: Optional[str] = None, start_date: Optional[str] = None,
                     end_date: Optional[str] = None, top_n: int = 10, unit: str = "元/斤",
                     min_days: int = 365) -> Dict[str, Any]:
    """生成统计图表并保存 PNG（及对应数据 CSV）。

    用途：把价格趋势/月均价/波动率排行/季节分布/热力图画出来，返回图片路径与实际使用的数据表。

    参数：
        chart_type: trend（日价格走势）| monthly_bar（月均价柱状图）|
                    volatility_bar（波动率排行条形图）| seasonal_box（各月价格分布箱线图）|
                    heatmap（核心品种季节指数热力图）。
        product: trend / monthly_bar / seasonal_box 必填，蔬菜品名。
        start_date / end_date: 可选，YYYY-MM-DD；默认使用该品种/全数据范围。
        top_n: volatility_bar / heatmap 的品种数，默认 10。
        unit: 展示单位，'元/斤' 或 '元/公斤'，默认 '元/斤'。
        min_days: volatility_bar 的最少有效天数，默认 365。

    返回：
        dict，包含 ok、chart_type、chart_path（相对项目根目录）、table_path、unit、
        n_points、data（绘图所用数据摘要/明细）、generated_at、notes。
    """
    try:
        label, factor, unit_tag = _unit_factor(unit)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    chart_type = str(chart_type or "").strip().lower()
    supported = {"trend", "monthly_bar", "volatility_bar", "seasonal_box", "heatmap"}
    if chart_type not in supported:
        return {"ok": False, "error": f"不支持的 chart_type：{chart_type}。支持：{sorted(supported)}"}

    # 统一日期为补零的 ISO 字符串（绘图筛选与 _validate_date_range 使用同一口径）
    try:
        if start_date:
            start_date = _parse_date(start_date).isoformat()
        if end_date:
            end_date = _parse_date(end_date).isoformat()
    except Exception:
        return {"ok": False, "error": "日期格式错误，请使用 YYYY-MM-DD，例如 2026-11-01。"}
    if start_date and end_date:
        _, _, _err = _validate_date_range(start_date, end_date)
        if _err:
            return _err

    data = _load_data()
    CHARTS_DIR.mkdir(parents=True, exist_ok=True)
    TABLES_DIR.mkdir(parents=True, exist_ok=True)
    plt = _setup_matplotlib()
    generated_at = datetime.now().isoformat(timespec="seconds")

    # 统一默认日期范围
    def _range_or_default(prod: Optional[str]) -> Tuple[str, str]:
        if start_date and end_date:
            return start_date, end_date
        if prod and prod in data["by_product"]:
            pl = data["by_product"][prod]
            return (start_date or pl[0]["date"]), (end_date or pl[-1]["date"])
        return (start_date or data["min_date"]), (end_date or data["max_date"])

    try:
        if chart_type == "trend":
            name, err = _resolve_product(product or "")
            if err:
                return err
            sd, ed = _range_or_default(name)
            _, _, err = _validate_date_range(sd, ed)
            if err:
                return err
            rows = [r for r in data["by_product"][name] if sd <= r["date"] <= ed]
            if not rows:
                return {"ok": False, "error": f"品种“{name}”在 {sd} ~ {ed} 没有数据。"}
            xs = [_parse_date(r["date"]) for r in rows]
            ys = [r["avg_price"] * factor for r in rows]
            fig, ax = plt.subplots(figsize=(10, 4.6), dpi=150)
            ax.plot(xs, ys, color="#c0392b", linewidth=1.4, label=f"日均价（{label}）")
            if len(ys) >= 14:
                win = 7
                ma = [sum(ys[max(0, i - win + 1): i + 1]) / len(ys[max(0, i - win + 1): i + 1]) for i in range(len(ys))]
                ax.plot(xs, ma, color="#2c3e50", linewidth=1.2, linestyle="--", label="7日移动平均")
            ax.set_title(f"{name}日价格走势（{sd} ~ {ed}，{label}）", fontsize=13)
            ax.set_xlabel("日期")
            ax.set_ylabel(f"均价（{label}）")
            ax.grid(alpha=0.25, linestyle=":")
            ax.legend(loc="best", fontsize=9)
            fig.autofmt_xdate(rotation=30, ha="right")
            fig.tight_layout()
            stem = _chart_stem(chart_type, {"product": name, "start": sd, "end": ed, "unit": unit_tag})
            png_path = CHARTS_DIR / f"{stem}.png"
            fig.savefig(png_path, dpi=150)
            plt.close(fig)
            table_rows = [{
                "date": r["date"],
                "product": name,
                "avg_price_yuan_per_jin": _r(r["avg_price"], 3),
                "avg_price_yuan_per_kg": _r(r["avg_price"] * 2, 3),
                "n_records": r["n_records"],
            } for r in rows]
            data_payload = {"points": table_rows}
            n_points = len(table_rows)

        elif chart_type == "monthly_bar":
            name, err = _resolve_product(product or "")
            if err:
                return err
            sd, ed = _range_or_default(name)
            _, _, err = _validate_date_range(sd, ed)
            if err:
                return err
            rows = [r for r in data["by_product"][name] if sd <= r["date"] <= ed]
            if not rows:
                return {"ok": False, "error": f"品种“{name}”在 {sd} ~ {ed} 没有数据。"}
            by_m: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
            for r in rows:
                by_m[r["date"][:7]].append(r)
            table_rows = []
            for mk in sorted(by_m):
                g = by_m[mk]
                avg = sum(x["avg_price"] for x in g) / len(g)
                table_rows.append({
                    "month": mk,
                    "product": name,
                    "avg_price_yuan_per_jin": _r(avg, 3),
                    "avg_price_yuan_per_kg": _r(avg * 2, 3),
                    "n_days": len(g),
                })
            xs = [r["month"] for r in table_rows]
            ys = [r["avg_price_yuan_per_kg"] if unit_tag == "kg" else r["avg_price_yuan_per_jin"] for r in table_rows]
            fig, ax = plt.subplots(figsize=(11, 4.6), dpi=150)
            bars = ax.bar(xs, ys, color="#3b7dd8", edgecolor="white")
            ax.set_title(f"{name}月均价（{sd} ~ {ed}，{label}）", fontsize=13)
            ax.set_xlabel("月份")
            ax.set_ylabel(f"月均价（{label}）")
            ax.grid(axis="y", alpha=0.25, linestyle=":")
            plt.setp(ax.get_xticklabels(), rotation=60, ha="right", fontsize=8)
            for b, v in zip(bars, ys):
                ax.text(b.get_x() + b.get_width() / 2, v, f"{v:.2f}", ha="center", va="bottom", fontsize=7, rotation=90)
            ax.set_ylim(0, max(ys) * 1.18 if ys else 1)
            fig.tight_layout()
            stem = _chart_stem(chart_type, {"product": name, "start": sd, "end": ed, "unit": unit_tag})
            png_path = CHARTS_DIR / f"{stem}.png"
            fig.savefig(png_path, dpi=150)
            plt.close(fig)
            data_payload = {"points": table_rows}
            n_points = len(table_rows)

        elif chart_type == "volatility_bar":
            sd, ed = _range_or_default(None)
            res = rank_volatility(sd, ed, top_n=int(top_n), min_days=int(min_days))
            if not res.get("ok"):
                return res
            rows_r = list(reversed(res["rows"]))  # 横向条形图从上到下由高到低
            names = [r["product"] for r in rows_r]
            cvs = [r["cv_pct"] for r in rows_r]
            fig, ax = plt.subplots(figsize=(9.5, max(4.2, 0.42 * len(rows_r) + 1.2)), dpi=150)
            bars = ax.barh(names, cvs, color="#e67e22", edgecolor="white")
            ax.set_title(f"蔬菜价格波动率 Top {len(rows_r)}（CV%，{sd} ~ {ed}，至少 {min_days} 天）", fontsize=13)
            ax.set_xlabel("变异系数 CV（%）= 样本标准差 / 均值 × 100%")
            ax.set_ylabel("品种")
            ax.grid(axis="x", alpha=0.25, linestyle=":")
            for b, v in zip(bars, cvs):
                ax.text(v, b.get_y() + b.get_height() / 2, f" {v:.1f}%", va="center", fontsize=8)
            ax.set_xlim(0, max(cvs) * 1.16 if cvs else 1)
            fig.tight_layout()
            stem = _chart_stem(chart_type, {"start": sd, "end": ed, "top_n": int(top_n), "min_days": int(min_days)})
            png_path = CHARTS_DIR / f"{stem}.png"
            fig.savefig(png_path, dpi=150)
            plt.close(fig)
            table_rows = res["rows"]
            data_payload = {"rows": table_rows, "threshold_note": res.get("threshold_note")}
            n_points = len(table_rows)

        elif chart_type == "seasonal_box":
            name, err = _resolve_product(product or "")
            if err:
                return err
            sd, ed = _range_or_default(name)
            _, _, err = _validate_date_range(sd, ed)
            if err:
                return err
            rows = [r for r in data["by_product"][name] if sd <= r["date"] <= ed]
            if not rows:
                return {"ok": False, "error": f"品种“{name}”在 {sd} ~ {ed} 没有数据。"}
            by_m = defaultdict(list)
            for r in rows:
                by_m[int(r["date"][5:7])].append(r["avg_price"] * factor)
            months = sorted(by_m)
            box_data = [by_m[m] for m in months]
            table_rows = []
            for m in months:
                vals = sorted(by_m[m])
                table_rows.append({
                    "month": m,
                    "n_days": len(vals),
                    "min": _r(vals[0], 3),
                    "p25": _r(_quantile(vals, 0.25), 3),
                    "median": _r(_quantile(vals, 0.5), 3),
                    "p75": _r(_quantile(vals, 0.75), 3),
                    "max": _r(vals[-1], 3),
                    "unit": label,
                })
            fig, ax = plt.subplots(figsize=(11, 4.8), dpi=150)
            ax.boxplot(box_data, tick_labels=[f"{m}月\n(n={len(by_m[m])})" for m in months], showfliers=False, patch_artist=True,
                       boxprops=dict(facecolor="#d6eaf8", edgecolor="#2471a3"),
                       medianprops=dict(color="#c0392b", linewidth=1.6))
            ax.set_title(f"{name}各月价格分布（{sd} ~ {ed}，{label}）", fontsize=13)
            ax.set_xlabel("月份（n=有报价天数）")
            ax.set_ylabel(f"日价格（{label}）")
            ax.grid(axis="y", alpha=0.25, linestyle=":")
            fig.tight_layout()
            stem = _chart_stem(chart_type, {"product": name, "start": sd, "end": ed, "unit": unit_tag})
            png_path = CHARTS_DIR / f"{stem}.png"
            fig.savefig(png_path, dpi=150)
            plt.close(fig)
            data_payload = {"rows": table_rows}
            n_points = len(table_rows)

        else:  # heatmap
            sd = start_date or data["min_date"]
            ed = end_date or data["max_date"]
            _, _, err = _validate_date_range(sd, ed)
            if err:
                return err
            # 选区间内覆盖天数最多的 top_n 个品种（要求 12 个月都有数据）
            prod_days = []
            for p, plist in data["by_product"].items():
                pr = [r for r in plist if sd <= r["date"] <= ed]
                months_have = {int(r["date"][5:7]) for r in pr}
                if len(months_have) == 12 and len(pr) >= 365:
                    prod_days.append((p, len(pr)))
            prod_days.sort(key=lambda kv: (-kv[1], kv[0]))
            selected = [p for p, _ in prod_days[: max(1, int(top_n))]]
            if not selected:
                return {"ok": False, "error": "没有满足“12 个月均有报价且 >=365 天”的品种可绘制热力图。"}
            matrix = []
            table_rows = []
            for p in selected:
                pr = [r for r in data["by_product"][p] if sd <= r["date"] <= ed]
                by_m = defaultdict(list)
                for r in pr:
                    by_m[int(r["date"][5:7])].append(r["avg_price"] * factor)
                m_avgs = [sum(by_m[m]) / len(by_m[m]) if by_m[m] else None for m in range(1, 13)]
                base = sum(v for v in m_avgs if v is not None) / 12
                row_idx = [round(v / base * 100, 1) if v is not None else float("nan") for v in m_avgs]
                matrix.append(row_idx)
                table_rows.append({"product": p, **{f"{m}月": row_idx[m - 1] for m in range(1, 13)}})
            fig, ax = plt.subplots(figsize=(12, max(4.8, 0.36 * len(selected) + 1.6)), dpi=150)
            im = ax.imshow(matrix, aspect="auto", cmap="RdYlGn_r", vmin=60, vmax=140)
            ax.set_xticks(range(12))
            ax.set_xticklabels([f"{m}月" for m in range(1, 13)])
            ax.set_yticks(range(len(selected)))
            ax.set_yticklabels(selected, fontsize=8)
            ax.set_title(f"核心品种季节指数热力图（{sd} ~ {ed}，月均价/年均价×100）", fontsize=13)
            for i in range(len(selected)):
                for j in range(12):
                    ax.text(j, i, f"{matrix[i][j]:.0f}", ha="center", va="center", fontsize=7)
            cbar = fig.colorbar(im, ax=ax, fraction=0.025, pad=0.02)
            cbar.set_label("季节指数（100=该品种年均价）")
            fig.tight_layout()
            stem = _chart_stem(chart_type, {"start": sd, "end": ed, "top_n": int(top_n), "unit": unit_tag})
            png_path = CHARTS_DIR / f"{stem}.png"
            fig.savefig(png_path, dpi=150)
            plt.close(fig)
            data_payload = {"rows": table_rows}
            n_points = len(table_rows)

    except Exception as exc:  # noqa: BLE001
        try:
            plt.close("all")
        except Exception:
            pass
        return {"ok": False, "error": f"绘图失败：{type(exc).__name__}: {exc}"}

    table_path = TABLES_DIR / f"{stem}.csv"
    _save_table(table_rows if chart_type != "seasonal_box" else table_rows, table_path)
    # 无量纲/指数图表不能标成“元/斤”，否则会误导在线大模型与读者
    if chart_type == "volatility_bar":
        out_unit = "变异系数 CV（%）"
    elif chart_type == "heatmap":
        out_unit = "季节指数（100=该品种年均价）"
    else:
        out_unit = label
    return {
        "ok": True,
        "chart_type": chart_type,
        "chart_path": png_path.resolve().relative_to(ROOT.resolve()).as_posix(),
        "table_path": table_path.resolve().relative_to(ROOT.resolve()).as_posix(),
        "unit": out_unit,
        "n_points": n_points,
        "data": data_payload,
        "generated_at": generated_at,
        "notes": [
            "图表基于新发地挂牌报价的简单平均，非官方加权指数。",
            "图中纵轴/数值单位：" + out_unit + "；数据时间范围与定义见标题与指标口径说明。",
        ],
    }


# ---------------------------------------------------------------------------
# 工具注册表与 OpenAI 兼容工具描述
# ---------------------------------------------------------------------------
TOOLS = {
    "get_data_overview": get_data_overview,
    "query_price_series": query_price_series,
    "monthly_stats": monthly_stats,
    "rank_volatility": rank_volatility,
    "seasonal_profile": seasonal_profile,
    "get_price_position": get_price_position,
    "market_monthly_summary": market_monthly_summary,
    "plot_price_chart": plot_price_chart,
}

TOOL_SCHEMAS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_data_overview",
            "description": "查看数据集概况：日期范围、品种数、有报价天数、缺失日期、单位、字段说明与覆盖天数最多的品种。用户问数据覆盖范围、有哪些品种、有没有缺失时调用。",
            "parameters": {
                "type": "object",
                "properties": {"top_n": {"type": "integer", "description": "返回覆盖天数最多的前 N 个品种，默认 10"}},
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_price_series",
            "description": "查询某蔬菜品种在指定日期区间内的价格序列，支持日/周/月频率。适合查看价格明细和走势数据。",
            "parameters": {
                "type": "object",
                "properties": {
                    "product": {"type": "string", "description": "蔬菜品名，必须与数据中名称一致，如 大白菜、菠菜、番茄、土豆"},
                    "start_date": {"type": "string", "description": "开始日期 YYYY-MM-DD"},
                    "end_date": {"type": "string", "description": "结束日期 YYYY-MM-DD"},
                    "freq": {"type": "string", "enum": ["daily", "weekly", "monthly"], "description": "频率，默认 daily"},
                },
                "required": ["product", "start_date", "end_date"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "monthly_stats",
            "description": "计算某品种某月的月均价、有报价天数、环比和同比。用户问某年某月某品种价格、涨跌幅、报价天数时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "product": {"type": "string", "description": "蔬菜品名"},
                    "year": {"type": "integer", "description": "年份，如 2026"},
                    "month": {"type": "integer", "description": "月份 1~12"},
                },
                "required": ["product", "year", "month"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "rank_volatility",
            "description": "按价格变异系数 CV 对蔬菜品种做波动率排行，可设置最少有效天数门槛。用户问哪些蔬菜价格波动最大/最稳定时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "start_date": {"type": "string", "description": "开始日期 YYYY-MM-DD"},
                    "end_date": {"type": "string", "description": "结束日期 YYYY-MM-DD"},
                    "top_n": {"type": "integer", "description": "返回前 N 名，默认 10"},
                    "min_days": {"type": "integer", "description": "最少有效报价天数，全区间默认 365，短区间可传 30"},
                },
                "required": ["start_date", "end_date"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "seasonal_profile",
            "description": "计算某品种 12 个月的月均价与季节指数，识别最贵/最便宜月份。用户问哪几个月通常最贵、季节性规律时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "product": {"type": "string", "description": "蔬菜品名"},
                    "years": {"type": "string", "description": "可选年份，如 '2025,2026'；不填表示全部年份"},
                },
                "required": ["product"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_price_position",
            "description": "计算某品种某日价格在近 lookback_days 天内的历史分位、中位数、P25/P75。用户问现在价格算贵还是便宜、处于历史什么分位时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "product": {"type": "string", "description": "蔬菜品名"},
                    "target_date": {"type": "string", "description": "可选目标日期 YYYY-MM-DD，默认最新有报价日"},
                    "lookback_days": {"type": "integer", "description": "回看自然日数，默认 365"},
                },
                "required": ["product"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "market_monthly_summary",
            "description": "计算指定月份的全品种等权蔬菜均价、有效报价天数、缺失日期，并可对比两个月份。用户问某月蔬菜整体均价、春节月份均价对比时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "months": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "月份列表，格式 YYYY-MM，如 ['2025-01', '2026-02']",
                    }
                },
                "required": ["months"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "plot_price_chart",
            "description": "生成图表并保存 PNG：trend 日价格走势（需 product）、monthly_bar 月均价柱状图（需 product）、volatility_bar 波动率排行、seasonal_box 各月价格分布箱线图（需 product）、heatmap 核心品种季节指数热力图。",
            "parameters": {
                "type": "object",
                "properties": {
                    "chart_type": {"type": "string", "enum": ["trend", "monthly_bar", "volatility_bar", "seasonal_box", "heatmap"]},
                    "product": {"type": "string", "description": "trend/monthly_bar/seasonal_box 必填"},
                    "start_date": {"type": "string", "description": "可选开始日期 YYYY-MM-DD"},
                    "end_date": {"type": "string", "description": "可选结束日期 YYYY-MM-DD"},
                    "top_n": {"type": "integer", "description": "默认 10"},
                    "unit": {"type": "string", "enum": ["元/斤", "元/公斤"], "description": "展示单位，默认 元/斤"},
                    "min_days": {"type": "integer", "description": "volatility_bar 最少有效天数，默认 365"},
                },
                "required": ["chart_type"],
                "additionalProperties": False,
            },
        },
    },
]


def execute_tool(name: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """按名称执行工具并捕获参数错误，返回统一结构的字典。

    参数：
        name: 工具名（必须在 TOOLS 中）。
        arguments: 工具参数字典。

    返回：
        工具函数的返回字典；未知工具或参数错误时返回 {"ok": False, "error": ...}。
    """
    fn = TOOLS.get(name)
    if fn is None:
        return {"ok": False, "error": f"未知工具：{name}", "available_tools": list(TOOLS)}
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        return {"ok": False, "error": "工具参数必须是一个 JSON 对象（dict）。", "tool": name}
    try:
        return fn(**arguments)
    except TypeError as exc:
        return {"ok": False, "error": f"工具参数错误（{name}）：{exc}", "tool": name}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"工具执行异常（{name}）：{type(exc).__name__}: {exc}", "tool": name}


if __name__ == "__main__":
    # 简单自测：打印数据概况
    print(json.dumps(get_data_overview(top_n=5), ensure_ascii=False, indent=2))
