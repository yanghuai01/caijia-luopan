#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""界面「API 设置」相关测试：请求级密钥/模型覆盖、测试连接、模型列表、Web 路由与密钥不回显。

全部使用本地模拟的 OpenAI 兼容服务，不访问外网、不调用真实大模型、不使用真实密钥。
"""

import json
import re
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import agent  # noqa: E402
import app  # noqa: E402

GOOD_KEY = "sk-ui-good-test-key"
BAD_KEY = "sk-ui-bad-test-key"
MODELS = [
    {"id": "Qwen/Qwen2.5-72B-Instruct", "object": "model"},
    {"id": "Qwen/Qwen2.5-7B-Instruct", "object": "model"},
    {"id": "deepseek-ai/DeepSeek-V3", "object": "model"},
    {"id": "BAAI/bge-m3", "object": "model"},
    {"id": "black-forest-labs/FLUX.1-schnell", "object": "model"},
    {"id": "FunAudioLLM/SenseVoiceSmall", "object": "model"},
    {"id": "Qwen/Qwen2.5-72B-Instruct", "object": "model"},  # 重复项应去重
]


class MockOpenAIHandler(BaseHTTPRequestHandler):
    """模拟 SiliconFlow 风格的 OpenAI 兼容接口（/v1/models 与 /v1/chat/completions）。"""

    auth_headers = []
    chat_payloads = []

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self):
        auth = self.headers.get("Authorization") or ""
        type(self).auth_headers.append(auth)
        return auth == f"Bearer {GOOD_KEY}"

    def do_GET(self):  # noqa: N802
        if not self.path.endswith("/models"):
            self._json(404, {"error": {"message": "not found"}})
            return
        if not self._authorized():
            self._json(401, {"error": {"message": f"Invalid API key: {self.headers.get('Authorization')}"}})
            return
        self._json(200, {"object": "list", "data": MODELS})

    def do_POST(self):  # noqa: N802
        n = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(n).decode("utf-8"))
        if not self._authorized():
            # 故意把请求头里的密钥回显在错误信息里，用于验证服务端会抹除密钥
            self._json(401, {"error": {"message": f"Invalid API key: {self.headers.get('Authorization')}"}})
            return
        type(self).chat_payloads.append(payload)
        tool_rounds = [p for p in type(self).chat_payloads if "tools" in p]
        if "tools" not in payload:  # 测试连接用的最小对话请求
            msg = {"role": "assistant", "content": "连接成功"}
        elif len(tool_rounds) == 1:
            msg = {
                "role": "assistant",
                "content": "",
                "tool_calls": [{
                    "id": "call_ui_1",
                    "type": "function",
                    "function": {
                        "name": "monthly_stats",
                        "arguments": json.dumps({"product": "大白菜", "year": 2026, "month": 11}, ensure_ascii=False),
                    },
                }],
            }
        else:
            tool_msgs = [m for m in payload.get("messages", []) if m.get("role") == "tool"]
            if tool_msgs and "0.316" in tool_msgs[-1].get("content", ""):
                msg = {"role": "assistant", "content": "2026 年 11 月大白菜月均价 0.316 元/斤（30 天，环比 -18.77%，同比 -54.00%）。"}
            else:
                msg = {"role": "assistant", "content": "未收到预期的工具结果。"}
        self._json(200, {"choices": [{"message": msg}]})

    def log_message(self, fmt, *args):  # noqa: A003
        return


def _start(handler):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, t


def _stop(srv, t):
    srv.shutdown()
    srv.server_close()
    t.join(timeout=3)


def _clear_env(monkeypatch):
    for k in ["SILICONFLOW_API_KEY", "DASHSCOPE_API_KEY", "OPENAI_API_KEY", "LLM_API_KEY", "OPENAI_BASE_URL", "LLM_MODEL"]:
        monkeypatch.delenv(k, raising=False)


def _post_json(url, obj, timeout=30):
    req = urllib.request.Request(url, data=json.dumps(obj).encode("utf-8"), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def test_normalize_base_url():
    assert agent.normalize_base_url("https://api.siliconflow.cn/v1/") == "https://api.siliconflow.cn/v1"
    assert agent.normalize_base_url("api.siliconflow.cn/v1") == "https://api.siliconflow.cn/v1"
    assert agent.normalize_base_url("https://api.siliconflow.cn/v1/chat/completions") == "https://api.siliconflow.cn/v1"
    assert agent.normalize_base_url("http://127.0.0.1:11434/v1/models/") == "http://127.0.0.1:11434/v1"
    assert agent.normalize_base_url("   ") == ""


def test_env_siliconflow_config(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("SILICONFLOW_API_KEY", "sk-env-silicon")
    cfg = agent.get_llm_config()
    assert cfg["api_key"] == "sk-env-silicon"
    assert cfg["base_url"] == "https://api.siliconflow.cn/v1"
    assert cfg["model"] == "deepseek-ai/DeepSeek-V4.1-Flash"
    assert cfg["source"] == "SILICONFLOW_API_KEY"


def test_ui_override_runs_live_without_env(monkeypatch):
    _clear_env(monkeypatch)
    MockOpenAIHandler.auth_headers = []
    MockOpenAIHandler.chat_payloads = []
    srv, t = _start(MockOpenAIHandler)
    port = srv.server_address[1]
    try:
        llm_cfg = {
            "api_key": GOOD_KEY,
            "base_url": f"http://127.0.0.1:{port}/v1/",  # 结尾斜杠应被规范化
            "model": "Qwen/Qwen2.5-7B-Instruct",          # 界面选择的模型应覆盖环境变量默认值
            "provider": "siliconflow",
        }
        out = agent.answer("2026 年 11 月大白菜的月均价是多少？", mode="auto", llm_config=llm_cfg)
    finally:
        _stop(srv, t)

    assert out["mode"] == "live"
    assert out["model"] == "Qwen/Qwen2.5-7B-Instruct"
    assert "界面填写" in out["llm_source"]
    assert [c["tool"] for c in out["tool_calls"]] == ["monthly_stats"]
    assert "0.316 元/斤" in out["answer"]
    # 模拟服务端收到的 Authorization 与模型名必须来自界面配置
    assert MockOpenAIHandler.auth_headers and all(h == f"Bearer {GOOD_KEY}" for h in MockOpenAIHandler.auth_headers)
    assert len(MockOpenAIHandler.chat_payloads) == 2
    assert all(p["model"] == "Qwen/Qwen2.5-7B-Instruct" for p in MockOpenAIHandler.chat_payloads)
    # 密钥不出现在任何返回结果中
    assert GOOD_KEY not in json.dumps(out, ensure_ascii=False)


def test_ui_wrong_key_is_friendly_and_never_echoed(monkeypatch):
    _clear_env(monkeypatch)
    MockOpenAIHandler.auth_headers = []
    MockOpenAIHandler.chat_payloads = []
    srv, t = _start(MockOpenAIHandler)
    port = srv.server_address[1]
    try:
        llm_cfg = {"api_key": BAD_KEY, "base_url": f"http://127.0.0.1:{port}/v1", "model": "Qwen/Qwen2.5-7B-Instruct"}
        out = agent.answer("2026 年 11 月大白菜的月均价是多少？", mode="auto", llm_config=llm_cfg)
        test_res = agent.test_connection(llm_cfg)
        models_res = agent.list_models(BAD_KEY, f"http://127.0.0.1:{port}/v1")
    finally:
        _stop(srv, t)

    assert out["mode"] == "live_error"
    assert "API Key 无效" in out["answer"] and "401" in out["answer"]
    assert out["tool_calls"] == []
    assert test_res["ok"] is False and "401" in test_res["error"]
    assert models_res["ok"] is False and "401" in models_res["error"] and models_res["models"] == []
    for blob in (out, test_res, models_res):
        assert BAD_KEY not in json.dumps(blob, ensure_ascii=False)


def test_test_connection_and_list_models(monkeypatch):
    _clear_env(monkeypatch)
    srv, t = _start(MockOpenAIHandler)
    port = srv.server_address[1]
    base = f"http://127.0.0.1:{port}/v1"
    try:
        ok_res = agent.test_connection({"api_key": GOOD_KEY, "base_url": base, "model": "Qwen/Qwen2.5-7B-Instruct"})
        listing = agent.list_models(GOOD_KEY, base)
        missing = agent.test_connection({"api_key": "", "base_url": base, "model": "m"})
        no_base = agent.test_connection({"api_key": GOOD_KEY, "base_url": "", "model": "m"})
    finally:
        _stop(srv, t)

    assert ok_res["ok"] is True and ok_res["reply"] == "连接成功" and ok_res["model"] == "Qwen/Qwen2.5-7B-Instruct"
    assert listing["ok"] is True
    assert listing["total_returned"] == len(MODELS)
    assert listing["models"] == ["deepseek-ai/DeepSeek-V3", "Qwen/Qwen2.5-72B-Instruct", "Qwen/Qwen2.5-7B-Instruct"] or \
        set(listing["models"]) == {"deepseek-ai/DeepSeek-V3", "Qwen/Qwen2.5-72B-Instruct", "Qwen/Qwen2.5-7B-Instruct"}
    assert len(listing["models"]) == 3  # 去重 + 过滤掉向量/绘图/语音模型
    assert all(("bge" not in m.lower() and "flux" not in m.lower() and "sensevoice" not in m.lower()) for m in listing["models"])
    assert missing["ok"] is False and "API Key" in missing["error"]
    assert no_base["ok"] is False and "Base URL" in no_base["error"]


def test_app_routes_use_request_llm_override(monkeypatch):
    """通过 app.py 的真实 HTTP 路由走一遍：/api/status → /api/models → /api/test → /api/ask。"""
    _clear_env(monkeypatch)
    MockOpenAIHandler.auth_headers = []
    MockOpenAIHandler.chat_payloads = []
    upstream, up_t = _start(MockOpenAIHandler)
    up_port = upstream.server_address[1]
    app_srv, app_t = _start(app.Handler)
    base = f"http://127.0.0.1:{app_srv.server_address[1]}"
    try:
        with urllib.request.urlopen(base + "/api/status", timeout=15) as r:
            st = json.loads(r.read().decode("utf-8"))
        presets = {p["id"]: p for p in st["presets"]}
        assert presets["siliconflow"]["base_url"] == "https://api.siliconflow.cn/v1"
        assert presets["siliconflow"]["default_model"] == "deepseek-ai/DeepSeek-V4.1-Flash"
        assert presets["siliconflow"]["default_model"] in presets["siliconflow"]["models"]
        assert presets["siliconflow"]["models"][0] == "deepseek-ai/DeepSeek-V4.1-Flash"
        assert st["env_configured"] is False and st["live_available"] is False

        llm = {"api_key": GOOD_KEY, "base_url": f"http://127.0.0.1:{up_port}/v1", "model": "Qwen/Qwen2.5-7B-Instruct", "provider": "siliconflow"}

        code, models_res = _post_json(base + "/api/models", {"llm": llm})
        assert code == 200 and models_res["ok"] is True and len(models_res["models"]) == 3

        code, test_res = _post_json(base + "/api/test", {"llm": llm})
        assert code == 200 and test_res["ok"] is True

        code, ask_res = _post_json(base + "/api/ask", {"question": "2026 年 11 月大白菜月均价是多少？", "llm": llm})
        assert code == 200
        assert ask_res["mode"] == "live"
        assert ask_res["model"] == "Qwen/Qwen2.5-7B-Instruct"
        assert [c["tool"] for c in ask_res["tool_calls"]] == ["monthly_stats"]
        assert GOOD_KEY not in json.dumps(ask_res, ensure_ascii=False)

        bad = dict(llm, api_key=BAD_KEY)
        code, bad_res = _post_json(base + "/api/ask", {"question": "大白菜月均价是多少？", "llm": bad})
        assert code == 200 and bad_res["mode"] == "live_error"
        assert BAD_KEY not in json.dumps(bad_res, ensure_ascii=False)

        code, err = _post_json(base + "/api/test", {"llm": {"api_key": "", "base_url": "x", "model": "y"}})
        assert code == 400 and "API Key" in err["error"]

        code, err = _post_json(base + "/api/models", {"llm": {"api_key": GOOD_KEY, "base_url": ""}})
        assert code == 200 and err["ok"] is False and "Base URL" in err["error"]
    finally:
        _stop(app_srv, app_t)
        _stop(upstream, up_t)


def test_status_and_index_versioned_assets_no_store():
    """界面资源带版本号且禁用缓存，/api/status 带版本与能力标识（用于识别旧后台进程）。"""
    app_srv, app_t = _start(app.Handler)
    base = f"http://127.0.0.1:{app_srv.server_address[1]}"
    try:
        with urllib.request.urlopen(base + "/", timeout=15) as r:
            html = r.read().decode("utf-8")
            cache = r.headers.get("Cache-Control") or ""
        assert "__ASSET_V__" not in html
        assert re.search(r"/static/app\.js\?v=\d+", html)
        assert re.search(r"/static/style\.css\?v=\d+", html)
        assert "no-store" in cache

        with urllib.request.urlopen(base + "/static/app.js", timeout=15) as r:
            js = r.read().decode("utf-8")
            assert "no-store" in (r.headers.get("Cache-Control") or "")
        assert 'openSettingsBtn.addEventListener("click", openSettings)' in js

        with urllib.request.urlopen(base + "/api/status", timeout=15) as r:
            st = json.loads(r.read().decode("utf-8"))
        assert "llm_settings" in st["features"] and st["server_version"]
    finally:
        _stop(app_srv, app_t)


def test_frontend_has_visible_error_banner_and_stale_backend_guard():
    """脚本异常可见化 + 旧版后台进程识别：避免「API 设置点了没反应」无从排查。"""
    js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
    css = (ROOT / "ui" / "style.css").read_text(encoding="utf-8")
    html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
    for marker in ["ui-error-banner", "unhandledrejection", "backendStale", "resp.status === 404", "检测到旧版后台服务"]:
        assert marker in js, marker
    assert ".ui-error-banner" in css
    # 脚本版本标记 + ES5 看门狗：app.js 未执行时页面顶部给出提示（区分旧缓存 / 浏览器不兼容）
    assert 'window.__CJLPUI__ = "1.1"' in js
    assert "window.__CJLPUI__" in html and "ui-boot-warning" in html and "<noscript>" in html


def test_static_ui_contains_settings_controls():
    html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
    js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
    for marker in ["open-settings", "settings-backdrop", "api-key", "provider-select", "model-select", "fetch-models", "test-conn", "apply-settings", "clear-key", "offline-mode"]:
        assert marker in html, marker
    for marker in ["/api/test", "/api/models", "payload.llm", "llmState"]:
        assert marker in js, marker
    assert "localStorage." not in js and "sessionStorage." not in js  # 密钥只在页面内存，不写入浏览器持久存储


def test_ui_access_log_records_requests_without_secrets(tmp_path, monkeypatch):
    """界面访问日志（.ui_access.log）：记录路径/状态/UA 便于排查「点了没反应」，且不含请求体与密钥。"""
    log_file = tmp_path / "ui_access.log"
    monkeypatch.setattr(app, "ACCESS_LOG", log_file)
    app_srv, app_t = _start(app.Handler)
    base = f"http://127.0.0.1:{app_srv.server_address[1]}"
    try:
        with urllib.request.urlopen(base + "/?settings=1", timeout=15) as r:
            html = r.read().decode("utf-8")
        m = re.search(r"/static/app\.js\?v=(\d+)", html)
        assert m, "index.html 应带版本化的 app.js 引用"
        ver = m.group(1)
        with urllib.request.urlopen(base + f"/static/app.js?v={ver}", timeout=15) as r:
            r.read()
        with urllib.request.urlopen(base + "/api/status", timeout=15) as r:
            r.read()
    finally:
        _stop(app_srv, app_t)
    text = log_file.read_text(encoding="utf-8")
    assert "GET /?settings=1 | 200" in text
    assert f"GET /static/app.js?v={ver} | 200" in text
    assert "GET /api/status | 200" in text
    assert "ua=" in text and "ref=" in text
    for secret in ["api_key", "Authorization", "sk-", "Bearer"]:
        assert secret not in text, secret


def test_ui_event_log_records_click_and_modal_state(tmp_path, monkeypatch):
    """前端自检事件（.ui_event.log）：记录点击与弹窗显示状态，只保留白名单字段，不会写入密钥。"""
    log_file = tmp_path / "ui_event.log"
    monkeypatch.setattr(app, "UI_EVENT_LOG", log_file)
    app_srv, app_t = _start(app.Handler)
    base = f"http://127.0.0.1:{app_srv.server_address[1]}"
    try:
        code, res = _post_json(base + "/api/ui-event", {
            "event": "open_settings",
            "hidden": False,
            "display": "flex",
            "rect": [0, 0, 1440, 1000],
            "api_key": GOOD_KEY,  # 即使被夹带也只保留白名单字段
        })
        assert code == 200 and res == {"ok": True}
    finally:
        _stop(app_srv, app_t)
    text = log_file.read_text(encoding="utf-8")
    assert "open_settings" in text and '"display": "flex"' in text and '"hidden": false' in text
    assert GOOD_KEY not in text and "api_key" not in text


def test_startup_modal_with_offline_option():
    """打开页面自动弹出设置窗：可填 Key 选模型，也可勾选「离线模式」直接进入（不再依赖点击按钮）。"""
    html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
    js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
    assert 'id="offline-mode"' in html and 'class="offline-toggle"' in html
    assert "保存并进入" in html and "离线模式" in html
    for marker in ["autoSettings", "syncOfflineUi", '"离线进入"', '"保存并进入"']:
        assert marker in js, marker
    # 某些弹窗拦截样式会把 .modal-backdrop 设成 display:none（用户端日志 hidden=false 但 display=none）：
    # 打开时必须用内联 !important 强制显示，并记录命中的规则
    assert 'settingsBackdrop.style.setProperty("display", "flex", "important")' in js
    assert 'settingsBackdrop.style.removeProperty("display")' in js
    assert 'settingsBackdrop.style.setProperty("visibility", "visible", "important")' in js
    assert "collectModalDisplayRules" in js and "preDisplay" in js


def test_sample_click_clears_input_and_markdown_tables_render():
    """点击左侧推荐问题后清空输入框；在线模型返回的 Markdown 标题与表格能被渲染。"""
    js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
    css = (ROOT / "ui" / "style.css").read_text(encoding="utf-8")
    assert "推荐问题发出后清空输入框" in js and 'questionEl.value = "";' in js
    for marker in ["splitMarkdownTableRow", "isMarkdownTableSeparator", "renderMarkdownTable", "md-h", "md-table-wrap"]:
        assert marker in js, marker
    assert ".answer .md-h" in css and ".answer .md-table-wrap" in css
    # 单星号斜体（在线模型回答中常见）应渲染为 <em>，不残留字面量星号
    assert 'replace(/\\*([^*\\n]+)\\*/g, "<em>$1</em>")' in js
