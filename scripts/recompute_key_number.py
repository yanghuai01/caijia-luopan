#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""关键数字独立复算脚本：2026 年 11 月大白菜月均价（元/斤与元/公斤）、环比、同比、有效报价天数。

复算原则：
    - **只从原始报价 JSONL** 出发（不调用 tools.py 的任何计算函数），按指标口径重新筛选、聚合；
    - 每一步打印原始记录条数、每日均价、分子、分母、除法与取整；
    - 分别与 (1) 清洗后的主表 CSV、(2) tools.monthly_stats 工具返回值、
      (3) agent 离线回答文本（界面显示值）逐项核对，任何不一致都会 AssertionError 退出。

用法：
    python scripts/recompute_key_number.py
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

RAW_JSONL = ROOT / "data" / "raw" / "xinfadi_veg_quotes_2025-01-01_2026-12-21.jsonl"
MAIN_CSV = ROOT / "data" / "xinfadi_veg_daily_2025-01-01_2026-12-21.csv"
LOG_PATH = ROOT / "data" / "output" / "recompute_key_number_log.txt"

PRODUCT = "大白菜"
TARGET = ("2026", "11")
PREV = ("2026", "10")
LY = ("2025", "11")

_lines = []


def log(*args):
    text = " ".join(str(a) for a in args)
    print(text)
    _lines.append(text)


def raw_month_daily(product: str, year: str, month: str):
    """独立复算：直接从原始 JSONL 计算某品种某月每日均价（元/斤，保留 3 位小数）。"""
    by_day = defaultdict(list)
    raw_records = 0
    with RAW_JSONL.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            if r.get("prodCat") != "蔬菜" or r.get("unitInfo") != "斤":
                continue
            d = str(r.get("pubDate", ""))[:10]
            if r.get("prodName") != product or d[:4] != year or d[5:7] != month:
                continue
            avg = float(r["avgPrice"])
            if avg <= 0:
                continue
            by_day[d].append(avg)
            raw_records += 1
    daily = {d: round(sum(v) / len(v), 3) for d, v in sorted(by_day.items())}
    return daily, raw_records, by_day


def month_value(product: str, year: str, month: str):
    daily, n_raw, by_day = raw_month_daily(product, year, month)
    n_days = len(daily)
    total = sum(daily.values())
    avg = round(total / n_days, 3) if n_days else None
    return {"daily": daily, "n_quotes": n_raw, "n_days": n_days, "sum_daily_avg": round(total, 6), "avg": avg, "by_day": by_day}


