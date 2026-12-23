#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""界面端到端测试（可选开发工具）：用 Playwright 驱动真实浏览器走一遍「API 设置 → 在线提问」。

特点：
    - 不访问外网、不使用真实密钥：在本机启动一个模拟 SiliconFlow 风格的 OpenAI 兼容服务（/v1/models、
      /v1/chat/completions），并启动真实的 app.py 服务；
    - 浏览器用本机 Microsoft Edge（channel="msedge"），无需另外下载浏览器；
    - 验证：服务商预设、Base URL 自动填充、模型下拉与实时拉取（过滤非对话模型）、测试连接、
      保存并应用、在线 function calling 回答卡片、工具调用记录、密钥不写入 localStorage/sessionStorage、
      刷新页面后密钥清除（只存页面内存）、错误密钥的友好提示；
    - 产出截图：data/output/screenshots/ui_settings_modal_filled.png、ui_live_answer_simulated.png。

用法（需要 pip install playwright）：
    python scripts/e2e_ui_playwright.py
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

for _k in ["SILICONFLOW_API_KEY", "DASHSCOPE_API_KEY", "OPENAI_API_KEY", "LLM_API_KEY", "OPENAI_BASE_URL", "LLM_MODEL"]:
    os.environ.pop(_k, None)

import app  # noqa: E402

GOOD_KEY = "sk-ui-e2e-key-123456"
BAD_KEY = "sk-ui-e2e-wrong-key"
SHOT_DIR = ROOT / "data" / "output" / "screenshots"

MOCK_MODELS = [
    {"id": "Qwen/Qwen2.5-72B-Instruct"},
    {"id": "Qwen/Qwen2.5-7B-Instruct"},
    {"id": "deepseek-ai/DeepSeek-V3"},
    {"id": "BAAI/bge-m3"},
    {"id": "black-forest-labs/FLUX.1-schnell"},
    {"id": "FunAudioLLM/SenseVoiceSmall"},
]


class MockSiliconFlow(BaseHTTPRequestHandler):
    """模拟 SiliconFlow：Bearer 鉴权、/v1/models、/v1/chat/completions（首轮返回工具调用，次轮返回结论）。"""

    tool_rounds = 0
    requests = []

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _auth_ok(self):
        auth = self.headers.get("Authorization") or ""
        type(self).requests.append((self.command, self.path, auth))
        return auth == f"Bearer {GOOD_KEY}"

    def do_GET(self):  # noqa: N802
        if not self.path.endswith("/models"):
            self._json(404, {"error": {"message": "not found"}})
            return
        if not self._auth_ok():
            self._json(401, {"error": {"message": "Invalid API key"}})
            return
        self._json(200, {"object": "list", "data": MOCK_MODELS})

    def do_POST(self):  # noqa: N802
        n = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(n).decode("utf-8"))
        if not self._auth_ok():
            self._json(401, {"error": {"message": "Invalid API key"}})
            return
        if "tools" not in payload:  # 测试连接
            self._json(200, {"choices": [{"message": {"role": "assistant", "content": "连接成功"}}]})
            return
        type(self).tool_rounds += 1
        if type(self).tool_rounds == 1:
            msg = {
                "role": "assistant",
                "content": "",
                "tool_calls": [{
                    "id": "call_e2e_1",
                    "type": "function",
                    "function": {
                        "name": "monthly_stats",
                        "arguments": json.dumps({"product": "大白菜", "year": 2026, "month": 11}, ensure_ascii=False),
                    },
                }],
            }
        else:
            tool_msgs = [m for m in payload.get("messages", []) if m.get("role") == "tool"]
            ok = bool(tool_msgs) and "0.316" in tool_msgs[-1].get("content", "")
            content = (
                "**大白菜 · 2026 年 11 月**\n- 月均价：**0.316 元/斤**（0.632 元/公斤）\n- 有效报价天数：**30 天**\n"
                "- 环比 **-18.77%**，同比 **-54.00%**\n\n（以上数字来自工具 monthly_stats 的真实返回；模拟模型仅用于端到端测试。）"
                if ok else "未收到预期的工具结果。"
            )
            msg = {"role": "assistant", "content": content}
        self._json(200, {"choices": [{"message": msg}]})

    def log_message(self, fmt, *args):  # noqa: A003
        return


