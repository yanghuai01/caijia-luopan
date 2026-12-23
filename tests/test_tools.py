#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools.py 单元测试（不依赖网络与大模型）。"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tools  # noqa: E402


def test_overview_basic():
    r = tools.get_data_overview(top_n=5)
    assert r["ok"] is True
    assert r["date_range"] == ["2025-01-01", "2026-12-21"]
    assert r["n_rows"] == 72663
    assert r["n_products"] == 152
    assert r["n_dates_with_data"] == 705
    assert r["missing_dates_count"] == 15
    assert r["missing_date_ranges"] == ["2025-01-28~2025-02-04", "2026-02-17~2026-02-23"]
    assert r["daily_rows_min_median_max"] == [82, 106, 148]
    assert r["coverage_thresholds"]["ge_365_days"] == 106
    assert r["coverage_thresholds"]["under_30_days"] == 9
    assert len(r["top_products_by_days"]) == 5


def test_monthly_stats_key_number():
    r = tools.monthly_stats("大白菜", 2026, 11)
    assert r["ok"] is True
    assert r["avg_price_yuan_per_jin"] == 0.316
    assert r["avg_price_yuan_per_kg"] == 0.632
    assert r["n_days"] == 30
    assert r["prev_month"]["month"] == "2026-10"
    assert r["prev_month"]["avg_price_yuan_per_jin"] == 0.389
    assert r["mom_pct"] == -18.77
    assert r["same_month_last_year"]["avg_price_yuan_per_jin"] == 0.687
    assert r["yoy_pct"] == -54.0


def test_monthly_stats_2025_yoy_is_none():
    r = tools.monthly_stats("大白菜", 2025, 1)
    assert r["ok"] is True
    assert r["yoy_pct"] is None
    assert any("2024" in n or "2024 年" in n for n in r["notes"])


def test_monthly_stats_missing_month():
    r = tools.monthly_stats("大白菜", 2024, 1)
    assert r["ok"] is False
    assert "没有报价数据" in r["error"]


def test_query_price_series_daily_monthly_weekly():
    daily = tools.query_price_series("黄瓜", "2026-01-01", "2026-12-31", "daily", max_rows=500)
    assert daily["ok"] is True
    assert daily["n_rows"] == daily["total_daily_points"]
    assert daily["rows"][0]["date"] >= "2026-01-01"
    assert daily["rows"][0]["avg_price_yuan_per_kg"] == round(daily["rows"][0]["avg_price_yuan_per_jin"] * 2, 3)

    trunc = tools.query_price_series("黄瓜", "2026-01-01", "2026-12-31", "daily", max_rows=50)
    assert trunc["ok"] is True
    assert trunc["truncated"] is True
    assert len(trunc["rows"]) <= 50

    monthly = tools.query_price_series("黄瓜", "2026-01-01", "2026-12-31", "monthly")
    assert monthly["ok"] is True
    assert len(monthly["rows"]) == 12
    assert sum(x["n_days"] for x in monthly["rows"]) == daily["total_daily_points"]

    weekly = tools.query_price_series("黄瓜", "2026-01-01", "2026-02-28", "weekly")
    assert weekly["ok"] is True
    assert len(weekly["rows"]) >= 4
    assert weekly["rows"][0]["week"].startswith("2026-W")


def test_rank_volatility_thresholds():
    r = tools.rank_volatility("2025-01-01", "2026-12-21", top_n=10, min_days=365)
    assert r["ok"] is True
    assert r["n_qualified"] == 106
    assert len(r["rows"]) == 10
    assert r["rows"][0]["product"] == "广茄"
    assert r["rows"][0]["cv_pct"] == 58.6
    cvs = [x["cv_pct"] for x in r["rows"]]
    assert cvs == sorted(cvs, reverse=True)
    assert all(x["n_days"] >= 365 for x in r["rows"])

    r30 = tools.rank_volatility("2025-01-01", "2026-12-21", top_n=10, min_days=30)
    assert r30["rows"][0]["product"] == "香椿"
    assert r30["rows"][0]["n_days"] == 69


def test_seasonal_profile():
    r = tools.seasonal_profile("菠菜")
    assert r["ok"] is True
    assert len(r["monthly"]) == 12
    assert r["peak_month"]["month"] == 8
    assert r["peak_month"]["seasonal_index"] == 174.9
    assert r["trough_month"]["month"] == 3
    assert r["trough_month"]["seasonal_index"] == 56.1
    assert r["years_used"] == [2025, 2026]