def main() -> int:
    log("=" * 78)
    log("关键数字独立复算：2026 年 11 月大白菜月均价、环比、同比、有效报价天数")
    log("原始文件：", RAW_JSONL.relative_to(ROOT).as_posix())
    log("=" * 78)

    # 1) 从原始 JSONL 独立复算
    cur = month_value(PRODUCT, *TARGET)
    prev = month_value(PRODUCT, *PREV)
    ly = month_value(PRODUCT, *LY)

    log("\n【第 1 步】原始记录筛选与日聚合（2026-11 大白菜）")
    log(f"满足“蔬菜 + 斤 + 大白菜 + 2026-11 + avgPrice>0”的原始报价记录：{cur['n_quotes']} 条，覆盖 {cur['n_days']} 个有报价日")
    for d in sorted(cur["daily"]):
        vals = cur["by_day"][d]
        log(f"  {d}: 原始 {len(vals)} 条 {vals} → 日均价 = {sum(vals):.3f} / {len(vals)} = {cur['daily'][d]:.3f} 元/斤")

    log("\n【第 2 步】月均价")
    log(f"2026-11 各日报价日元均价之和（分子）= {cur['sum_daily_avg']:.3f}")
    log(f"2026-11 有报价天数（分母）= {cur['n_days']}（自然日 30 天）")
    log(f"月均价 = {cur['sum_daily_avg']:.3f} / {cur['n_days']} = {cur['avg']:.3f} 元/斤（保留 3 位小数）")
    log(f"换算元/公斤：{cur['avg']:.3f} × 2 = {round(cur['avg'] * 2, 3):.3f} 元/公斤")

    log("\n【第 3 步】环比与同比")
    mom = round((cur["avg"] / prev["avg"] - 1) * 100, 2)
    yoy = round((cur["avg"] / ly["avg"] - 1) * 100, 2)
    log(f"2026-10 月均价 = {prev['avg']:.3f} 元/斤（{prev['n_days']} 天，{prev['n_quotes']} 条原始报价）")
    log(f"2025-11 月均价 = {ly['avg']:.3f} 元/斤（{ly['n_days']} 天，{ly['n_quotes']} 条原始报价）")
    log(f"环比 = ({cur['avg']:.3f} / {prev['avg']:.3f} − 1) × 100% = {mom:+.2f}%")
    log(f"同比 = ({cur['avg']:.3f} / {ly['avg']:.3f} − 1) × 100% = {yoy:+.2f}%")

    expected = {
        "avg_price_yuan_per_jin": cur["avg"],
        "avg_price_yuan_per_kg": round(cur["avg"] * 2, 3),
        "n_days": cur["n_days"],
        "prev_avg": prev["avg"],
        "mom_pct": mom,
        "ly_avg": ly["avg"],
        "yoy_pct": yoy,
    }

    # 2) 对照主表 CSV（独立读取）
    log("\n【第 4 步】对照清洗后主表 CSV")
    import csv
    csv_days = []
    with MAIN_CSV.open("r", encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            if r["product"] == PRODUCT and r["date"][:7] == "2026-11":
                csv_days.append(r)
    csv_avg = round(sum(float(r["avg_price"]) for r in csv_days) / len(csv_days), 3)
    log(f"主表中 2026-11 大白菜：{len(csv_days)} 行，均价合计 {sum(float(r['avg_price']) for r in csv_days):.3f}，均值 {csv_avg:.3f} 元/斤")
    assert len(csv_days) == cur["n_days"], "主表天数与原始复算不一致"
    assert csv_avg == cur["avg"], "主表月均价与原始复算不一致"
    log("主表与原始复算一致 ✓")

    # 3) 对照 tools.monthly_stats
    log("\n【第 5 步】对照 tools.monthly_stats 工具返回值")
    import tools
    res = tools.monthly_stats(PRODUCT, 2026, 11)
    assert res["ok"], res
    tool_vals = {
        "avg_price_yuan_per_jin": res["avg_price_yuan_per_jin"],
        "avg_price_yuan_per_kg": res["avg_price_yuan_per_kg"],
        "n_days": res["n_days"],
        "prev_avg": res["prev_month"]["avg_price_yuan_per_jin"],
        "mom_pct": res["mom_pct"],
        "ly_avg": res["same_month_last_year"]["avg_price_yuan_per_jin"],
        "yoy_pct": res["yoy_pct"],
    }
    for k in expected:
        log(f"  {k:26s} 复算={expected[k]!r:>10} | 工具={tool_vals[k]!r:>10} | {'一致' if expected[k] == tool_vals[k] else '不一致'}")
        assert expected[k] == tool_vals[k], f"{k} 复算与工具不一致：{expected[k]} vs {tool_vals[k]}"
    log("工具返回与原始复算一致 ✓")

    # 4) 对照界面显示值（离线回答文本；在线模式由同一工具返回驱动）
    log("\n【第 6 步】对照智能体回答文本（界面显示值）")
    import agent
    ans = agent.answer("2026 年 11 月大白菜的月均价是多少？环比、同比各是多少？有多少天有报价？", mode="offline")
    text = ans["answer"]
    required_strings = [
        f"{cur['avg']:.3f} 元/斤", f"{round(cur['avg'] * 2, 3):.3f} 元/公斤",
        f"{mom:+.2f}%", f"{yoy:+.2f}%", f"{cur['n_days']} 天",
    ]
    for s in required_strings:
        present = s in text
        log(f"  回答文本包含 {s!r}: {'是' if present else '否'}")
        assert present, f"回答文本缺少期望显示值 {s!r}"
    log("界面显示值与复算/工具一致 ✓")

    log("\n" + "=" * 78)
    log("结论：原始 JSONL 独立复算 = 清洗主表 = tools.monthly_stats 返回值 = 智能体回答文本，全部一致。")
    log(f"关键数字：2026-11 大白菜月均价 {cur['avg']:.3f} 元/斤（{round(cur['avg']*2, 3):.3f} 元/公斤），"
        f"有效报价 {cur['n_days']} 天，环比 {mom:+.2f}%，同比 {yoy:+.2f}%。")
    log("=" * 78)

    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOG_PATH.write_text("\n".join(_lines), encoding="utf-8")
    print(f"\n复算日志已保存：{LOG_PATH.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
