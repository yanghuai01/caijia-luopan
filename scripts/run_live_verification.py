#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""真实在线大模型验证（必须调用在线模型，不允许离线/模拟）。

用法（密钥只从环境变量读取，不写入任何文件）：
    SILICONFLOW_API_KEY=... python scripts/run_live_verification.py
    SILICONFLOW_API_KEY=... python scripts/run_live_verification.py --question "..." --out data/output/live_verification/xxx.json

说明：
    - 以 mode="live" 强制走在线 function calling 循环，若未提供密钥直接失败，不会回退到离线规则；
    - 输出保存为脱敏 JSON（写盘前断言全文不含密钥），用于留存在线调用证据；
    - 控制台只打印模式、模型名、工具调用与回答摘要，不回显密钥。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import agent  # noqa: E402

DEFAULT_QUESTION = "2026 年 11 月大白菜的月均价是多少？环比、同比各是多少？有多少天有报价？"
OUT_DIR = ROOT / "data" / "output" / "live_verification"


def _scrub(obj, secret: str):
    if isinstance(obj, str):
        return obj.replace(secret, "***") if secret else obj
    if isinstance(obj, list):
        return [_scrub(x, secret) for x in obj]
    if isinstance(obj, dict):
        return {k: _scrub(v, secret) for k, v in obj.items()}
    return obj


def main() -> int:
    parser = argparse.ArgumentParser(description="菜价罗盘在线模型真实验证（密钥只读环境变量）")
    parser.add_argument("--question", default=DEFAULT_QUESTION)
    parser.add_argument("--model", default=agent.SILICONFLOW_DEFAULT_MODEL)
    parser.add_argument("--base-url", default=agent.SILICONFLOW_BASE_URL)
    parser.add_argument("--key-env", default="SILICONFLOW_API_KEY")
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    key = os.environ.get(args.key_env, "").strip()
    if not key:
        print(f"未找到环境变量 {args.key_env}，拒绝运行（不会回退离线或模拟模式）。", file=sys.stderr)
        return 2

    llm_cfg = {"api_key": key, "base_url": args.base_url, "model": args.model, "provider": "siliconflow"}
    out = agent.answer(args.question, mode="live", llm_config=llm_cfg)
    out = _scrub(out, key)

    out_dir = OUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.out:
        out_path = Path(args.out)
        if not out_path.is_absolute():
            out_path = ROOT / out_path
    else:
        stamp = datetime.now().strftime("%Y-%m-%d")
        out_path = out_dir / f"online_verification_{stamp}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    record = {
        "verified_at": datetime.now().isoformat(timespec="seconds"),
        "verification_type": "live_online_model",
        "forced_mode": "live",
        "offline_or_mock": False,
        "provider": "siliconflow",
        "base_url": args.base_url,
        "model": args.model,
        "key_source": f"environment variable {args.key_env} (not stored)",
        "key_stored_in_record": False,
        "question": args.question,
        "result": out,
    }
    text = json.dumps(record, ensure_ascii=False, indent=2)
    # 写盘前硬断言：记录中不得出现密钥或密钥片段
    if key and (key in text or key[:12] in text):
        print("检测到输出包含密钥，已中止写盘。", file=sys.stderr)
        return 3
    out_path.write_text(text + "\n", encoding="utf-8")

    tool_names = [t.get("tool") for t in out.get("tool_calls", [])]
    print(f"模式: {out.get('mode')} | 模型: {out.get('model')} | 来源: {out.get('llm_source')} | 耗时: {out.get('elapsed_ms')} ms")
    print(f"工具调用: {tool_names}")
    for t in out.get("tool_calls", []):
        print(f"  [{t.get('step')}] {t.get('tool')} args={json.dumps(t.get('arguments'), ensure_ascii=False)} ok={t.get('ok')}")
    print("回答摘要:")
    print("\n".join(out.get("answer", "").splitlines()[:10]))
    print(f"脱敏记录已保存: {out_path.relative_to(ROOT).as_posix()}")

    if out.get("mode") != "live":
        print(f"验证失败：mode={out.get('mode')}（必须为 live）", file=sys.stderr)
        return 1
    if not out.get("tool_calls"):
        print("验证失败：在线模型没有调用任何工具。", file=sys.stderr)
        return 1
    if not all(t.get("ok") for t in out.get("tool_calls", [])):
        print("验证失败：存在失败的工具调用。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
