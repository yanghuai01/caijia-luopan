#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""agent.py 离线演示模式测试（不依赖网络与模型密钥）。"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import agent  # noqa: E402


def test_intent_helpers():
    assert "番茄" in agent._extract_products("西红柿多少钱")
    assert "大白菜" in agent._extract_products("2026年11月大白菜月均价")
    # 短名被长名包含时只保留长名；但同句后文独立出现的短名仍应识别
    assert agent._extract_products("2026年11月小黄瓜价格") == ["小黄瓜"]
    assert agent._extract_products("2026年11月大白菜价格") == ["大白菜"]
    assert agent._extract_products("小黄瓜和黄瓜价格对比") == ["小黄瓜", "黄瓜"]
    assert agent._extract_products("大白菜和圆白菜价格对比") == ["大白菜", "圆白菜"]
    assert agent._extract_months("2026 年 11 月大白菜") == ["2026-11"]
    assert agent._extract_months("2026-08 与 2025-08 对比") == ["2026-08", "2025-08"]
    assert agent._extract_months("2026-01-01 到 2026-12-21") == []
    assert agent._extract_range("2025-01-01 到 2026-12-21 哪些") == ("2025-01-01", "2026-12-21")
    rs, re_ = agent._extract_range("画出 2026 年黄瓜的日价格走势图")
    assert rs == "2026-01-01" and re_ == "2026-12-21"


def test_offline_q1_monthly():
    out = agent.answer("2026 年 11 月大白菜的月均价是多少？环比、同比各是多少？有多少天有报价？", mode="offline")
    assert out["mode"] == "offline_demo"
    assert [t["tool"] for t in out["tool_calls"]] == ["monthly_stats"]
    assert out["tool_calls"][0]["ok"] is True
    text = out["answer"]
    for s in ["0.316 元/斤", "0.632 元/公斤", "30 天", "-18.77%", "-54.00%"]:
        assert s in text, s
    assert "离线演示模式" in text
    assert out["tables"] and out["tables"][0]["rows"]


def test_offline_q2_volatility_and_chart():
    q = "2025-01-01 到 2026-12-21 哪些蔬菜价格波动最大？给出前 10 名（至少 365 天数据）并画图；再说明把门槛放宽到 30 天会有什么变化。"
    out = agent.answer(q, mode="offline")
    names = [t["tool"] for t in out["tool_calls"]]
    assert names == ["rank_volatility", "plot_price_chart", "rank_volatility"]
    assert out["tool_calls"][0]["arguments"]["min_days"] == 365
    assert out["tool_calls"][2]["arguments"]["min_days"] == 30
    assert out["charts"] and (ROOT / out["charts"][0]["path"]).exists()
    assert "广茄" in out["answer"] and "香椿" in out["answer"] and "58.60%" in out["answer"]


def test_offline_q3_seasonal():
    out = agent.answer("菠菜哪几个月通常最贵？用季节指数说明。", mode="offline")
    assert out["tool_calls"][0]["tool"] == "seasonal_profile"
    assert out["charts"]
    assert "8月" in out["answer"] and "174.9" in out["answer"] and "3月" in out["answer"]


def test_offline_q5_position():
    out = agent.answer("最新一天土豆的价格处于过去一年的什么分位？中位数是多少？", mode="offline")
    assert out["tool_calls"][0]["tool"] == "get_price_position"
    assert "20.67%" in out["answer"] and "0.980 元/斤" in out["answer"]


def test_offline_q6_trend_chart():
    out = agent.answer("画出 2026 年黄瓜的日价格走势图（元/公斤）。", mode="offline")
    assert out["tool_calls"][0]["tool"] == "plot_price_chart"
    assert out["tool_calls"][0]["arguments"]["unit"] == "元/公斤"
    assert out["charts"] and (ROOT / out["charts"][0]["path"]).exists()
    assert "348" in out["answer"] and "元/公斤" in out["answer"]


def test_offline_q7_spring_festival():
    out = agent.answer("2025 年和 2026 年春节所在月份（2025-01、2026-02）的蔬菜均价对比，并说明缺失日期的影响。", mode="offline")
    assert out["tool_calls"][0]["tool"] == "market_monthly_summary"
    assert out["tables"] and len(out["tables"][0]["rows"]) == 2
    text = out["answer"]
    for s in ["2025-01", "2026-02", "27 天", "21 天", "+5.64%", "春节"]:
        assert s in text, s


def test_offline_q8_no_causal_claim():
    out = agent.answer("2026 年 7 月大白菜为什么涨价？", mode="offline")
    assert out["tool_calls"][0]["tool"] == "monthly_stats"
    assert "不能确定原因" in out["answer"] and "因果" in out["answer"]
    assert "0.579 元/斤" in out["answer"]


def test_offline_fallback():
    out = agent.answer("你好", mode="offline")
    assert out["mode"] == "offline_demo"
    assert out["tool_calls"][0]["tool"] == "get_data_overview"
    assert "当前支持的问题示例" in out["answer"]


def test_offline_reason_title_follows_direction():
    """原因类问题标题应随涨跌方向变化，不能对跌价问题输出“为什么涨价”。"""
    down = agent.answer("2026 年 11 月大白菜为什么跌价？", mode="offline")
    assert "为什么跌价" in down["answer"]
    assert "为什么涨价" not in down["answer"]
    up = agent.answer("2026 年 7 月大白菜为什么涨价？", mode="offline")
    assert "为什么涨价" in up["answer"]


def test_offline_market_comparison_uses_actual_months():
    """全市场月度对比应披露实际查询月份的天数，不能硬编码 2025-01 / 2026-02。"""
    out = agent.answer("2025-03 和 2026-03 的蔬菜整体均价对比", mode="offline")
    text = out["answer"]
    assert "2025-03" in text and "2026-03" in text
    assert "2025-01 有 27 天" not in text and "2026-02 有 21 天" not in text


def test_offline_position_window_is_dynamic():
    """历史分位解读应使用实际回看窗口，而不是固定写“近一年”。"""
    out = agent.answer("最新一天土豆的价格处于过去两年的什么分位？", mode="offline")
    text = out["answer"]
    assert "730 天窗口" in text
    assert "近一年里" not in text


def test_live_without_key_is_reported_not_faked(monkeypatch):
    for k in ["SILICONFLOW_API_KEY", "DASHSCOPE_API_KEY", "OPENAI_API_KEY", "LLM_API_KEY", "OPENAI_BASE_URL", "LLM_MODEL"]:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(agent, "_DOTENV_LOADED", True)  # 避免本机 .env 干扰离线断言
    out = agent.answer("2026 年 11 月大白菜月均价？", mode="live")
    assert out["mode"] == "live_error"
    assert "未配置模型密钥" in out["answer"]
    assert out["tool_calls"] == []
