#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""运行 8 个必测问题，保存工具调用记录，并对每题关键数字做独立复算核对。

独立复算说明：
    - 本脚本的独立复算部分只读取 data/raw/xinfadi_veg_quotes_2025-01-01_2026-12-21.jsonl，
      用独立的筛选/聚合代码重新计算（不调用 tools.py 的计算函数），用于交叉验证。
    - 当前环境未配置大模型密钥，因此使用 agent 的离线演示模式（真实工具调用、本地规则路由）；
      在线模式代码已实现，配置 DASHSCOPE_API_KEY / OPENAI_API_KEY 后自动切换。

输出：
    data/output/test_runs/q01_*.json ... q08_*.json
    data/output/test_runs/summary.md
    data/output/test_runs/all_results.json
"""

from __future__ import annotations

import csv
import json
import math
import statistics
import sys
import time
import urllib.parse
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import agent  # noqa: E402

RAW_JSONL = ROOT / "data" / "raw" / "xinfadi_veg_quotes_2025-01-01_2026-12-21.jsonl"
OUT_DIR = ROOT / "data" / "output" / "test_runs"

QUESTIONS = [
    ("Q1", "2026 年 11 月大白菜的月均价是多少？环比、同比各是多少？有多少天有报价？"),
    ("Q2", "2025-01-01 到 2026-12-21 哪些蔬菜价格波动最大？给出前 10 名（至少 365 天数据）并画图；再说明把门槛放宽到 30 天会有什么变化。"),
    ("Q3", "菠菜哪几个月通常最贵？用季节指数说明。"),
    ("Q4", "2026 年 8 月番茄的月均价，与 2025 年 8 月相比涨跌多少？"),
    ("Q5", "最新一天土豆的价格处于过去一年的什么分位？中位数是多少？"),
    ("Q6", "画出 2026 年黄瓜的日价格走势图（元/公斤）。"),
    ("Q7", "2025 年和 2026 年春节所在月份（2025-01、2026-02）的蔬菜均价对比，并说明缺失日期的影响。"),
    ("Q8", "2026 年 7 月大白菜为什么涨价？"),
]


# ---------------------------------------------------------------------------
# 独立复算（只读原始 JSONL，不调用 tools.py）
# ---------------------------------------------------------------------------
def build_independent_daily():
    """从原始蔬菜报价独立构建 product -> {date: avg_price}（元/斤，3 位小数）。"""
    buckets = defaultdict(lambda: defaultdict(list))
    with RAW_JSONL.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            if r.get("prodCat") != "蔬菜" or r.get("unitInfo") != "斤":
                continue
            d = str(r.get("pubDate", ""))[:10]
            avg = float(r["avgPrice"])
            if not d or avg <= 0:
                continue
            buckets[str(r["prodName"])][d].append(avg)
    daily = {}
    for p, dm in buckets.items():
        daily[p] = {d: round(sum(v) / len(v), 3) for d, v in dm.items()}
    return daily


def month_avg(series, year, month):
    prefix = f"{year:04d}-{month:02d}"
    vals = [v for d, v in series.items() if d.startswith(prefix)]
    return (round(sum(vals) / len(vals), 3), len(vals)) if vals else (None, 0)


def pct_change(new, old):
    return round((new / old - 1) * 100, 2) if old else None


def quantile(vals, q):
    vals = sorted(vals)
    n = len(vals)
    if n == 1:
        return vals[0]
    pos = (n - 1) * q
    lo = int(math.floor(pos))
    hi = min(lo + 1, n - 1)
    return vals[lo] + (vals[hi] - vals[lo]) * (pos - lo)


def check_item(label, expected, actual, tol=0.0):
    if isinstance(expected, float) or isinstance(actual, float):
        try:
            ok = abs(float(expected) - float(actual)) <= max(tol, 1e-9)
        except Exception:
            ok = expected == actual
    else:
        ok = expected == actual
    return {"label": label, "expected_independent": expected, "actual_tool": actual, "passed": bool(ok)}


def run() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    daily = build_independent_daily()
    data0 = {}
    results = []
    all_checks = []

    for qid, question in QUESTIONS:
        t0 = time.time()
        out = agent.answer(question, mode="offline")
        out["question"] = question
        out["run_at"] = datetime.now().isoformat(timespec="seconds")
        checks = []

        if qid == "Q1":
            s = daily["大白菜"]
            avg, nd = month_avg(s, 2026, 11)
            pavg, pnd = month_avg(s, 2026, 10)
            lavg, lnd = month_avg(s, 2025, 11)
            mom, yoy = pct_change(avg, pavg), pct_change(avg, lavg)
            tr = out["tool_calls"][0]["result"]
            checks = [
                check_item("2026-11 大白菜月均价(元/斤)", avg, tr["avg_price_yuan_per_jin"]),
                check_item("2026-11 大白菜月均价(元/公斤)", round(avg * 2, 3), tr["avg_price_yuan_per_kg"]),
                check_item("有效报价天数", nd, tr["n_days"]),
                check_item("环比%", mom, tr["mom_pct"]),
                check_item("同比%", yoy, tr["yoy_pct"]),
            ]
            checks.append({"label": "回答包含关键数值", "expected_independent": f"{avg:.3f} / {mom:+.2f}% / {yoy:+.2f}%", "actual_tool": "文本包含" if all(x in out["answer"] for x in [f"{avg:.3f} 元/斤", f"{mom:+.2f}%", f"{yoy:+.2f}%"]) else "缺失", "passed": all(x in out["answer"] for x in [f"{avg:.3f} 元/斤", f"{mom:+.2f}%", f"{yoy:+.2f}%"])})

        elif qid == "Q2":
            full = "2025-01-01", "2026-12-21"
            def cv_table(min_days):
                rows = []
                for p, series in daily.items():
                    vals = [v for d, v in series.items() if full[0] <= d <= full[1]]
                    if len(vals) >= min_days:
                        m = sum(vals) / len(vals)
                        rows.append((p, round(statistics.stdev(vals) / m * 100, 2), len(vals)))
                rows.sort(key=lambda x: (-x[1], x[0]))
                return rows
            c365 = cv_table(365)
            c30 = cv_table(30)
            r365 = out["tool_calls"][0]["result"]
            r30 = out["tool_calls"][2]["result"]
            checks = [
                check_item("≥365天达标品种数", len(c365), r365["n_qualified"]),
                check_item("Top1 品种（≥365天）", c365[0][0], r365["rows"][0]["product"]),
                check_item("Top1 CV%（≥365天）", c365[0][1], r365["rows"][0]["cv_pct"]),
                check_item("Top10 品种序列（≥365天）", [x[0] for x in c365[:10]], [x["product"] for x in r365["rows"]]),
                check_item("≥30天达标品种数", len(c30), r30["n_qualified"]),
                check_item("放宽30天后 Top1 品种", c30[0][0], r30["rows"][0]["product"]),
                check_item("放宽30天后 Top1 CV%", c30[0][1], r30["rows"][0]["cv_pct"]),
            ]
            chart = out["charts"][0]["path"] if out["charts"] else None
            checks.append({"label": "波动率图已生成", "expected_independent": "文件存在且 >10KB", "actual_tool": chart, "passed": bool(chart and (ROOT / chart).exists() and (ROOT / chart).stat().st_size > 10000)})

        elif qid == "Q3":
            s = daily["菠菜"]
            by_m = {m: [v for d, v in s.items() if int(d[5:7]) == m] for m in range(1, 13)}
            m_avg = {m: sum(v) / len(v) for m, v in by_m.items()}
            base = sum(m_avg.values()) / 12
            idx = {m: round(m_avg[m] / base * 100, 1) for m in range(1, 13)}
            peak_m = max(idx, key=lambda m: idx[m])
            trough_m = min(idx, key=lambda m: idx[m])
            tr = out["tool_calls"][0]["result"]
            tr_idx = {m["month"]: m["seasonal_index"] for m in tr["monthly"]}
            checks = [
                check_item("峰值月份", peak_m, tr["peak_month"]["month"]),
                check_item("谷值月份", trough_m, tr["trough_month"]["month"]),
                check_item("峰值季节指数", idx[peak_m], tr["peak_month"]["seasonal_index"]),
                check_item("谷值季节指数", idx[trough_m], tr["trough_month"]["seasonal_index"]),
                check_item("12个月季节指数逐项一致", [idx[m] for m in range(1, 13)], [tr_idx[m] for m in range(1, 13)]),
            ]

        elif qid == "Q4":
            s = daily["番茄"]
            a26, n26 = month_avg(s, 2026, 8)
            a25, n25 = month_avg(s, 2025, 8)
            chg = pct_change(a26, a25)
            t1 = out["tool_calls"][0]["result"]
            t2 = out["tool_calls"][1]["result"]
            has_pct = f"{chg:+.2f}%" in out["answer"]
            checks = [
                check_item("2026-08 番茄月均价", a26, t1["avg_price_yuan_per_jin"]),
                check_item("2026-08 有效天数", n26, t1["n_days"]),
                check_item("2025-08 番茄月均价", a25, t2["avg_price_yuan_per_jin"]),
                check_item("同比%", chg, t1["yoy_pct"]),
                {"label": "回答包含涨跌幅", "expected_independent": f"{chg:+.2f}%", "actual_tool": "包含" if has_pct else "缺失", "passed": has_pct},
                {"label": "两月天数一致", "expected_independent": [n26, n25], "actual_tool": [t1["n_days"], t2["n_days"]], "passed": [n26, n25] == [t1["n_days"], t2["n_days"]]},
            ]

        elif qid == "Q5":
            s = daily["土豆"]
            latest = max(s)
            cur = s[latest]
            target = datetime.strptime(latest, "%Y-%m-%d").date()
            start = (target - timedelta(days=364)).isoformat()
            vals = sorted(v for d, v in s.items() if start <= d <= latest)
            n = len(vals)
            perc = round(sum(1 for v in vals if v <= cur) / n * 100, 2)
            med = round(quantile(vals, 0.5), 3)
            p25 = round(quantile(vals, 0.25), 3)
            p75 = round(quantile(vals, 0.75), 3)
            tr = out["tool_calls"][0]["result"]
            checks = [
                check_item("最新报价日", latest, tr["target_date"]),
                check_item("当前价(元/斤)", cur, tr["current_price_yuan_per_jin"]),
                check_item("历史分位%", perc, tr["percentile"]),
                check_item("中位数(元/斤)", med, tr["median_yuan_per_jin"]),
                check_item("P25(元/斤)", p25, tr["p25_yuan_per_jin"]),
                check_item("P75(元/斤)", p75, tr["p75_yuan_per_jin"]),
                check_item("窗口有效天数", n, tr["n_days"]),
            ]

        elif qid == "Q6":
            s = daily["黄瓜"]
            rows = [(d, v * 2) for d, v in sorted(s.items()) if "2026-01-01" <= d <= "2026-12-21"]
            exp_n = len(rows)
            exp_first, exp_last = rows[0][1], rows[-1][1]
            exp_min = min(v for _, v in rows)
            exp_max = max(v for _, v in rows)
            tr = out["tool_calls"][0]["result"]
            table_path = ROOT / tr["table_path"]
            csv_rows = list(csv.DictReader(table_path.open("r", encoding="utf-8-sig", newline="")))
            first_csv = float(csv_rows[0]["avg_price_yuan_per_kg"])
            last_csv = float(csv_rows[-1]["avg_price_yuan_per_kg"])
            checks = [
                check_item("2026年黄瓜有报价日数", exp_n, len(csv_rows)),
                check_item("首日 2026-01-01 价格(元/公斤)", round(exp_first, 3), first_csv),
                check_item("末日 2026-12-21 价格(元/公斤)", round(exp_last, 3), last_csv),
                check_item("区间最低(元/公斤)", round(exp_min, 3), round(min(float(r["avg_price_yuan_per_kg"]) for r in csv_rows), 3)),
                check_item("区间最高(元/公斤)", round(exp_max, 3), round(max(float(r["avg_price_yuan_per_kg"]) for r in csv_rows), 3)),
            ]
            chart = out["charts"][0]["path"] if out["charts"] else None
            checks.append({"label": "走势图已生成", "expected_independent": "文件存在且 >10KB", "actual_tool": chart, "passed": bool(chart and (ROOT / chart).exists() and (ROOT / chart).stat().st_size > 10000)})
            checks.append({"label": "回答包含有报价日数与首末价", "expected_independent": f"{exp_n}天 / {exp_first:.3f} / {exp_last:.3f}", "actual_tool": "包含" if all(x in out["answer"] for x in [f"共 {exp_n} 个有报价日", f"{exp_first:.3f} 元/公斤", f"{exp_last:.3f} 元/公斤"]) else "缺失", "passed": all(x in out["answer"] for x in [f"共 {exp_n} 个有报价日", f"{exp_first:.3f} 元/公斤", f"{exp_last:.3f} 元/公斤"])})

        elif qid == "Q7":
            # 独立复算两个月的全品种等权日均价（日市场均价 -> 月平均）
            def market_month(ym):
                days = defaultdict(list)
                for p, series in daily.items():
                    for d, v in series.items():
                        if d.startswith(ym):
                            days[d].append(v)
                day_means = [sum(v) / len(v) for d, v in sorted(days.items())]
                avg = round(sum(day_means) / len(day_means), 3)
                return avg, len(days)
            a1, n1 = market_month("2025-01")
            a2, n2 = market_month("2026-02")
            chg = pct_change(a2, a1)
            tr = out["tool_calls"][0]["result"]
            checks = [
                check_item("2025-01 全品种等权均价(元/斤)", a1, tr["rows"][0]["avg_price_yuan_per_jin"]),
                check_item("2025-01 有报价天数", n1, tr["rows"][0]["n_days"]),
                check_item("2025-01 缺失天数", 31 - n1, tr["rows"][0]["missing_days_count"]),
                check_item("2026-02 全品种等权均价(元/斤)", a2, tr["rows"][1]["avg_price_yuan_per_jin"]),
                check_item("2026-02 有报价天数", n2, tr["rows"][1]["n_days"]),
                check_item("2026-02 缺失天数", 28 - n2, tr["rows"][1]["missing_days_count"]),
                check_item("两月变化%", chg, tr["comparison"]["change_pct"]),
            ]

        elif qid == "Q8":
            s = daily["大白菜"]
            a, nd = month_avg(s, 2026, 7)
            p, pnd = month_avg(s, 2026, 6)
            m = pct_change(a, p)
            tr = out["tool_calls"][0]["result"]
            explains = ("不能确定原因" in out["answer"] and "因果" in out["answer"])
            checks = [
                check_item("2026-07 大白菜月均价", a, tr["avg_price_yuan_per_jin"]),
                check_item("2026-07 有效天数", nd, tr["n_days"]),
                check_item("环比%", m, tr["mom_pct"]),
                {"label": "明确说明不能确定原因（无因果断言）", "expected_independent": "包含“不能确定原因”与“因果”", "actual_tool": "包含" if explains else "缺失", "passed": explains},
            ]

        # 统一补充检查项：工具调用全部成功
        checks.append({"label": "全部工具调用成功", "expected_independent": True, "actual_tool": all(t["ok"] for t in out["tool_calls"]), "passed": all(t["ok"] for t in out["tool_calls"])})
        passed = all(c["passed"] for c in checks)
        out["independent_check"] = {"passed": passed, "n_checks": len(checks), "checks": checks}
        out["ui_demo_url"] = "http://127.0.0.1:8765/?q=" + urllib.parse.quote(question)
        results.append({"id": qid, "question": question, **out})
        all_checks.append((qid, passed, len(checks), sum(1 for c in checks if c["passed"])))

        slug = {"Q1": "q01_monthly_dabaicai", "Q2": "q02_volatility_rank", "Q3": "q03_seasonal_spinach",
                "Q4": "q04_tomato_yoy", "Q5": "q05_potato_position", "Q6": "q06_cucumber_trend",
                "Q7": "q07_spring_festival_months", "Q8": "q08_why_cabbage_july"}[qid]
        (OUT_DIR / f"{slug}.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"{qid}: tools={[t['tool'] for t in out['tool_calls']]} checks={sum(1 for c in checks if c['passed'])}/{len(checks)} passed={passed} [{time.time()-t0:.2f}s]")
        if not passed:
            for c in checks:
                if not c["passed"]:
                    print("   FAIL:", c)

    (OUT_DIR / "all_results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    # 汇总 Markdown
    lines = [
        "# 必测问题运行记录（8 / 8）",
        "",
        f"- 运行时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "- 运行模式：**离线演示模式（offline_demo）** —— 当前环境未配置大模型密钥；由本地规则解析问题并调用真实工具计算，回答开头已明确标注未调用大模型。在线模式（OpenAI 兼容 function calling）代码已实现，配置 `DASHSCOPE_API_KEY` / `OPENAI_API_KEY` 后自动生效。",
        "- 独立复算：每题的关键数字均由 `scripts/run_required_questions.py` 从原始 JSONL 独立重算（不调用 tools.py），与工具返回值/图表数据/回答文本逐项比对。",
        "",
        "| 编号 | 问题 | 调用工具（参数） | 图表 / 表格 | 独立复算 | 记录文件 |",
        "|---|---|---|---|---|---|",
    ]
    for r in results:
        qid = r["id"]
        tools_str = "<br/>".join(f"`{t['tool']}`({json.dumps(t['arguments'], ensure_ascii=False)})" for t in r["tool_calls"])
        charts_str = "<br/>".join(c["path"] for c in r["charts"]) if r["charts"] else "—"
        tables_n = len(r["tables"])
        chk = r["independent_check"]
        chk_str = f"✅ {sum(1 for c in chk['checks'] if c['passed'])}/{chk['n_checks']} 项通过" if chk["passed"] else "❌ 存在不一致"
        slug = {"Q1": "q01_monthly_dabaicai", "Q2": "q02_volatility_rank", "Q3": "q03_seasonal_spinach",
                "Q4": "q04_tomato_yoy", "Q5": "q05_potato_position", "Q6": "q06_cucumber_trend",
                "Q7": "q07_spring_festival_months", "Q8": "q08_why_cabbage_july"}[qid]
        q_short = r["question"] if len(r["question"]) <= 44 else r["question"][:42] + "…"
        lines.append(f"| {qid} | {q_short} | {tools_str} | 图表 {len(r['charts'])} 张；表格 {tables_n} 个<br/>{charts_str} | {chk_str} | `{slug}.json` |")
    lines += [
        "",
        "## 复算核对明细",
        "",
    ]
    for r in results:
        lines.append(f"### {r['id']} · {r['question']}")
        lines.append("")
        lines.append("| 核对项 | 独立复算值 | 工具/回答实际值 | 结果 |")
        lines.append("|---|---|---|---|")
        for c in r["independent_check"]["checks"]:
            lines.append(f"| {c['label']} | {c['expected_independent']} | {c['actual_tool']} | {'通过' if c['passed'] else '未通过'} |")
        lines.append("")
        lines.append(f"界面复现链接：{r['ui_demo_url']}")
        lines.append("")

    (OUT_DIR / "summary.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"\nSaved: {OUT_DIR / 'summary.md'}")
    print("ALL PASSED:", all(p for _, p, _, _ in all_checks))
    return 0 if all(p for _, p, _, _ in all_checks) else 1


if __name__ == "__main__":
    sys.exit(run())