def test_seasonal_profile_missing_months():
    r = tools.seasonal_profile("冬春笋", years=None)
    # 冬春笋只覆盖 1~6 月，不具备完整 12 个月，应明确返回不可用
    assert r["ok"] is False
    assert "缺少" in r["error"]
    # 香椿报价天数少但 12 个月均有报价，应返回逐月 n_days 供判断
    r2 = tools.seasonal_profile("香椿")
    assert r2["ok"] is True
    assert sum(x["n_days"] for x in r2["monthly"]) == 69


def test_price_position():
    r = tools.get_price_position("土豆")
    assert r["ok"] is True
    assert r["target_date"] == "2026-12-21"
    assert r["current_price_yuan_per_jin"] == 0.9
    assert r["percentile"] == 20.67
    assert r["median_yuan_per_jin"] == 0.98
    assert r["n_days"] == 358
    assert r["window_start"] == "2025-12-22"


def test_market_monthly_summary():
    r = tools.market_monthly_summary(["2025-01", "2026-02"])
    assert r["ok"] is True
    a, b = r["rows"]
    assert a["month"] == "2025-01" and a["n_days"] == 27 and a["missing_days_count"] == 4
    assert b["month"] == "2026-02" and b["n_days"] == 21 and b["missing_days_count"] == 7
    assert a["avg_price_yuan_per_jin"] == 3.67
    assert b["avg_price_yuan_per_jin"] == 3.877
    assert r["comparison"]["change_pct"] == 5.64


def test_plot_charts_created():
    out = tools.plot_price_chart("trend", product="黄瓜", start_date="2026-01-01", end_date="2026-12-21", unit="元/公斤")
    assert out["ok"] is True
    png = ROOT / out["chart_path"]
    tbl = ROOT / out["table_path"]
    assert png.exists() and png.stat().st_size > 10_000
    assert tbl.exists() and tbl.stat().st_size > 100
    assert out["unit"] == "元/公斤"

    bar = tools.plot_price_chart("volatility_bar", top_n=10, min_days=365)
    assert bar["ok"] is True
    assert (ROOT / bar["chart_path"]).exists()
    assert bar["data"]["rows"][0]["product"] == "广茄"
    assert bar["unit"] == "变异系数 CV（%）"
    assert "元/斤" not in bar["notes"][1]


def test_plot_heatmap_and_box():
    box = tools.plot_price_chart("seasonal_box", product="菠菜", unit="元/斤")
    assert box["ok"] is True
    assert box["n_points"] == 12
    hm = tools.plot_price_chart("heatmap", top_n=8, unit="元/斤")
    assert hm["ok"] is True
    assert hm["n_points"] == 8
    assert "季节指数" in hm["unit"] and "元/斤" not in hm["unit"]


def test_unpadded_dates_are_normalized():
    """接受 YYYY-M-D 输入并按补零后的 ISO 日期过滤，避免误报没有报价记录。"""
    r = tools.query_price_series("大白菜", "2026-1-1", "2026-1-31")
    assert r["ok"] is True
    assert r["start_date"] == "2026-01-01" and r["end_date"] == "2026-01-31"
    assert r["n_rows"] == 31
    p = tools.get_price_position("土豆", "2026-12-21", 365)
    assert p["ok"] is True and p["percentile"] == 20.67
    chart = tools.plot_price_chart("trend", product="大白菜", start_date="2026-1-1", end_date="2026-1-31")
    assert chart["ok"] is True and chart["n_points"] == 31


def test_error_handling():
    assert tools.monthly_stats("不存在的菜", 2026, 1)["ok"] is False
    assert "品种" in tools.monthly_stats("不存在", 2026, 1)["error"]
    assert tools.query_price_series("大白菜", "2026-12-31", "2026-01-01")["ok"] is False
    assert tools.query_price_series("大白菜", "2024-01-01", "2024-02-01")["ok"] is False
    assert tools.query_price_series("大白菜", "2026-01-01", "2026-01-31", freq="hourly")["ok"] is False
    assert tools.monthly_stats("大白菜", 2026, 13)["ok"] is False
    assert tools.rank_volatility("2026-01-01", "2026-01-31", min_days=10)["ok"] in (True, False)
    assert tools.plot_price_chart("unknown_type")["ok"] is False
    assert tools.plot_price_chart("trend", product="不存在")["ok"] is False
    assert tools.execute_tool("no_such_tool")["ok"] is False
    assert tools.execute_tool("monthly_stats", {"product": "大白菜"})["ok"] is False


def test_tool_schemas_match_registry():
    schema_names = {s["function"]["name"] for s in tools.TOOL_SCHEMAS}
    assert schema_names == set(tools.TOOLS.keys())
    assert len(tools.TOOLS) >= 6
