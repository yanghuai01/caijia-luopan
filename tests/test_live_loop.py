#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用本地模拟的 OpenAI 兼容接口验证在线 function calling 回路（不访问外网、不调用真实模型）。"""

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import agent  # noqa: E402


class MockLLMHandler(BaseHTTPRequestHandler):
    calls = []

    def do_POST(self):  # noqa: N802
        n = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(n).decode("utf-8"))
        type(self).calls.append(payload)
        if len(type(self).calls) == 1:
            msg = {
                "role": "assistant",
                "content": "",
                "tool_calls": [{
                    "id": "call_mock_1",
                    "type": "function",
                    "function": {
                        "name": "monthly_stats",
                        "arguments": json.dumps({"product": "大白菜", "year": 2026, "month": 11}, ensure_ascii=False),
                    },
                }],
            }
        else:
            tools_msgs = [m for m in payload.get("messages", []) if m.get("role") == "tool"]
            if tools_msgs and "0.316" in tools_msgs[-1].get("content", ""):
                msg = {"role": "assistant", "content": "模拟模型已收到工具结果：2026 年 11 月大白菜月均价 0.316 元/斤。"}
            else:
                msg = {"role": "assistant", "content": "未收到预期的工具结果。"}
        body = json.dumps({"choices": [{"message": msg}]}, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):  # noqa: A003
        return


def test_live_function_calling_loop_with_mock(monkeypatch):
    MockLLMHandler.calls = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), MockLLMHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
        monkeypatch.delenv("LLM_API_KEY", raising=False)
        monkeypatch.setenv("OPENAI_API_KEY", "test-key-not-real")
        monkeypatch.setenv("OPENAI_BASE_URL", f"http://127.0.0.1:{port}/v1")
        monkeypatch.setenv("LLM_MODEL", "mock-model")
        out = agent.answer("2026 年 11 月大白菜月均价是多少？", mode="live")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)

    assert out["mode"] == "live"
    assert out["model"] == "mock-model"
    assert [t["tool"] for t in out["tool_calls"]] == ["monthly_stats"]
    assert out["tool_calls"][0]["ok"] is True
    assert out["tool_calls"][0]["arguments"] == {"product": "大白菜", "year": 2026, "month": 11}
    assert "0.316 元/斤" in out["answer"]
    assert out["tables"] and out["tables"][0]["title"].startswith("大白菜")
    # 两轮请求：第一轮下发 tools，第二轮携带 tool 结果回传
    assert len(MockLLMHandler.calls) == 2
    assert MockLLMHandler.calls[0]["tools"]
    assert any(m.get("role") == "tool" and "0.316" in m.get("content", "") for m in MockLLMHandler.calls[1]["messages"])
    # 密钥不出现在返回结果/工具日志中
    assert "test-key-not-real" not in json.dumps(out, ensure_ascii=False)