def start(handler):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, t


def main() -> int:
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    upstream, up_t = start(MockSiliconFlow)
    up_base = f"http://127.0.0.1:{upstream.server_address[1]}/v1"
    app_srv, app_t = start(app.Handler)
    base = f"http://127.0.0.1:{app_srv.server_address[1]}/"

    steps = []

    def ok(msg):
        steps.append(msg)
        print("✅", msg)

    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width": 1440, "height": 1000}, locale="zh-CN")
            page.set_default_timeout(20000)
            page.goto(base, wait_until="networkidle")
            page.wait_for_function("document.getElementById('mode-text').textContent.includes('离线演示模式')")
            ok("首页加载完成，未配置密钥时显示「离线演示模式」")

            # ---- 打开页面自动弹出「模型与 API 设置」启动窗（无需点击按钮）----
            page.wait_for_selector("#settings-backdrop:not([hidden])")
            assert page.locator("#offline-mode").count() == 1 and not page.is_checked("#offline-mode")
            assert page.input_value("#provider-select") == "siliconflow"
            assert page.input_value("#base-url") == "https://api.siliconflow.cn/v1"
            opts = page.eval_on_selector_all("#provider-select option", "els => els.map(e => e.value)")
            assert set(["siliconflow", "dashscope", "deepseek", "openai", "custom"]).issubset(set(opts)), opts
            model_opts = page.eval_on_selector_all("#model-select option", "els => els.map(e => e.value)")
            assert model_opts[0] == "deepseek-ai/DeepSeek-V4.1-Flash", model_opts
            assert "Qwen/Qwen2.5-72B-Instruct" in model_opts and "deepseek-ai/DeepSeek-V3" in model_opts, model_opts
            assert page.input_value("#model-select") == "deepseek-ai/DeepSeek-V4.1-Flash"
            ok("打开页面即自动弹出「模型与 API 设置」：默认硅基流动、Base URL 自动填充、默认模型 DeepSeek-V4.1-Flash、内置模型下拉、5 个服务商预设，且「离线模式」默认未勾选")

            # ---- 填写模拟服务地址与密钥，拉取模型列表 ----
            page.fill("#base-url", up_base)
            page.fill("#api-key", GOOD_KEY)
            assert page.get_attribute("#api-key", "type") == "password"
            page.click("#toggle-key")
            assert page.get_attribute("#api-key", "type") == "text"
            page.click("#toggle-key")
            ok("API Key 输入框默认掩码显示，可切换显示/隐藏")

            page.click("#fetch-models")
            page.wait_for_function("document.getElementById('settings-status').textContent.includes('模型列表获取成功')")
            got = page.eval_on_selector_all("#model-select option", "els => els.map(e => e.value)")
            assert "Qwen/Qwen2.5-7B-Instruct" in got and "deepseek-ai/DeepSeek-V3" in got, got
            assert "BAAI/bge-m3" not in got and "black-forest-labs/FLUX.1-schnell" not in got, got
            page.select_option("#model-select", "Qwen/Qwen2.5-7B-Instruct")
            ok(f"获取模型列表成功：返回 {len(got) - 1} 个对话模型（向量/绘图/语音模型已过滤），可下拉选择")

            # ---- 测试连接 ----
            page.click("#test-conn")
            page.wait_for_function("document.getElementById('settings-status').textContent.includes('连接成功')")
            status_text = page.inner_text("#settings-status")
            assert "Qwen/Qwen2.5-7B-Instruct" in status_text and "连接成功" in status_text, status_text
            page.screenshot(path=str(SHOT_DIR / "ui_settings_modal_filled.png"))
            ok("「测试连接」通过：显示模型名、回复与耗时；已截图 ui_settings_modal_filled.png")

            # ---- 保存并应用 ----
            page.click("#apply-settings")
            page.wait_for_selector("#settings-backdrop[hidden]", state="attached")
            page.wait_for_function("document.getElementById('mode-text').textContent.includes('在线大模型')")
            badge = page.inner_text("#mode-text")
            assert "Qwen/Qwen2.5-7B-Instruct" in badge, badge
            assert not page.is_hidden("#key-dot")
            ok(f"保存并应用：右上角变为「{badge}」，密钥圆点提示亮起")

            # ---- 在线提问 ----
            q = "2026 年 11 月大白菜的月均价是多少？环比、同比各是多少？有多少天有报价？"
            page.fill("#question", q)
            page.click("#send-btn")
            page.wait_for_selector(".msg-agent .card .tag.live", timeout=30000)
            page.wait_for_function("document.querySelector('.msg-agent .answer').textContent.includes('0.316')")
            card_text = page.inner_text(".msg-agent .card")
            assert "0.316 元/斤" in card_text and "30 天" in card_text and "-54.00%" in card_text
            assert "Qwen/Qwen2.5-7B-Instruct" in card_text
            assert page.locator(".tool-log .tool-name").first.text_content().strip() == "monthly_stats"
            ok("在线提问：回答卡片标注「在线大模型 · Qwen/Qwen2.5-7B-Instruct」，数字来自真实工具调用，工具记录可见 monthly_stats")

            # ---- 密钥只在内存：浏览器持久存储为空 ----
            storage = page.evaluate("() => ({local: Object.keys(localStorage), session: Object.keys(sessionStorage), cookie: document.cookie})")
            assert storage["local"] == [] and storage["session"] == [] and storage["cookie"] == "", storage
            assert GOOD_KEY not in page.content(), "密钥不应出现在页面 HTML 中"
            ok("密钥未写入 localStorage / sessionStorage / cookie，也不出现在页面 HTML 中")

            page.screenshot(path=str(SHOT_DIR / "ui_live_answer_simulated.png"), full_page=True)
            ok("已截图 ui_live_answer_simulated.png（在线回答卡片 + 统计表 + 图表 + 工具调用记录）")

            # ---- 刷新后密钥清除（只在页面内存）----
            page.reload(wait_until="networkidle")
            page.wait_for_function("document.getElementById('mode-text').textContent.includes('离线演示模式')")
            page.wait_for_selector("#settings-backdrop:not([hidden])")  # 刷新后启动窗再次自动弹出
            assert page.input_value("#api-key") == ""
            ok("刷新页面后自动回到「离线演示模式」，API Key 输入框为空——证明密钥只保存在页面内存")

            # ---- 错误密钥的友好提示 ----
            page.fill("#base-url", up_base)
            page.fill("#api-key", BAD_KEY)
            page.click("#test-conn")
            page.wait_for_function("document.getElementById('settings-status').textContent.includes('连接失败')")
            err_text = page.inner_text("#settings-status")
            assert "401" in err_text and BAD_KEY not in err_text, err_text
            ok("错误密钥：提示「API Key 无效…（HTTP 401）」，且错误信息不回显密钥")
            page.click("#settings-close")

            # ---- 离线模式复选框：不填 Key 也能直接进入界面 ----
            page.click("#open-settings")
            page.wait_for_selector("#settings-backdrop:not([hidden])")
            page.check("#offline-mode")
            assert page.inner_text("#apply-settings").strip() == "离线进入"
            page.uncheck("#offline-mode")
            assert page.inner_text("#apply-settings").strip() == "保存并进入"
            page.check("#offline-mode")
            page.click("#apply-settings")
            page.wait_for_selector("#settings-backdrop[hidden]", state="attached")
            page.wait_for_function("document.getElementById('mode-text').textContent.includes('离线演示模式')")
            assert page.input_value("#api-key") == ""
            ok("「离线模式」复选框：勾选后主按钮变为「离线进入」，不填 Key 可直接进入界面并保持离线演示模式")

            browser.close()
    finally:
        app_srv.shutdown()
        app_srv.server_close()
        upstream.shutdown()
        upstream.server_close()
        app_t.join(timeout=3)
        up_t.join(timeout=3)

    print(f"\n端到端测试通过：{len(steps)} 项检查全部成功")
    return 0


if __name__ == "__main__":
    sys.exit(main())
