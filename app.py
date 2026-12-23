#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""菜价罗盘 · 本地 Web 界面（app.py）

设计说明：
    为了减少课程演示时的环境依赖，界面使用 Python 标准库 http.server + 原生
    HTML/CSS/JS 实现，不依赖 Streamlit/Gradio 等重型框架；启动后自动打开浏览器。
    智能体调用、工具计算、图表生成仍全部由 agent.py / tools.py 完成。

启动：
    python app.py                 # 默认 http://127.0.0.1:8765 ，自动打开浏览器
    python app.py --no-browser    # 不自动打开浏览器（截图/自动化测试用）
    python app.py --port 9000

接口：
    GET  /                 前端页面
    GET  /api/status       运行模式、数据概况、服务商与模型预设
    POST /api/ask          {"question": "...", "mode": "auto"|"offline"|"live",
                            "llm": {"api_key": "...", "base_url": "...", "model": "...", "provider": "..."}?}
    POST /api/test         {"llm": {...}}  用最小对话请求测试模型连接（Key / 地址 / 模型名）
    POST /api/models       {"llm": {...}}  拉取 OpenAI 兼容接口的可用对话模型列表
    GET  /static/...       前端静态资源（ui/）
    GET  /data/output/...  图表 PNG / 数据表 CSV（data/output/）

安全说明：
    界面「API 设置」填写的密钥只随单次请求放入内存中的 llm 字段，本服务不把它写入磁盘、
    不写入日志、不放入响应（响应返回前统一用 _scrub_key 抹除）；服务端只监听 127.0.0.1。
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import sys
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional

ROOT = Path(__file__).resolve().parent
UI_DIR = ROOT / "ui"
OUTPUT_DIR = ROOT / "data" / "output"
SUMMARY_JSON = ROOT / "data" / "build_summary.json"
# 诊断日志统一放在 data/output/logs/，不污染项目根目录（仅路径/状态/UA，不含请求体与密钥）
LOG_DIR = OUTPUT_DIR / "logs"
# 界面访问日志（仅路径/状态/UA，不含请求体与密钥）：排查“界面点了没反应”时确认浏览器到底加载了哪个版本的前端
ACCESS_LOG = LOG_DIR / "ui_access.log"
# 前端自检事件日志（点击「API 设置」、弹窗打开后的实际显示状态；仅诊断用，不含密钥）
UI_EVENT_LOG = LOG_DIR / "ui_event.log"
# 多线程同时写日志时串行化，避免截断/覆盖竞争
_LOG_LOCK = threading.Lock()

# 服务版本与能力标识：前端据此识别“是否连到了旧版后台进程”，避免旧窗口占用端口导致界面异常
SERVICE_VERSION = "1.1"
SERVICE_FEATURES = ["llm_settings", "models", "test"]

import agent  # noqa: E402
import tools  # noqa: E402

SAMPLE_QUESTIONS = [
    "2026 年 11 月大白菜的月均价是多少？环比、同比各是多少？有多少天有报价？",
    "2025-01-01 到 2026-12-21 哪些蔬菜价格波动最大？给出前 10 名（至少 365 天数据）并画图；再说明把门槛放宽到 30 天会有什么变化。",
    "菠菜哪几个月通常最贵？用季节指数说明。",
    "2026 年 8 月番茄的月均价，与 2025 年 8 月相比涨跌多少？",
    "最新一天土豆的价格处于过去一年的什么分位？中位数是多少？",
    "画出 2026 年黄瓜的日价格走势图（元/公斤）。",
    "2025 年和 2026 年春节所在月份（2025-01、2026-02）的蔬菜均价对比，并说明缺失日期的影响。",
    "2026 年 7 月大白菜为什么涨价？",
]


def _safe_join(base: Path, rel: str) -> Path:
    """防止路径穿越：只允许访问 base 目录内的文件。"""
    base_resolved = base.resolve()
    target = (base / rel).resolve()
    if base_resolved != target and base_resolved not in target.parents:
        raise ValueError("forbidden path")
    return target


