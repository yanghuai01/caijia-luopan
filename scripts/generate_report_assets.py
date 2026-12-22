#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成报告用的图表、表格与数据摘要（data/output/report_data.json）。

所有图表均由 tools.py 的真实工具生成，仅做文件重命名复制到 data/output/figures/ 便于报告引用。
"""

from __future__ import annotations

import csv
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tools  # noqa: E402

FIG_DIR = ROOT / "data" / "output" / "figures"
TBL_DIR = ROOT / "data" / "output" / "tables"
FIG_DIR.mkdir(parents=True, exist_ok=True)
TBL_DIR.mkdir(parents=True, exist_ok=True)


def copy_fig(res, name: str):
    src = ROOT / res["chart_path"]
    dst = FIG_DIR / name
    shutil.copyfile(src, dst)
    # 同步复制绘图数据表
    if res.get("table_path"):
        tsrc = ROOT / res["table_path"]
        if tsrc.exists():
            shutil.copyfile(tsrc, TBL_DIR / (Path(name).stem + ".csv"))
    return {"figure": dst.relative_to(ROOT).as_posix(), "chart_path": res["chart_path"], "table_path": res.get("table_path")}


def write_csv(path: Path, rows, header=None):
    if not rows:
        return
    if header is None:
        header = list(rows[0].keys())
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        for r in rows:
            if isinstance(r, dict):
                w.writerow([r.get(k, "") for k in header])
            else:
                w.writerow(r)


def main() -> int:
    overview = tools.get_data_overview(10)
    key = tools.monthly_stats("大白菜", 2026, 11)
    tomato26 = tools.monthly_stats("番茄", 2026, 8)
    tomato25 = tools.monthly_stats("番茄", 2025, 8)
    vol365 = tools.rank_volatility("2025-01-01", "2026-12-21", top_n=10, min_days=365)
    vol30 = tools.rank_volatility("2025-01-01", "2026-12-21", top_n=10, min_days=30)
    spinach = tools.seasonal_profile("菠菜")
    potato = tools.get_price_position("土豆")
    market = tools.market_monthly_summary(["2025-01", "2026-02"])
    cabbage_monthly = tools.query_price_series("大白菜", "2025-01-01", "2026-12-21", freq="monthly")
    cabbage_year = tools.monthly_stats("大白菜", 2026, 7)
    cucumber = tools.plot_price_chart("trend", product="黄瓜", start_date="2026-01-01", end_date="2026-12-21", unit="元/公斤")

    figs = {}
    figs["volatility_top10"] = copy_fig(tools.plot_price_chart("volatility_bar", top_n=10, min_days=365), "fig_volatility_top10.png")
    figs["spinach_monthly"] = copy_fig(tools.plot_price_chart("monthly_bar", product="菠菜"), "fig_spinach_monthly.png")
    figs["dabaicai_monthly"] = copy_fig(tools.plot_price_chart("monthly_bar", product="大白菜"), "fig_dabaicai_monthly.png")
    figs["seasonal_heatmap"] = copy_fig(tools.plot_price_chart("heatmap", top_n=12, unit="元/斤"), "fig_seasonal_heatmap.png")
    figs["cucumber_trend"] = copy_fig(cucumber, "fig_cucumber_trend.png")
    figs["spinach_box"] = copy_fig(tools.plot_price_chart("seasonal_box", product="菠菜"), "fig_spinach_box.png")

    # 关键数字与核对表
    write_csv(TBL_DIR / "report_key_number_2026-11.csv", [
        {"指标": "2026-11 月均价（元/斤）", "数值": key["avg_price_yuan_per_jin"]},
        {"指标": "2026-11 月均价（元/公斤）", "数值": key["avg_price_yuan_per_kg"]},
        {"指标": "2026-11 有效报价天数", "数值": key["n_days"]},
        {"指标": "2026-10 月均价（元/斤）", "数值": key["prev_month"]["avg_price_yuan_per_jin"]},
        {"指标": "环比（%）", "数值": key["mom_pct"]},
        {"指标": "2025-11 月均价（元/斤）", "数值": key["same_month_last_year"]["avg_price_yuan_per_jin"]},
        {"指标": "同比（%）", "数值": key["yoy_pct"]},
    ])
    write_csv(TBL_DIR / "report_volatility_top10.csv", vol365["rows"])
    write_csv(TBL_DIR / "report_spinach_seasonal.csv", spinach["monthly"])
    write_csv(TBL_DIR / "report_market_months.csv", market["rows"])
    write_csv(TBL_DIR / "report_cabbage_monthly.csv", cabbage_monthly["rows"])

    payload = {
        "generated_at": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
        "overview": overview,
        "key_number": key,
        "tomato_2026_08": tomato26,
        "tomato_2025_08": tomato25,
        "volatility_365": vol365,
        "volatility_30": vol30,
        "spinach_seasonal": spinach,
        "potato_position": potato,
        "market_spring_festival": market,
        "cabbage_monthly": cabbage_monthly,
        "cabbage_2026_07": cabbage_year,
        "figures": figs,
    }
    out = ROOT / "data" / "output" / "report_data.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print("report_data:", out.relative_to(ROOT).as_posix())
    for k, v in figs.items():
        print(" ", k, "->", v["figure"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