def _status() -> Dict[str, Any]:
    cfg = agent.get_llm_config()
    data_info: Dict[str, Any] = {}
    try:
        if SUMMARY_JSON.exists():
            s = json.loads(SUMMARY_JSON.read_text(encoding="utf-8"))
            data_info = {
                "date_range": s.get("date_range"),
                "n_rows": s.get("daily_rows"),
                "n_products": s.get("n_products"),
                "n_dates_with_data": s.get("n_dates_with_data"),
                "missing_dates_count": s.get("missing_dates_count"),
                "daily_rows_min_median_max": [s.get("daily_rows_min"), s.get("daily_rows_median"), s.get("daily_rows_max")],
                "missing_date_ranges": ["2025-01-28~2025-02-04", "2026-02-17~2026-02-23"],
            }
    except Exception:
        data_info = {}
    return {
        "ok": True,
        "server_version": SERVICE_VERSION,
        "features": SERVICE_FEATURES,
        "live_available": agent.live_available(),
        "model": cfg["model"] if agent.live_available() else None,
        "mode_default": "live" if agent.live_available() else "offline_demo",
        "env_configured": agent.live_available(),
        "env_source": cfg["source"] if agent.live_available() else None,
        "presets": agent.get_presets(),
        "data": data_info,
        "sample_questions": SAMPLE_QUESTIONS,
        "unit_note": tools.UNIT_NOTE,
        "server_time": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def _extract_llm(payload: Dict[str, Any]) -> Optional[Dict[str, str]]:
    """从请求体取界面填写的模型配置（只用于当次请求，不落盘、不打印日志）。

    api_key 为空视为「未提供」，服务端回退到环境变量 / 离线演示。
    """
    llm = payload.get("llm")
    if llm is None:
        return None
    if not isinstance(llm, dict):
        raise ValueError("llm 字段格式错误，应为对象")
    api_key = str(llm.get("api_key") or "").strip()
    base_url = str(llm.get("base_url") or "").strip()
    model = str(llm.get("model") or "").strip()
    provider = str(llm.get("provider") or "").strip()
    if len(api_key) > 512 or len(base_url) > 300 or len(model) > 200 or len(provider) > 40:
        raise ValueError("模型配置字段过长")
    if not api_key:
        return None
    return {"api_key": api_key, "base_url": base_url, "model": model, "provider": provider}


def _scrub_key(obj: Any, api_key: str) -> Any:
    """递归把结果中可能出现的密钥替换为 ***，确保密钥不会回到浏览器端或写入日志。"""
    if not api_key:
        return obj
    if isinstance(obj, str):
        return obj.replace(api_key, "***")
    if isinstance(obj, list):
        return [_scrub_key(x, api_key) for x in obj]
    if isinstance(obj, dict):
        return {k: _scrub_key(v, api_key) for k, v in obj.items()}
    return obj


class Handler(BaseHTTPRequestHandler):
    server_version = "CaiJiaLuoPan/1.1"
    force_offline = False

    # -------- 基础响应 --------
    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        # 本地演示服务全部禁用缓存：改完界面文件后刷新即可生效，避免浏览器继续使用旧版 app.js
        self.send_header("Cache-Control", "no-store, max-age=0")
        self.send_header("Pragma", "no-cache")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass
        self._log_access(status, len(body))

    def _log_access(self, status: int, size: int) -> None:
        """把访问记录追加到 data/output/logs/ui_access.log（只记方法/路径/状态/大小/UA，不记请求体与密钥）。

        用于排查「API 设置点了没反应」：可以直接看到浏览器请求的是哪个版本的 app.js（?v= 时间戳）、
        有没有请求 /api/status，从而区分旧缓存、脚本被拦截还是前端执行异常。
        """
        try:
            if self.path == "/favicon.ico":
                return
            ua = (self.headers.get("User-Agent") or "")[:220].replace("\r", " ").replace("\n", " ")
            ref = (self.headers.get("Referer") or "")[:220].replace("\r", " ").replace("\n", " ")
            line = (
                f"{time.strftime('%Y-%m-%d %H:%M:%S')} | {self.command} {self.path[:300]} | {status} | {size}B"
                f" | ua={ua} | ref={ref}\n"
            )
            with _LOG_LOCK:
                ACCESS_LOG.parent.mkdir(parents=True, exist_ok=True)
                with ACCESS_LOG.open("a", encoding="utf-8") as f:
                    f.write(line)
                if ACCESS_LOG.stat().st_size > 400_000:  # 只保留最近约 1500 行，避免日志无限增长
                    tail = ACCESS_LOG.read_text(encoding="utf-8", errors="ignore").splitlines()[-1500:]
                    ACCESS_LOG.write_text("\n".join(tail) + "\n", encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass

    def _send_index(self) -> None:
        """返回 index.html，并把静态资源的版本占位符替换为 app.js/style.css 的最新修改时间。

        这样每次改动前端文件后，HTML 里的 /static/app.js?v=... 会自动变化，
        浏览器不会继续用缓存中的旧脚本（旧脚本里没有「API 设置」的事件绑定，表现为点了没反应）。
        """
        try:
            html = (UI_DIR / "index.html").read_text(encoding="utf-8")
            assets = [UI_DIR / "app.js", UI_DIR / "style.css"]
            stamp = max(int(p.stat().st_mtime) for p in assets if p.exists())
            html = html.replace("__ASSET_V__", str(stamp))
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"ok": False, "error": f"读取页面失败：{exc}"})
            return
        self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")

    def _send_json(self, status: int, obj: Dict[str, Any]) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _send_file(self, path: Path) -> None:
        if not path.exists() or not path.is_file():
            self._send_json(404, {"ok": False, "error": "文件不存在"})
            return
        ctype, _ = mimetypes.guess_type(str(path))
        if path.suffix.lower() == ".js":
            ctype = "application/javascript"
        if ctype is None:
            ctype = "application/octet-stream"
        if ctype.startswith("text/") or ctype in {"application/javascript", "application/json"}:
            ctype += "; charset=utf-8"
        try:
            body = path.read_bytes()
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"ok": False, "error": f"读取文件失败：{exc}"})
            return
        self._send(200, body, ctype)

    # -------- GET --------
    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)

        if path in {"/", "/index.html"}:
            self._send_index()
            return
        if path == "/favicon.ico":
            self._send(204, b"", "image/x-icon")
            return
        if path == "/api/status":
            self._send_json(200, _status())
            return
        if path == "/api/health":
            self._send_json(200, {"ok": True, "time": time.strftime("%Y-%m-%d %H:%M:%S")})
            return
        if path.startswith("/static/"):
            rel = path[len("/static/"):]
            try:
                self._send_file(_safe_join(UI_DIR, rel))
            except ValueError:
                self._send_json(403, {"ok": False, "error": "forbidden"})
            return
        if path.startswith("/data/output/"):
            rel = path[len("/data/output/"):]
            try:
                self._send_file(_safe_join(OUTPUT_DIR, rel))
            except ValueError:
                self._send_json(403, {"ok": False, "error": "forbidden"})
            return
        self._send_json(404, {"ok": False, "error": f"未知路径：{path}"})

    # -------- POST --------
    def _read_json(self, max_bytes: int = 200_000) -> Dict[str, Any]:
        """读取并解析 JSON 请求体（限制大小，要求顶层为对象）。"""
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > max_bytes:
            raise ValueError("请求体为空或过大")
        data = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("请求体必须是 JSON 对象")
        return data

    def _handle_ask(self, payload: Dict[str, Any]) -> None:
        """处理自然语言提问；可携带界面填写的 llm 配置（仅本次请求使用）。"""
        question = str(payload.get("question") or "").strip()
        if not question:
            raise ValueError("问题不能为空")
        if len(question) > 600:
            raise ValueError("问题过长（最多 600 字），请精简后重试")
        mode = str(payload.get("mode") or "auto").lower().strip()
        if mode not in {"auto", "offline", "live"}:
            raise ValueError("mode 只能是 auto / offline / live")
        if self.force_offline:
            mode = "offline"
        llm_cfg = _extract_llm(payload)
        t0 = time.time()
        result = agent.answer(question, mode=mode, llm_config=llm_cfg)
        if llm_cfg:
            # 双保险：返回前抹掉可能出现在错误信息里的密钥
            result = _scrub_key(result, llm_cfg["api_key"])
        result["server_elapsed_ms"] = int((time.time() - t0) * 1000)
        result["question"] = question
        result["server_time"] = time.strftime("%Y-%m-%d %H:%M:%S")
        self._send_json(200, result)

    def _handle_test_llm(self, payload: Dict[str, Any]) -> None:
        """测试模型连接：最小对话请求验证 Key / Base URL / 模型名。"""
        llm_cfg = _extract_llm(payload)
        if not llm_cfg:
            raise ValueError("请先填写 API Key")
        out = agent.test_connection(llm_cfg)
        self._send_json(200, _scrub_key(out, llm_cfg["api_key"]))

    def _handle_list_models(self, payload: Dict[str, Any]) -> None:
        """拉取 OpenAI 兼容接口的模型列表（已过滤向量/绘图/语音等非对话模型）。"""
        llm_cfg = _extract_llm(payload)
        if not llm_cfg:
            raise ValueError("请先填写 API Key")
        out = agent.list_models(llm_cfg["api_key"], llm_cfg["base_url"])
        self._send_json(200, _scrub_key(out, llm_cfg["api_key"]))

    def _handle_ui_event(self, payload: Dict[str, Any]) -> None:
        """记录前端自检事件（点击「API 设置」、弹窗显示状态等），写入 data/output/logs/ui_event.log。

        只接受有限的白名单字段，不接收/不记录任何密钥或大段文本。
        """
        allowed = ["event", "ui", "target", "hidden", "preDisplay", "display", "visibility", "opacity", "rect",
                   "viewport", "dpr", "screen", "active", "note", "error", "hasAttr", "elCount",
                   "sheetHrefs", "displayRules"]
        safe = {k: payload.get(k) for k in allowed if k in payload}
        try:
            line = time.strftime("%Y-%m-%d %H:%M:%S") + " | " + json.dumps(safe, ensure_ascii=False)[:4000] + "\n"
            with _LOG_LOCK:
                UI_EVENT_LOG.parent.mkdir(parents=True, exist_ok=True)
                with UI_EVENT_LOG.open("a", encoding="utf-8") as f:
                    f.write(line)
        except Exception:  # noqa: BLE001
            pass
        self._send_json(200, {"ok": True})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        routes = {
            "/api/ask": self._handle_ask,
            "/api/test": self._handle_test_llm,
            "/api/models": self._handle_list_models,
            "/api/ui-event": self._handle_ui_event,
        }
        handler = routes.get(parsed.path)
        if handler is None:
            self._send_json(404, {"ok": False, "error": f"未知接口：{parsed.path}"})
            return
        try:
            payload = self._read_json()
            handler(payload)
        except json.JSONDecodeError:
            self._send_json(400, {"ok": False, "error": "请求 JSON 格式错误"})
        except ValueError as exc:
            self._send_json(400, {"ok": False, "error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"ok": False, "error": f"服务端错误：{type(exc).__name__}: {exc}"})

    # 静默常规访问日志，仅保留错误
    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        return


def find_free_port(host: str, start_port: int) -> int:
    import socket
    for port in range(start_port, start_port + 30):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
                return port
            except OSError:
                continue
    raise RuntimeError(f"端口 {start_port}~{start_port + 29} 均被占用，请用 --port 指定其他端口。")


def main() -> int:
    parser = argparse.ArgumentParser(description="菜价罗盘本地 Web 界面")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址，默认 127.0.0.1（仅本机）")
    parser.add_argument("--port", type=int, default=8765, help="端口，默认 8765；被占用时自动顺延")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    parser.add_argument("--offline", action="store_true", help="强制离线演示模式（不调用大模型）")
    args = parser.parse_args()

    Handler.force_offline = args.offline
    port = find_free_port(args.host, args.port)
    url = f"http://{args.host}:{port}/"
    server = ThreadingHTTPServer((args.host, port), Handler)
    server.daemon_threads = True
    live = agent.live_available() and not args.offline
    print("=" * 64)
    print("  菜价罗盘 · 新发地蔬菜价格分析智能体")
    print(f"  服务版本：{SERVICE_VERSION}（含界面「API 设置」：硅基流动 / 百炼 / DeepSeek / OpenAI 等）")
    print(f"  界面地址：{url}")
    if port != args.port:
        print(f"  [注意] 端口 {args.port} 已被占用（可能是之前打开的启动窗口没有关闭），本次改用 {port}。")
        print("         浏览器已按新地址打开；如果看到的是旧页面，请关闭所有旧的启动窗口后重新双击 启动.bat。")
    print(f"  运行模式：{'在线大模型（' + agent.get_llm_config()['model'] + '，来自环境变量）' if live else '离线演示模式（可在界面右上角「API 设置」填写硅基流动等 API Key 启用在线大模型）'}")
    print("  密钥安全：界面填写的 API Key 只保存在浏览器页面内存，随单次请求转发，不写入磁盘与日志")
    print("  按 Ctrl + C 停止服务")
    print("=" * 64)
    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
