#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""菜价罗盘 · 智能体层（agent.py）

提供两种运行模式：
    1. 在线模式（live）：OpenAI 兼容接口的 function calling 循环。支持硅基流动（SiliconFlow）、
       阿里云 DashScope、DeepSeek、OpenAI 或任意 OpenAI 兼容服务。密钥来源有两种：
           a. 环境变量：SILICONFLOW_API_KEY / DASHSCOPE_API_KEY / OPENAI_API_KEY（+ OPENAI_BASE_URL / LLM_MODEL）；
           b. 界面「API 设置」：浏览器内存中的 api_key / base_url / model 随每次请求传入（llm_config 参数），
              只用于当次调用，不写入磁盘、不打印日志、不进入返回结果。
    2. 离线演示模式（offline_demo）：未配置模型密钥时，用本地规则解析常见问题意图，
       调度同一套真实工具（tools.py）计算并生成回答；回答中明确标注未调用大模型。

对外主要接口：
    answer(question, mode="auto", llm_config=None) -> dict
        mode: "auto"（有密钥用在线，否则离线演示）| "offline" | "live"
        llm_config: 可选 {"api_key": "...", "base_url": "https://api.siliconflow.cn/v1", "model": "..."}
    test_connection(llm_config) -> dict     最小对话请求，验证密钥 / 地址 / 模型是否可用
    list_models(api_key, base_url) -> dict  拉取 OpenAI 兼容接口的对话模型列表

命令行：
    python agent.py --offline "2026 年 11 月大白菜的月均价是多少？"
    python agent.py "2026 年 11 月大白菜的月均价是多少？" --json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import tools

DATA_START = "2025-01-01"
DATA_END = "2026-12-21"
_DOTENV_LOADED = False


def _load_dotenv() -> None:
    """如果项目根目录存在 .env 文件，则把其中的 KEY=VALUE 读入环境变量。

    仅填补尚未设置的环境变量；不会打印或记录任何值。提交包不包含 .env，
    只提供 .env.example 模板，密钥只保存在本机环境变量中。
    """
    global _DOTENV_LOADED
    if _DOTENV_LOADED:
        return
    _DOTENV_LOADED = True
    p = Path(__file__).resolve().parent / ".env"
    if not p.exists():
        return
    try:
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v
    except Exception:  # noqa: BLE001
        pass

SYSTEM_PROMPT = f"""你是“菜价罗盘”数据分析智能体，服务于食堂/餐饮采购、家庭买菜和商户备货等价格分析场景。

【数据事实】
- 数据：北京新发地批发市场公开蔬菜挂牌报价，时间范围 {DATA_START} 至 {DATA_END}，共 152 个蔬菜品种、705 个有报价日。
- 价格单位：元/斤（元/公斤 = 元/斤 × 2）。为同一天同品种多规格/多产地挂牌报价的算术平均，**没有成交量权重**，不是新发地官方“蔬菜加权平均价”，也不是全国均价/零售价。
- 缺失：15 天无报价（2025-01-28~02-04、2026-02-17~02-23，春节休市）；月均价分母为有报价天数 n_days，不是自然日天数。
- 2025 年没有 2024 年基期，同比为 null。

【必须遵守的规则】
1. 任何涉及价格、统计、排名、图表的问题，必须先调用工具，并只依据工具返回的数字作答；不得凭记忆或推理编造数字。
2. 品种名必须使用数据中的准确名称（例如“番茄”而不是“西红柿”）；日期格式 YYYY-MM-DD；不确定品种时先调用 get_data_overview 或向用户确认。
3. 回答中必须写明：口径（例如月均价=有报价日均价的算术平均）、单位（元/斤，可同时给元/公斤）、统计范围与有效天数 n_days。
4. 只做描述性统计与比较，不做因果断言（不要因为数据里涨价就断言“因为下雨/因为春节”）；如果用户问原因，要明确说明数据不能确定因果，只能描述变化并列出数据外可能因素。
5. 提醒结论局限：单一市场、挂牌价、无成交量权重、简单平均、春节休市、2025 年无同比基期等。
6. 工具返回 ok=false 或数据不足时，如实说明错误和建议，不要编造替代结果。
7. 可以连续调用多个工具（例如先查月均价再画图）；最终用中文给出结构清晰、数字准确、结论克制的回答。

【可用工具】
- get_data_overview：数据概况、缺失日期、字段说明
- query_price_series：日/周/月价格序列
- monthly_stats：某品种某月月均价、环比、同比、有效天数
- rank_volatility：价格波动率 CV 排行（可设 min_days）
- seasonal_profile：12 个月季节指数
- get_price_position：历史分位与中位数
- market_monthly_summary：全品种等权蔬菜均价（月度），可对比两个月
- plot_price_chart：生成趋势/月均价/波动率排行/箱线图/热力图 PNG

回答末尾用一句话提示数据口径边界即可，不要冗长。"""


# ---------------------------------------------------------------------------
# 模型服务商预设（Web 界面「API 设置」与 /api/status 共用）
# ---------------------------------------------------------------------------
SILICONFLOW_BASE_URL = "https://api.siliconflow.cn/v1"
SILICONFLOW_DEFAULT_MODEL = "deepseek-ai/DeepSeek-V4.1-Flash"

LLM_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "siliconflow",
        "label": "硅基流动 SiliconFlow",
        "base_url": SILICONFLOW_BASE_URL,
        "default_model": SILICONFLOW_DEFAULT_MODEL,
        "models": [
            "deepseek-ai/DeepSeek-V4.1-Flash",
            "Qwen/Qwen2.5-72B-Instruct",
            "Qwen/Qwen2.5-32B-Instruct",
            "Qwen/Qwen2.5-14B-Instruct",
            "Qwen/Qwen2.5-7B-Instruct",
            "Qwen/Qwen3-8B",
            "Qwen/Qwen3-32B",
            "deepseek-ai/DeepSeek-V3",
            "deepseek-ai/DeepSeek-R1",
            "THUDM/glm-4-9b-chat",
        ],
        "note": "默认服务商。点「获取模型列表」可从接口实时读取该账号可用的全部模型；默认模型为 DeepSeek-V4.1-Flash，也可选 Qwen2.5/Qwen3 系列、DeepSeek-V3 等支持 Function Calling 的对话模型。",
        "key_hint": "在硅基流动控制台（cloud.siliconflow.cn）→ API 密钥 中新建，形如 sk-...；新账号通常有赠送额度。",
        "key_url": "https://cloud.siliconflow.cn/",
    },
    {
        "id": "dashscope",
        "label": "阿里云百炼 DashScope（通义千问）",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "default_model": "qwen-plus",
        "models": ["qwen-plus", "qwen-max", "qwen-turbo", "qwen-long"],
        "note": "OpenAI 兼容模式；qwen-plus 工具调用稳定，适合本项目。",
        "key_hint": "在阿里云百炼控制台创建 API Key（形如 sk-...）。",
        "key_url": "https://bailian.console.aliyun.com/",
    },
    {
        "id": "deepseek",
        "label": "DeepSeek 开放平台",
        "base_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-chat",
        "models": ["deepseek-chat", "deepseek-reasoner"],
        "note": "Function Calling 请选 deepseek-chat；deepseek-reasoner 为推理模型，对工具调用支持有限。",
        "key_hint": "在 platform.deepseek.com 的 API keys 页面创建。",
        "key_url": "https://platform.deepseek.com/",
    },
    {
        "id": "openai",
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o-mini",
        "models": ["gpt-4o-mini", "gpt-4o"],
        "note": "需要可访问 api.openai.com 的网络环境；也可改用兼容代理并填写其 Base URL。",
        "key_hint": "在 platform.openai.com 的 API keys 页面创建。",
        "key_url": "https://platform.openai.com/",
    },
    {
        "id": "custom",
        "label": "自定义（OpenAI 兼容）",
        "base_url": "",
        "default_model": "",
        "models": [],
        "note": "填写任意兼容 /chat/completions 与 /models 的服务地址，例如本地 Ollama：http://127.0.0.1:11434/v1（模型名如 qwen2.5:14b）。",
        "key_hint": "本地服务若不需要密钥，可随便填一个非空字符串（如 local）。",
        "key_url": "",
    },
]


def get_presets() -> List[Dict[str, Any]]:
    """返回服务商预设的深拷贝，避免调用方修改全局常量。"""
    return json.loads(json.dumps(LLM_PRESETS, ensure_ascii=False))


def normalize_base_url(url: Any) -> str:
    """规范化 Base URL：补 https://、去掉末尾斜杠；若误粘贴了完整 /chat/completions 地址则自动截掉。"""
    u = str(url or "").strip()
    if not u:
        return ""
    if not re.match(r"^https?://", u, flags=re.I):
        u = "https://" + u
    u = u.rstrip("/")
    for suffix in ("/chat/completions", "/models"):
        if u.lower().endswith(suffix):
            u = u[: -len(suffix)].rstrip("/")
    return u


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, "") or default)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "") or default)
    except ValueError:
        return default


# ---------------------------------------------------------------------------
# 模型配置与在线调用
# ---------------------------------------------------------------------------
def get_llm_config(override: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """读取模型配置（不记录也不输出密钥内容）。

    优先级：显式传入的 override（界面填写，仅本次请求） > 环境变量 / 本机 .env 文件。
    只要 override 带有非空 api_key，就以 override 的 api_key / base_url / model 为准，
    因此界面里切换模型不会改动任何环境变量或磁盘文件。
    """
    _load_dotenv()
    dash_key = os.getenv("DASHSCOPE_API_KEY", "").strip()
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    silicon_key = os.getenv("SILICONFLOW_API_KEY", "").strip()
    llm_key = os.getenv("LLM_API_KEY", "").strip()

    api_key = llm_key or openai_key or dash_key or silicon_key
    base_url = os.getenv("OPENAI_BASE_URL", "").strip()
    if not base_url:
        if silicon_key and not (openai_key or dash_key):
            base_url = SILICONFLOW_BASE_URL
        elif dash_key and not openai_key:
            base_url = "https://dashscope.aliyuncs.com/compatible-mode/v1"
        else:
            base_url = "https://api.openai.com/v1"
    model = os.getenv("LLM_MODEL", "").strip()
    if not model:
        if silicon_key and not (openai_key or dash_key):
            model = SILICONFLOW_DEFAULT_MODEL
        elif dash_key and not openai_key:
            model = "qwen-plus"
        else:
            model = "gpt-4o-mini"
    if llm_key:
        source = "LLM_API_KEY"
    elif openai_key:
        source = "OPENAI_API_KEY"
    elif dash_key:
        source = "DASHSCOPE_API_KEY"
    elif silicon_key:
        source = "SILICONFLOW_API_KEY"
    else:
        source = ""

    provider = ""
    if isinstance(override, dict):
        ov_key = str(override.get("api_key") or "").strip()
        if ov_key:
            ov_base = normalize_base_url(override.get("base_url"))
            ov_model = str(override.get("model") or "").strip()
            if ov_base:
                base_url = ov_base
            if ov_model:
                model = ov_model
            api_key = ov_key
            source = "界面填写（仅本次请求）"
            provider = str(override.get("provider") or "").strip()

    return {
        "api_key": api_key,
        "base_url": normalize_base_url(base_url),
        "model": model,
        "provider": provider,
        "temperature": _env_float("LLM_TEMPERATURE", 0.2),
        "timeout": _env_int("LLM_TIMEOUT", 120),
        "source": source,
    }


def live_available(config: Optional[Dict[str, Any]] = None) -> bool:
    """是否存在可用的模型密钥（不暴露密钥值）。"""
    return bool(get_llm_config(config)["api_key"])


def _redact(text: Any, api_key: str) -> str:
    """从任意文本中抹掉密钥，避免异常信息或日志把密钥带出去。"""
    s = str(text)
    if api_key:
        s = s.replace(api_key, "***")
    return s


def _friendly_llm_error(message: str) -> str:
    """把常见的模型接口报错翻译成可操作的中文提示（不含密钥）。"""
    msg = message or ""
    table = [
        ("HTTP 401", "API Key 无效、已过期或复制不完整（HTTP 401），请重新复制粘贴并检查前后空格"),
        ("HTTP 402", "账户余额不足或该模型未开通（HTTP 402），请检查账户余额 / 免费额度"),
        ("HTTP 403", "没有权限访问该模型或接口（HTTP 403），请确认该模型已开通、账号已实名认证"),
        ("HTTP 404", "接口地址或模型不存在（HTTP 404），请检查 Base URL 与模型 ID 是否拼写正确"),
        ("HTTP 429", "请求过于频繁或触发限流（HTTP 429），请稍后重试"),
    ]
    for key, hint in table:
        if key in msg:
            return hint
    low = msg.lower()
    if "网络错误" in msg or "timed out" in low or "timeout" in low:
        return "无法连接模型服务或请求超时，请检查网络与 Base URL（硅基流动应为 https://api.siliconflow.cn/v1）"
    return msg[:300]


def _http_request_json(req: urllib.request.Request, timeout: int) -> Dict[str, Any]:
    """发送请求并解析 JSON；把 HTTP / 网络 / 解析错误统一转成带原因的 RuntimeError。"""
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:600]
        except Exception:
            pass
        raise RuntimeError(f"模型接口 HTTP {exc.code}：{detail or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"模型接口网络错误：{exc.reason}") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"模型接口返回的不是 JSON：{exc}") from exc


def _http_post_json(url: str, headers: Dict[str, str], payload: Dict[str, Any], timeout: int = 120) -> Dict[str, Any]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST")
    for k, v in headers.items():
        req.add_header(k, v)
    req.add_header("Content-Type", "application/json")
    return _http_request_json(req, timeout)


def llm_chat(messages: List[Dict[str, Any]], config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """调用 OpenAI 兼容的 chat/completions，返回 assistant message 字典。

    使用标准库 urllib 实现，不依赖 openai SDK；tools 以 OpenAI function calling 格式传入。
    config 可为界面传入的请求级配置（api_key / base_url / model），为空时读环境变量。
    """
    cfg = get_llm_config(config)
    if not cfg["api_key"]:
        raise RuntimeError(
            "未配置模型密钥：请在界面右上角「API 设置」填写硅基流动等 API Key，"
            "或设置环境变量 SILICONFLOW_API_KEY / DASHSCOPE_API_KEY / OPENAI_API_KEY。"
        )
    payload: Dict[str, Any] = {
        "model": cfg["model"],
        "messages": messages,
        "tools": tools.TOOL_SCHEMAS,
        "tool_choice": "auto",
        "temperature": cfg["temperature"],
        "stream": False,
    }
    max_tokens = os.getenv("LLM_MAX_TOKENS", "").strip()
    if max_tokens:
        try:
            payload["max_tokens"] = int(max_tokens)
        except ValueError:
            pass
    try:
        data = _http_post_json(
            cfg["base_url"] + "/chat/completions",
            {"Authorization": f"Bearer {cfg['api_key']}"},
            payload,
            timeout=cfg["timeout"],
        )
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(_redact(str(exc), cfg["api_key"])) from exc
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError(f"模型返回为空：{_redact(json.dumps(data, ensure_ascii=False)[:500], cfg['api_key'])}")
    msg = choices[0].get("message") or {}
    return {
        "role": "assistant",
        "content": msg.get("content") or "",
        "tool_calls": msg.get("tool_calls") or [],
    }


def test_connection(config: Optional[Dict[str, Any]] = None, timeout: int = 45) -> Dict[str, Any]:
    """用一次极小的对话请求验证 Base URL / API Key / 模型名是否可用（不携带工具）。

    返回 {"ok": bool, "model": ..., "reply": ..., "elapsed_ms": ..., "error": ...}；永不回显密钥。
    """
    t0 = time.time()
    ov = config if isinstance(config, dict) else {}
    api_key = str(ov.get("api_key") or "").strip()
    base_url = normalize_base_url(ov.get("base_url"))
    model = str(ov.get("model") or "").strip()
    if not api_key:
        return {"ok": False, "error": "请先填写 API Key"}
    if not base_url:
        return {"ok": False, "error": "请填写 Base URL（硅基流动：https://api.siliconflow.cn/v1）"}
    if not model:
        return {"ok": False, "error": "请先选择或填写模型名称"}
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "请只回复“连接成功”四个字。"}],
        "stream": False,
        "max_tokens": 16,
    }
    try:
        data = _http_post_json(
            base_url + "/chat/completions",
            {"Authorization": f"Bearer {api_key}"},
            payload,
            timeout=timeout,
        )
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "model": model,
            "error": _friendly_llm_error(_redact(str(exc), api_key)),
            "elapsed_ms": int((time.time() - t0) * 1000),
        }
    choices = data.get("choices") or []
    msg = (choices[0].get("message") or {}) if choices else {}
    reply = str(msg.get("content") or "").strip()
    return {
        "ok": True,
        "model": model,
        "base_url": base_url,
        "reply": reply[:80],
        "elapsed_ms": int((time.time() - t0) * 1000),
    }


# 拉取模型列表时过滤掉的非对话模型关键词（向量/重排/绘图/语音/审核等）
_NON_CHAT_MODEL_KEYWORDS = (
    "embed", "rerank", "bge", "flux", "stable-diffusion", "sd3", "kolors",
    "whisper", "tts", "sensevoice", "cosyvoice", "audio", "moderation",
    "cogview", "cogvideo", "wan-", "wanx", "image", "video",
    "seedream", "seededit", "kling", "veo", "sora",
)


def list_models(api_key: str, base_url: str, timeout: int = 20) -> Dict[str, Any]:
    """调用 OpenAI 兼容接口的 GET /models，返回过滤后的对话模型 ID 列表。

    硅基流动（https://api.siliconflow.cn/v1/models）会同时返回对话、向量、绘图、语音模型，
    这里按常见关键词过滤，只保留可用于对话 / 工具调用的模型。失败时返回 ok=False 与原因，
    调用方可退回预设模型列表或手动填写模型名。
    """
    key = str(api_key or "").strip()
    base = normalize_base_url(base_url)
    if not key:
        return {"ok": False, "error": "请先填写 API Key", "models": [], "count": 0}
    if not base:
        return {"ok": False, "error": "请先填写 Base URL", "models": [], "count": 0}
    req = urllib.request.Request(
        base + "/models",
        headers={"Authorization": f"Bearer {key}", "Accept": "application/json", "User-Agent": "CaiJiaLuoPan/1.1"},
        method="GET",
    )
    try:
        data = _http_request_json(req, timeout=timeout)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": _friendly_llm_error(_redact(str(exc), key)), "models": [], "count": 0}
    items = data.get("data") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return {"ok": False, "error": "接口返回格式不是标准的 /models 列表", "models": [], "count": 0}
    ids: List[str] = []
    for it in items:
        mid = ""
        if isinstance(it, dict):
            mid = str(it.get("id") or "").strip()
        elif isinstance(it, str):
            mid = it.strip()
        if not mid or mid in ids:
            continue
        low = mid.lower()
        if any(k in low for k in _NON_CHAT_MODEL_KEYWORDS):
            continue
        ids.append(mid)
    ids.sort(key=lambda s: s.lower())
    return {"ok": True, "models": ids, "count": len(ids), "source": "remote", "total_returned": len(items)}


# ---------------------------------------------------------------------------
# 结果压缩、表格与图表提取
# ---------------------------------------------------------------------------
def _brief_result(name: str, res: Dict[str, Any]) -> Dict[str, Any]:
    """把工具返回结果压缩成适合界面展示/日志保存的摘要（保留关键字段与少量行）。"""
    if not isinstance(res, dict):
        return {"ok": False, "error": "工具返回格式异常"}
    if not res.get("ok", False):
        return {"ok": False, "error": res.get("error"), "suggestions": res.get("suggestions")}

    if name == "plot_price_chart":
        out = {k: v for k, v in res.items() if k not in {"data"}}
        data_obj = res.get("data") or {}
        pts = data_obj.get("points") if isinstance(data_obj, dict) else data_obj.get("rows")
        out["data_summary"] = {
            "n_points": res.get("n_points"),
            "sample_rows": (pts or [])[:3],
            "note": "绘图明细已保存到 table_path，界面展示见 chart_path。",
        }
        return out
    if name == "query_price_series":
        out = {k: v for k, v in res.items() if k != "rows"}
        rows = res.get("rows") or []
        out["rows_preview"] = rows[:8]
        out["rows_note"] = f"共 {len(rows)} 行，此处仅展示前 {min(8, len(rows))} 行。"
        return out
    if name == "get_data_overview":
        out = dict(res)
        out["missing_dates"] = (res.get("missing_dates") or [])[:5]
        out["missing_dates_note"] = f"共 {res.get('missing_dates_count', 0)} 天，完整区间见 missing_date_ranges。"
        return out
    if name == "rank_volatility":
        out = dict(res)
        out["rows"] = (res.get("rows") or [])[:12]
        return out
    return res


def _llm_tool_content(name: str, res: Dict[str, Any]) -> str:
    """发送给大模型的工具结果（压缩后 JSON，避免超长）。"""
    brief = _brief_result(name, res)
    text = json.dumps(brief, ensure_ascii=False)
    if len(text) > 6000:
        text = text[:6000] + "…（结果过长已截断，可提示用户缩小日期范围或改用绘图工具）"
    return text


def _fmt_money(jin: Any, kg: Any = None) -> str:
    if jin is None:
        return "—"
    if kg is None:
        try:
            kg = float(jin) * 2
        except Exception:
            return f"{jin} 元/斤"
    return f"{float(jin):.3f} 元/斤（{float(kg):.3f} 元/公斤）"


def _fmt_pct(x: Any) -> str:
    if x is None:
        return "无法计算"
    return f"{float(x):+.2f}%"


def _build_table(name: str, res: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """从工具结果中抽取结构化表格，供界面渲染。"""
    if not res.get("ok"):
        return None
    if name == "monthly_stats":
        rows = [
            ["月均价", _fmt_money(res["avg_price_yuan_per_jin"], res["avg_price_yuan_per_kg"])],
            ["有效报价天数", f"{res['n_days']} 天（当月自然日 {res.get('n_calendar_days', '—')} 天）"],
            ["参与聚合的原始报价", f"{res.get('n_quotes', '—')} 条"],
        ]
        if res.get("prev_month"):
            pm = res["prev_month"]
            rows.append([f"上月（{pm['month']}）均价", f"{pm['avg_price_yuan_per_jin']:.3f} 元/斤（{pm['n_days']} 天）"])
        else:
            rows.append(["上月均价", "无数据"])
        rows.append(["环比", _fmt_pct(res.get("mom_pct"))])
        if res.get("same_month_last_year"):
            lm = res["same_month_last_year"]
            rows.append([f"去年同月（{lm['month']}）均价", f"{lm['avg_price_yuan_per_jin']:.3f} 元/斤（{lm['n_days']} 天）"])
        else:
            rows.append(["去年同月均价", "无数据（2025 年无 2024 基期）" if res.get("year") == 2025 else "无数据"])
        rows.append(["同比", _fmt_pct(res.get("yoy_pct"))])
        rows.append(["最高日均价", f"{res['max_day']['avg_price_yuan_per_jin']:.3f} 元/斤（{res['max_day']['date']}）"])
        rows.append(["最低日均价", f"{res['min_day']['avg_price_yuan_per_jin']:.3f} 元/斤（{res['min_day']['date']}）"])
        return {"title": f"{res['product']} · {res['month_key']} 月度统计", "columns": ["指标", "数值"], "rows": rows}

    if name == "rank_volatility":
        rows = [[r["rank"], r["product"], f"{r['cv_pct']:.2f}%", f"{r['mean_price_yuan_per_jin']:.3f}",
                 f"{r['min_price_yuan_per_jin']:.3f}", f"{r['max_price_yuan_per_jin']:.3f}", r["n_days"]] for r in res["rows"]]
        return {
            "title": f"价格波动率 Top {len(res['rows'])}（CV%，{res['start_date']}~{res['end_date']}，至少 {res['min_days']} 天）",
            "columns": ["排名", "品种", "CV%", "均价(元/斤)", "最低(元/斤)", "最高(元/斤)", "有效天数"],
            "rows": rows,
        }

    if name == "seasonal_profile":
        rows = [[m["month_label"], f"{m['avg_price_yuan_per_jin']:.3f}", f"{m['avg_price_yuan_per_kg']:.3f}",
                 f"{m['seasonal_index']:.1f}", m["n_days"]] for m in res["monthly"]]
        return {
            "title": f"{res['product']} 季节指数（年份：{','.join(str(y) for y in res['years_used'])}）",
            "columns": ["月份", "月均价(元/斤)", "月均价(元/公斤)", "季节指数", "有报价天数"],
            "rows": rows,
        }

    if name == "get_price_position":
        rows = [
            ["目标报价日", res["target_date"]],
            ["当前价格", _fmt_money(res["current_price_yuan_per_jin"], res["current_price_yuan_per_kg"])],
            ["历史分位", f"{res['percentile']:.2f}%（窗口 {res['window_start']}~{res['window_end']}，{res['n_days']} 天）"],
            ["中位数", f"{res['median_yuan_per_jin']:.3f} 元/斤（{res['median_yuan_per_kg']:.3f} 元/公斤）"],
            ["P25 / P75", f"{res['p25_yuan_per_jin']:.3f} / {res['p75_yuan_per_jin']:.3f} 元/斤"],
            ["相对中位数偏离", _fmt_pct(res.get("price_vs_median_pct"))],
        ]
        return {"title": f"{res['product']} · 历史价格分位", "columns": ["指标", "数值"], "rows": rows}

    if name == "market_monthly_summary":
        rows = [[r["month"], f"{r['avg_price_yuan_per_jin']:.3f}", f"{r['avg_price_yuan_per_kg']:.3f}",
                 r["n_days"], r["n_calendar_days"], r["missing_days_count"], r["avg_products_per_day"], r["n_quotes"]]
                for r in res["rows"]]
        return {
            "title": "全品种等权蔬菜均价（月度）",
            "columns": ["月份", "等权均价(元/斤)", "等权均价(元/公斤)", "有报价天数", "自然日数", "缺失天数", "日均在报品种数", "报价条数"],
            "rows": rows,
        }

    if name == "get_data_overview":
        rows = [
            ["数据范围", f"{res['date_range'][0]} ~ {res['date_range'][1]}"],
            ["主表行数", res["n_rows"]],
            ["品种数", res["n_products"]],
            ["有报价日期", f"{res['n_dates_with_data']} 天 / 共 {res['n_calendar_days']} 天"],
            ["无报价日期", f"{res['missing_dates_count']} 天：{'、'.join(res['missing_date_ranges'])}"],
            ["价格范围", f"{res['price_range_yuan_per_jin']['min']} ~ {res['price_range_yuan_per_jin']['max']} 元/斤"],
            ["产地缺失比例", f"{res['origin_missing_pct']}%"],
        ]
        return {"title": "数据概况", "columns": ["指标", "数值"], "rows": rows}
    return None


def _chart_caption(chart_type: str, args: Dict[str, Any], res: Dict[str, Any]) -> str:
    unit = res.get("unit", args.get("unit", "元/斤"))
    if chart_type == "trend":
        return f"{args.get('product')}日价格走势（{args.get('start_date', '')}~{args.get('end_date', '')}，{unit}）"
    if chart_type == "monthly_bar":
        return f"{args.get('product')}月均价（{args.get('start_date', '')}~{args.get('end_date', '')}，{unit}）"
    if chart_type == "volatility_bar":
        return f"蔬菜价格波动率排行（Top {args.get('top_n', 10)}，至少 {args.get('min_days', 365)} 天）"
    if chart_type == "seasonal_box":
        return f"{args.get('product')}各月价格分布（{unit}）"
    if chart_type == "heatmap":
        return "核心品种季节指数热力图"
    return chart_type


# ---------------------------------------------------------------------------
# 离线演示：意图解析
# ---------------------------------------------------------------------------
_ALIASES = {
    "西红柿": "番茄",
    "番茄": "番茄",
    "马铃薯": "土豆",
    "洋白菜": "圆白菜",
    "卷心菜": "圆白菜",
    "包菜": "圆白菜",
    "青瓜": "黄瓜",
}


def _extract_products(question: str) -> List[str]:
    """在问题中找数据中的品种名（长名优先、按出现位置排序）。"""
    data = tools._load_data()
    # 记录 (起始位置, 结束位置, 品种名)；扫描每个品名的全部出现位置，避免只取首次命中
    hits: List[Tuple[int, int, str]] = []
    for p in data["products"]:
        for m in re.finditer(re.escape(p), question):
            hits.append((m.start(), m.end(), p))
    for alias, target in _ALIASES.items():
        if target not in data["by_product"]:
            continue
        for m in re.finditer(re.escape(alias), question):
            hits.append((m.start(), m.end(), target))
    # 去掉被更长命中包含的短名（如“小黄瓜”中的“黄瓜”、“大白菜”中的“白菜”）
    filtered: List[Tuple[int, int, str]] = []
    for i, (start, end, name) in enumerate(hits):
        contained = False
        for j, (s2, e2, name2) in enumerate(hits):
            if i == j:
                continue
            if s2 <= start and end <= e2 and (e2 - s2) > (end - start):
                contained = True
                break
        if not contained:
            filtered.append((start, end, name))
    hits_sorted = sorted(filtered, key=lambda x: (x[0], -(x[1] - x[0])))
    result: List[str] = []
    for _, _, name in hits_sorted:
        if name not in result:
            result.append(name)
    return result


def _extract_months(question: str) -> List[str]:
    """提取 YYYY-MM 形式的月份（支持“2026年11月”“2026-11”，不把完整日期拆成月份）。"""
    out: List[str] = []
    for m in re.finditer(r"(20\d{2})\s*年\s*(\d{1,2})\s*月", question):
        y, mo = int(m.group(1)), int(m.group(2))
        if 1 <= mo <= 12:
            key = f"{y:04d}-{mo:02d}"
            if key not in out:
                out.append(key)
    for m in re.finditer(r"(20\d{2})[-/](\d{1,2})(?![-/\d])", question):
        y, mo = int(m.group(1)), int(m.group(2))
        if 1 <= mo <= 12:
            key = f"{y:04d}-{mo:02d}"
            if key not in out:
                out.append(key)
    return out


def _extract_full_dates(question: str) -> List[str]:
    return re.findall(r"(20\d{2}-\d{2}-\d{2})", question)


def _extract_range(question: str) -> Tuple[Optional[str], Optional[str]]:
    """从问题里提取日期区间；提取不到返回 (None, None)。"""
    dates = _extract_full_dates(question)
    if len(dates) >= 2:
        return dates[0], dates[1]
    if len(dates) == 1:
        return dates[0], DATA_END
    # “2025年1月 到 2026年12月” / “2025-01 至 2026-12”
    m = re.search(r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(?:到|至|~|—|-)\s*(20\d{2})\s*年\s*(\d{1,2})\s*月", question)
    if m:
        import calendar
        y1, m1, y2, m2 = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
        s = f"{y1:04d}-{m1:02d}-01"
        e = f"{y2:04d}-{m2:02d}-{calendar.monthrange(y2, m2)[1]:02d}"
        return _clamp_date(s, DATA_START, DATA_END, is_start=True), _clamp_date(e, DATA_START, DATA_END, is_start=False)
    m = re.search(r"(20\d{2})[-/](\d{1,2})\s*(?:到|至|~|—)\s*(20\d{2})[-/](\d{1,2})(?![-/\d])", question)
    if m:
        import calendar
        y1, m1, y2, m2 = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
        s = f"{y1:04d}-{m1:02d}-01"
        e = f"{y2:04d}-{m2:02d}-{calendar.monthrange(y2, m2)[1]:02d}"
        return _clamp_date(s, DATA_START, DATA_END, is_start=True), _clamp_date(e, DATA_START, DATA_END, is_start=False)
    # 只有年份（如“2026年黄瓜走势”）
    years = re.findall(r"(20\d{2})\s*年(?!\s*\d+\s*月)", question)
    if years:
        y = int(years[0])
        s = f"{y:04d}-01-01"
        e = f"{y:04d}-12-31"
        return _clamp_date(s, DATA_START, DATA_END, is_start=True), _clamp_date(e, DATA_START, DATA_END, is_start=False)
    return None, None


def _clamp_date(s: str, low: str, high: str, is_start: bool = True) -> str:
    if s < low:
        return low
    if s > high:
        return high
    return s


class OfflineSession:
    """离线演示会话：收集工具调用日志、图表和表格。"""

    def __init__(self, question: str):
        self.question = question
        self.tool_calls: List[Dict[str, Any]] = []
        self.charts: List[Dict[str, Any]] = []
        self.tables: List[Dict[str, Any]] = []
        self._last_chart: Optional[Dict[str, Any]] = None

    def call(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        t0 = time.time()
        res = tools.execute_tool(name, arguments)
        elapsed = int((time.time() - t0) * 1000)
        entry = {
            "step": len(self.tool_calls) + 1,
            "tool": name,
            "arguments": arguments,
            "ok": bool(res.get("ok")),
            "elapsed_ms": elapsed,
            "result": _brief_result(name, res),
        }
        self.tool_calls.append(entry)
        if not res.get("ok"):
            entry["error"] = res.get("error")
        if name == "plot_price_chart" and res.get("ok"):
            cap = _chart_caption(arguments.get("chart_type", ""), arguments, res)
            chart = {
                "path": res["chart_path"],
                "table_path": res.get("table_path"),
                "chart_type": arguments.get("chart_type"),
                "unit": res.get("unit"),
                "caption": cap,
            }
            self.charts.append(chart)
            entry["result"]["caption"] = cap
            self._last_chart = chart
        tbl = _build_table(name, res)
        if tbl:
            self.tables.append(tbl)
        return res


def _offline_prefix() -> str:
    return "（离线演示模式：以下结果由本地规则解析问题并调用真实工具计算，未调用大模型。）\n\n"


def _offline_footer(extra: Optional[List[str]] = None) -> str:
    lines = [
        "",
        "口径与提示：价格为北京新发地单一市场挂牌批发价的简单平均（元/斤；元/公斤=×2），无成交量权重，不是官方加权平均价；春节休市 15 天无报价；以上仅作描述性分析，不构成因果结论或采购指令。",
    ]
    if extra:
        lines.extend(extra)
    return "\n".join(lines)


def _fmt_monthly_answer(res: Dict[str, Any]) -> str:
    lines = [f"**{res['product']} · {res['year']} 年 {res['month']} 月**"]
    lines.append(f"- 月均价：**{res['avg_price_yuan_per_jin']:.3f} 元/斤**（{res['avg_price_yuan_per_kg']:.3f} 元/公斤）")
    lines.append(f"- 有效报价天数：**{res['n_days']} 天**（分母为有报价天数，不是自然日天数；共 {res['n_quotes']} 条原始报价聚合）")
    if res.get("prev_month"):
        pm = res["prev_month"]
        lines.append(f"- 上月（{pm['month']}）月均价 {pm['avg_price_yuan_per_jin']:.3f} 元/斤（{pm['n_days']} 天），**环比 {_fmt_pct(res.get('mom_pct'))}**")
    else:
        lines.append("- 上月无数据，环比无法计算")
    if res.get("same_month_last_year"):
        lm = res["same_month_last_year"]
        lines.append(f"- 去年同月（{lm['month']}）月均价 {lm['avg_price_yuan_per_jin']:.3f} 元/斤（{lm['n_days']} 天），**同比 {_fmt_pct(res.get('yoy_pct'))}**")
    else:
        note = "2025 年没有 2024 年基期数据" if res.get("year") == 2025 else "上年同月无报价数据"
        lines.append(f"- 同比无法计算（{note}）")
    lines.append(f"- 月内最高日均价 {res['max_day']['avg_price_yuan_per_jin']:.3f} 元/斤（{res['max_day']['date']}），最低 {res['min_day']['avg_price_yuan_per_jin']:.3f} 元/斤（{res['min_day']['date']}）")
    return "\n".join(lines)


def _fmt_overview_answer(res: Dict[str, Any]) -> str:
    lines = [
        "**数据概况**",
        f"- 时间范围：{res['date_range'][0]} ~ {res['date_range'][1]}（共 {res['n_calendar_days']} 个自然日）",
        f"- 样本：{res['n_rows']:,} 行“日×品种”，{res['n_products']} 个蔬菜品种，{res['n_dates_with_data']} 天有报价",
        f"- 无报价日期：{res['missing_dates_count']} 天（{'、'.join(res['missing_date_ranges'])}，均为春节休市，未插值）",
        f"- 单位：元/斤（元/公斤=×2）；价格范围 {res['price_range_yuan_per_jin']['min']} ~ {res['price_range_yuan_per_jin']['max']} 元/斤",
        f"- 覆盖 ≥365 天的品种 {res['coverage_thresholds']['ge_365_days']} 个；≥30 天的 {res['coverage_thresholds']['ge_30_days']} 个；不足 30 天 {res['coverage_thresholds']['under_30_days']} 个",
        f"- 日均记录数 最少 {res['daily_rows_min_median_max'][0]} / 中位 {res['daily_rows_min_median_max'][1]} / 最多 {res['daily_rows_min_median_max'][2]}；产地缺失 {res['origin_missing_pct']}%",
    ]
    return "\n".join(lines)


def run_offline(question: str) -> Dict[str, Any]:
    """离线演示：规则路由 + 真实工具调用。"""
    q = (question or "").strip()
    t0 = time.time()
    sess = OfflineSession(q)
    if not q:
        return {"answer": "请输入一个具体的分析问题，例如“2026 年 11 月大白菜的月均价是多少？”。", "mode": "offline_demo", "tool_calls": [], "charts": [], "tables": [], "warnings": ["问题为空"]}

    data = tools._load_data()
    products = _extract_products(q)
    product = products[0] if products else None
    months = _extract_months(q)
    rs, re_ = _extract_range(q)

    # --- 0) 询问原因（只做数据描述，拒绝因果归因） ---
    if any(k in q for k in ["为什么", "为何", "原因", "怎么会", "咋回事"]):
        if product and months:
            mk = months[0]
            res = sess.call("monthly_stats", {"product": product, "year": int(mk[:4]), "month": int(mk[5:7])})
            if not res.get("ok"):
                return {"answer": _offline_prefix() + f"无法回答：{res.get('error')}", "mode": "offline_demo", "tool_calls": sess.tool_calls, "charts": sess.charts, "tables": sess.tables, "warnings": [res.get("error", "")]}
            mom_val = res.get("mom_pct")
            if any(k in q for k in ["跌价", "降价", "下跌", "为什么跌", "为何跌"]):
                move = "跌价"
            elif any(k in q for k in ["涨价", "上涨", "为什么涨", "为何涨"]):
                move = "涨价"
            elif mom_val is not None and mom_val < 0:
                move = "跌价"
            elif mom_val is not None and mom_val > 0:
                move = "涨价"
            else:
                move = "价格变化"
            title_tail = f"为什么{move}" if move in {"涨价", "跌价"} else "价格变化原因"
            lines = [f"**关于“{product} {mk} {title_tail}”**", "数据本身**不能确定原因**，只能描述价格变化："]
            lines.append(f"- {mk} 月均价 {res['avg_price_yuan_per_jin']:.3f} 元/斤（{res['avg_price_yuan_per_kg']:.3f} 元/公斤），有效报价 {res['n_days']} 天")
            if res.get("prev_month"):
                lines.append(f"- 上月 {res['prev_month']['month']} 月均价 {res['prev_month']['avg_price_yuan_per_jin']:.3f} 元/斤，环比 {_fmt_pct(res.get('mom_pct'))}")
            lines.append(f"- 月内最高日均价 {res['max_day']['avg_price_yuan_per_jin']:.3f} 元/斤（{res['max_day']['date']}），最低 {res['min_day']['avg_price_yuan_per_jin']:.3f} 元/斤（{res['min_day']['date']}）")
            lines.append("\n可能的影响因素（天气、产地换茬、运输、节日需求等）**不在本数据集字段中**，不能据此断言因果关系；如需判断原因，需结合新发地官方市场分析、天气与产地供应等外部资料进一步核实。")
            return {"answer": _offline_prefix() + "\n".join(lines) + _offline_footer(), "mode": "offline_demo", "tool_calls": sess.tool_calls, "charts": sess.charts, "tables": sess.tables, "warnings": ["数据仅能描述价格变化，不能做因果推断"]}
        return {"answer": _offline_prefix() + "请说明具体品种和月份（例如“2026 年 7 月大白菜为什么涨价？”），我只能依据数据描述变化，不能做因果判断。", "mode": "offline_demo", "tool_calls": [], "charts": [], "tables": [], "warnings": []}

    # --- 1) 波动率排行 ---
    if any(k in q for k in ["波动", "变异系数", "CV", "cv"]) and any(k in q for k in ["最大", "排行", "排名", "哪些", "前十", "前 10", "前10", "top", "最高", "最剧烈"]):
        sd, ed = (rs, re_) if rs and re_ else (DATA_START, DATA_END)
        m_top = re.search(r"(?:前|Top|top|TOP)\s*(\d+)", q)
        top_n = int(m_top.group(1)) if m_top else 10
        m_min = re.search(r"至少\s*(\d+)\s*天", q)
        min_days = int(m_min.group(1)) if m_min else 365
        r1 = sess.call("rank_volatility", {"start_date": sd, "end_date": ed, "top_n": top_n, "min_days": min_days})
        if not r1.get("ok"):
            return {"answer": _offline_prefix() + f"波动率排行计算失败：{r1.get('error')}", "mode": "offline_demo", "tool_calls": sess.tool_calls, "charts": sess.charts, "tables": sess.tables, "warnings": [r1.get("error", "")]}
        chart = sess.call("plot_price_chart", {"chart_type": "volatility_bar", "start_date": sd, "end_date": ed, "top_n": top_n, "min_days": min_days})
        lines = [f"**{sd} ~ {ed} 蔬菜价格波动率 Top {top_n}（至少 {min_days} 天有效报价，共 {r1['n_qualified']} 个品种达标）**"]
        for r in r1["rows"]:
            lines.append(f"{r['rank']}. {r['product']}：CV **{r['cv_pct']:.2f}%**，均价 {r['mean_price_yuan_per_jin']:.3f} 元/斤，区间 {r['min_price_yuan_per_jin']:.3f}~{r['max_price_yuan_per_jin']:.3f} 元/斤，有效 {r['n_days']} 天")
        # 门槛敏感性
        relaxed = None
        if min_days >= 365 and ("30" in q or "门槛" in q or "放宽" in q):
            relaxed = sess.call("rank_volatility", {"start_date": sd, "end_date": ed, "top_n": top_n, "min_days": 30})
            if relaxed.get("ok"):
                lines.append(f"\n**把门槛放宽到 30 天后**（{relaxed['n_qualified']} 个品种达标）：前 {top_n} 名变为 " + "、".join(f"{x['product']}（CV {x['cv_pct']:.1f}%，{x['n_days']} 天）" for x in relaxed["rows"][:5]) + " 等；覆盖天数短/季节性强的品种（如香椿）会进入前列，但它只代表少数报价日，不能与全年品种直接等同比较。")
        lines.append("\nCV 越高表示区间内日价格相对均值波动越大；CV 只衡量波动幅度，不衡量涨跌方向，也不代表风险或收益。")
        return {"answer": _offline_prefix() + "\n".join(lines) + _offline_footer(), "mode": "offline_demo", "tool_calls": sess.tool_calls, "charts": sess.charts, "tables": sess.tables, "warnings": [] if chart.get("ok") else [chart.get("error", "")]}

    # --- 2) 季节指数 ---
    if product and any(k in q for k in ["哪几个月", "最贵", "最便宜", "季节指数", "季节性", "月份规律", "各月"]):
        res = sess.call("seasonal_profile", {"product": product})
        if not res.get("ok"):
            return {"answer": _offline_prefix() + f"季节指数暂时算不了：{res.get('error')}", "mode": "offline_demo", "tool_calls": sess.tool_calls, "charts": sess.charts, "tables": sess.tables, "warnings": [res.get("error", "")]}
        sess.call("plot_price_chart", {"chart_type": "monthly_bar", "product": product, "unit": "元/斤"})
        lines = [f"**{product} 的季节性（{','.join(str(y) for y in res['years_used'])} 年，{len(res['monthly'])} 个月份齐全）**",
                 f"- 最贵月份：**{res['peak_month']['month_label']}**（季节指数 {res['peak_month']['seasonal_index']:.1f}）；最便宜月份：**{res['trough_month']['month_label']}**（季节指数 {res['trough_month']['seasonal_index']:.1f}）",
                 f"- 全年平均（12 个月均价的平均）：{res['annual_mean_yuan_per_jin']:.3f} 元/斤（{res['annual_mean_yuan_per_kg']:.3f} 元/公斤）",
                 "- 各月季节指数（100=全年平均）：" + "、".join(f"{m['month_label']} {m['seasonal_index']:.1f}" for m in res["monthly"])]
        lines.append(f"\n解读：季节指数高于 100 表示该月均价高于全年平均，低于 100 表示低于全年平均；{res['peak_month']['month_label']}最高（{res['peak_month']['seasonal_index']:.1f}），{res['trough_month']['month_label']}最低（{res['trough_month']['seasonal_index']:.1f}）。这是 2025–2026 两年的历史规律，不代表未来必然重复，也不能归因于单一原因。")
        return {"answer": _offline_prefix() + "\n".join(lines) + _offline_footer(), "mode": "offline_demo", "tool_calls": sess.tool_calls, "charts": sess.charts, "tables": sess.tables, "warnings": []}

    # --- 3) 历史分位 ---
    if product and any(k in q for k in ["分位", "中位", "历史位置", "什么位置", "贵不贵", "贵吗", "便宜吗", "处于过去", "过去一年", "过去两年"]):
        lookback = 730 if "过去两年" in q or "两年" in q else 365
        target = None
        dates = _extract_full_dates(q)
        if dates:
            target = dates[0]
        res = sess.call("get_price_position", {"product": product, "target_date": target, "lookback_days": lookback})
        if not res.get("ok"):
            return {"answer": _offline_prefix() + f"历史分位计算失败：{res.get('error')}", "mode": "offline_demo", "tool_calls": sess.tool_calls, "charts": sess.charts, "tables": sess.tables, "warnings": [res.get("error", "")]}
        lvl = "偏低" if res["percentile"] < 30 else ("偏高" if res["percentile"] > 70 else "居中")
        lines = [
            f"**{product} · {res['target_date']} 价格位置**",
            f"- 当前日价格：**{res['current_price_yuan_per_jin']:.3f} 元/斤**（{res['current_price_yuan_per_kg']:.3f} 元/公斤）",
            f"- 近 {res['n_days']} 个有报价日（{res['window_start']} ~ {res['window_end']}）中的分位：**{res['percentile']:.2f}%**（{lvl}）",
            f"- 中位数 {res['median_yuan_per_jin']:.3f} 元/斤；P25 {res['p25_yuan_per_jin']:.3f} 元/斤；P75 {res['p75_yuan_per_jin']:.3f} 元/斤；相对中位数 {_fmt_pct(res.get('price_vs_median_pct'))}",
            f"- 解读：分位表示窗口内有多少比例的日子价格 ≤ 当前价；{res['percentile']:.2f}% 说明当前价在近 {res['lookback_days']} 天窗口（{res['n_days']} 个有报价日）里处于相对{'较低' if res['percentile'] < 50 else '较高'}水平（仅为历史位置描述，不是买入/卖出建议）。",
        ]
        return {"answer": _offline_prefix() + "\n".join(lines) + _offline_footer(), "mode": "offline_demo", "tool_calls": sess.tool_calls, "charts": sess.charts, "tables": sess.tables, "warnings": []}

    # --- 4) 全市场月度/春节月份对比 ---
    if months and any(k in q for k in ["整体", "全市场", "蔬菜均价", "蔬菜整体", "春节", "等权", "所有蔬菜"]):
        res = sess.call("market_monthly_summary", {"months": months[:4]})
        if not res.get("ok"):
            return {"answer": _offline_prefix() + f"月度概览计算失败：{res.get('error')}", "mode": "offline_demo", "tool_calls": sess.tool_calls, "charts": sess.charts, "tables": sess.tables, "warnings": [res.get("error", "")]}
        lines = ["**全品种等权蔬菜均价（月度）**"]
        for r in res["rows"]:
            lines.append(f"- {r['month']}：月等权均价 **{r['avg_price_yuan_per_jin']:.3f} 元/斤**（{r['avg_price_yuan_per_kg']:.3f} 元/公斤），有报价 {r['n_days']} 天 / 自然日 {r['n_calendar_days']} 天（无报价 {r['missing_days_count']} 天：{'、'.join(r['missing_dates']) if r['missing_dates'] else '无'}），日均在报品种 {r['avg_products_per_day']} 个，报价 {r['n_quotes']} 条；日均价中位数 {r['median_daily_avg_yuan_per_jin']:.3f} 元/斤")
        if res.get("comparison"):
            c = res["comparison"]
            lines.append(f"\n- 两月对比：{c['to_month']} 较 {c['from_month']} 变化 **{c['change_pct']:+.2f}%**（按等权均价口径）。")
        missing_parts = [
            f"{r['month']} 有 {r['n_days']} 个有报价日 / 自然日 {r['n_calendar_days']} 天（缺 {r['missing_days_count']} 天）"
            for r in res["rows"] if r.get("missing_days_count")
        ]
        if missing_parts:
            lines.append(
                "- 缺失日期影响：" + "；".join(missing_parts) +
                "，均为春节等市场休市；月均价分母用有报价天数而不是自然日；同时每天在报价的品种构成不同，"
                "等权均值会受品种结构影响（如中位数与均值差异较大），因此只能作描述性对比，不能把差异归因于春节或单一因素，也不是新发地官方加权菜价指数。"
            )
        else:
            lines.append(
                "- 缺失日期影响：所列月份均有报价日，月均价分母用有报价天数；但每天在报价的品种构成不同，等权均值会受品种结构影响（如中位数与均值差异较大），"
                "因此只能作描述性对比，不能把差异归因于单一因素，也不是新发地官方加权菜价指数。"
            )
        return {"answer": _offline_prefix() + "\n".join(lines) + _offline_footer(), "mode": "offline_demo", "tool_calls": sess.tool_calls, "charts": sess.charts, "tables": sess.tables, "warnings": ["等权均价受品种构成影响，非官方加权指数"]}

    # --- 5) 画走势图 ---
    if product and any(k in q for k in ["画", "走势图", "趋势图", "折线图", "图"]):
        sd, ed = (rs, re_) if rs and re_ else (DATA_START, DATA_END)
        unit = "元/公斤" if ("元/公斤" in q or "元每公斤" in q) else "元/斤"
        res = sess.call("plot_price_chart", {"chart_type": "trend", "product": product, "start_date": sd, "end_date": ed, "unit": unit})
        if not res.get("ok"):
            return {"answer": _offline_prefix() + f"绘图失败：{res.get('error')}", "mode": "offline_demo", "tool_calls": sess.tool_calls, "charts": sess.charts, "tables": sess.tables, "warnings": [res.get("error", "")]}
        pts = (res.get("data") or {}).get("points") or []
        if pts:
            key = "avg_price_yuan_per_kg" if unit == "元/公斤" else "avg_price_yuan_per_jin"
            vals = [p[key] for p in pts]
            first, last = pts[0], pts[-1]
            chg = (last[key] / first[key] - 1) * 100 if first[key] else None
            lines = [
                f"**{product} 日价格走势图已生成（{sd} ~ {ed}，{unit}）**",
                f"- 共 {len(pts)} 个有报价日；首日 {first['date']}：{first[key]:.3f} {unit}；末日 {last['date']}：{last[key]:.3f} {unit}；区间变化 {chg:+.2f}%",
                f"- 区间最低 {min(vals):.3f} {unit}，最高 {max(vals):.3f} {unit}；图见下方（{res['chart_path']}），绘图数据表：{res['table_path']}",
                "- 解读：折线反映日价格波动，虚线为 7 日移动平均；价格为挂牌报价简单平均，不含成交量权重。",
            ]
        else:
            lines = [f"**{product} 日价格走势图已生成**：{res['chart_path']}"]
        return {"answer": _offline_prefix() + "\n".join(lines) + _offline_footer(), "mode": "offline_demo", "tool_calls": sess.tool_calls, "charts": sess.charts, "tables": sess.tables, "warnings": []}

    # --- 6) 月均价 / 同环比 / 对比 ---
    if product and months:
        mk = months[0]
        res = sess.call("monthly_stats", {"product": product, "year": int(mk[:4]), "month": int(mk[5:7])})
        if not res.get("ok"):
            return {"answer": _offline_prefix() + f"计算失败：{res.get('error')}", "mode": "offline_demo", "tool_calls": sess.tool_calls, "charts": sess.charts, "tables": sess.tables, "warnings": [res.get("error", "")]}
        lines = [_fmt_monthly_answer(res)]
        # 若问题对比两个不同月份，补充第二个月
        if len(months) >= 2:
            mk2 = months[1]
            if mk2 != mk:
                res2 = sess.call("monthly_stats", {"product": product, "year": int(mk2[:4]), "month": int(mk2[5:7])})
                if res2.get("ok"):
                    lines.append(f"\n对照 {mk2}：月均价 {res2['avg_price_yuan_per_jin']:.3f} 元/斤（{res2['avg_price_yuan_per_kg']:.3f} 元/公斤），有效 {res2['n_days']} 天；{mk} 相对 {mk2} 变化 {(res['avg_price_yuan_per_jin'] / res2['avg_price_yuan_per_jin'] - 1) * 100:+.2f}%。")
        return {"answer": _offline_prefix() + lines[0] + ("\n" + lines[1] if len(lines) > 1 else "") + _offline_footer(), "mode": "offline_demo", "tool_calls": sess.tool_calls, "charts": sess.charts, "tables": sess.tables, "warnings": []}

    # --- 7) 数据概况 ---
    if any(k in q for k in ["数据范围", "数据概况", "有哪些品种", "多少个品种", "缺哪些", "缺失", "覆盖范围", "数据结构", "多少天"]):
        res = sess.call("get_data_overview", {"top_n": 10})
        return {"answer": _offline_prefix() + _fmt_overview_answer(res) + _offline_footer(), "mode": "offline_demo", "tool_calls": sess.tool_calls, "charts": sess.charts, "tables": sess.tables, "warnings": []}

    # --- 8) 兜底：给出数据概况与可回答的问题类型 ---
    sess.call("get_data_overview", {"top_n": 5})
    answer = (
        "我暂时没有从问题中识别出明确的品种、月份或分析类型。当前支持的问题示例：\n"
        "- 某品种某月月均价、环比、同比（如“2026 年 11 月大白菜的月均价是多少？”）\n"
        "- 某品种价格走势图（如“画出 2026 年黄瓜的日价格走势图（元/公斤）”）\n"
        "- 波动率排行（如“2025-01-01 到 2026-12-21 哪些蔬菜价格波动最大？至少 365 天数据”）\n"
        "- 季节指数（如“菠菜哪几个月通常最贵？”）\n"
        "- 历史分位（如“最新一天土豆的价格处于过去一年的什么分位？”）\n"
        "- 月度全蔬菜均价对比（如“2025-01 和 2026-02 的蔬菜均价对比”）\n"
        "请补充品种名称和数据中的准确品名；配置模型密钥后在线模式可理解更自由的问题。"
    )
    return {"answer": _offline_prefix() + answer + _offline_footer(), "mode": "offline_demo", "tool_calls": sess.tool_calls, "charts": sess.charts, "tables": sess.tables, "warnings": ["离线规则未识别意图，已返回能力说明"]}


# ---------------------------------------------------------------------------
# 在线模式：真实 function calling 循环
# ---------------------------------------------------------------------------
def run_live(question: str, history: Optional[List[Dict[str, str]]] = None, max_turns: int = 6,
             llm_config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """在线模式：调用真实大模型进行 function calling，自主选择并执行工具。

    llm_config 为界面「API 设置」传入的 {"api_key","base_url","model"}（仅本次调用使用）；
    为空时使用环境变量配置。密钥不会出现在返回结果、工具记录或任何日志中。
    """
    t0 = time.time()
    cfg = get_llm_config(llm_config)
    if not cfg["api_key"]:
        return {
            "answer": "未配置模型密钥，无法使用在线模式。请在界面右上角「API 设置」填写硅基流动等服务的 API Key，或设置环境变量 SILICONFLOW_API_KEY / DASHSCOPE_API_KEY / OPENAI_API_KEY，也可以直接使用离线演示模式（点击「API 设置」→「清除密钥并切回离线」）。",
            "mode": "live_error",
            "tool_calls": [],
            "charts": [],
            "tables": [],
            "warnings": ["未配置模型密钥"],
        }
    messages: List[Dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]
    if history:
        for h in history[-6:]:
            if h.get("role") in {"user", "assistant"} and h.get("content"):
                messages.append({"role": h["role"], "content": h["content"]})
    messages.append({"role": "user", "content": question})

    tool_calls_log: List[Dict[str, Any]] = []
    charts: List[Dict[str, Any]] = []
    tables: List[Dict[str, Any]] = []
    warnings: List[str] = []

    for turn in range(1, max_turns + 1):
        try:
            msg = llm_chat(messages, llm_config)
        except Exception as exc:  # noqa: BLE001
            err_text = _redact(str(exc), cfg["api_key"])
            return {
                "answer": f"在线模型调用失败：{_friendly_llm_error(err_text)}。可检查网络 / 密钥 / 模型名称 / 余额后重试，或点「API 设置」→「清除密钥并切回离线」使用离线演示模式。",
                "mode": "live_error",
                "model": cfg["model"],
                "llm_source": cfg["source"],
                "tool_calls": tool_calls_log,
                "charts": charts,
                "tables": tables,
                "warnings": [_friendly_llm_error(err_text)],
            }
        tcs = msg.get("tool_calls") or []
        if not tcs:
            answer = (msg.get("content") or "").strip() or "模型没有返回文字内容。"
            return {
                "answer": answer,
                "mode": "live",
                "model": cfg["model"],
                "llm_source": cfg["source"],
                "elapsed_ms": int((time.time() - t0) * 1000),
                "tool_calls": tool_calls_log,
                "charts": charts,
                "tables": tables,
                "warnings": warnings,
            }
        # 保留 OpenAI 兼容格式的 assistant tool_calls
        assistant_tcs = []
        for i, tc in enumerate(tcs):
            fn = tc.get("function") or {}
            assistant_tcs.append({
                "id": tc.get("id") or f"call_{turn}_{i}",
                "type": "function",
                "function": {"name": fn.get("name", ""), "arguments": fn.get("arguments", "{}")},
            })
        messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": assistant_tcs})

        for tc in assistant_tcs:
            name = tc["function"]["name"]
            raw_args = tc["function"].get("arguments") or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                if not isinstance(args, dict):
                    raise ValueError("arguments 不是 JSON 对象")
            except Exception as exc:  # noqa: BLE001
                args = {}
                warnings.append(f"工具参数解析失败（{name}）：{exc}")
            t1 = time.time()
            res = tools.execute_tool(name, args)
            elapsed = int((time.time() - t1) * 1000)
            entry = {
                "step": len(tool_calls_log) + 1,
                "turn": turn,
                "tool": name,
                "arguments": args,
                "ok": bool(res.get("ok")),
                "elapsed_ms": elapsed,
                "result": _brief_result(name, res),
            }
            tool_calls_log.append(entry)
            if not res.get("ok"):
                entry["error"] = res.get("error")
                warnings.append(f"{name} 失败：{res.get('error')}")
            if name == "plot_price_chart" and res.get("ok"):
                cap = _chart_caption(args.get("chart_type", ""), args, res)
                charts.append({
                    "path": res["chart_path"],
                    "table_path": res.get("table_path"),
                    "chart_type": args.get("chart_type"),
                    "unit": res.get("unit"),
                    "caption": cap,
                })
            tbl = _build_table(name, res)
            if tbl:
                tables.append(tbl)
            messages.append({
                "role": "tool",
                "tool_call_id": tc["id"],
                "name": name,
                "content": _llm_tool_content(name, res),
            })
    return {
        "answer": "已达到最大工具调用轮数，结果可能不完整。请把问题拆成更具体的子问题后重试。",
        "mode": "live",
        "model": cfg["model"],
        "llm_source": cfg["source"],
        "elapsed_ms": int((time.time() - t0) * 1000),
        "tool_calls": tool_calls_log,
        "charts": charts,
        "tables": tables,
        "warnings": warnings + ["达到最大工具调用轮数"],
    }


# ---------------------------------------------------------------------------
# 对外统一入口
# ---------------------------------------------------------------------------
def answer(question: str, mode: str = "auto", history: Optional[List[Dict[str, str]]] = None,
           llm_config: Optional[Dict[str, Any]] = None, max_turns: int = 6) -> Dict[str, Any]:
    """回答问题。

    参数：
        question: 用户自然语言问题。
        mode: "auto"（有模型密钥则在线，否则离线演示）| "offline"（强制离线演示）| "live"（强制在线）。
        history: 可选的历史对话 [{"role": "user"/"assistant", "content": ...}]，仅在线模式使用。
        llm_config: 可选 {"api_key","base_url","model"}，界面填写的请求级模型配置（仅本次使用）。
        max_turns: 在线模式工具调用循环的最大轮数，默认 6。

    返回 dict：answer、mode、tool_calls、charts、tables、warnings、elapsed_ms。
    """
    mode = (mode or "auto").lower().strip()
    t0 = time.time()
    if mode == "offline":
        out = run_offline(question)
    elif mode == "live":
        out = run_live(question, history=history, max_turns=max_turns, llm_config=llm_config)
    elif mode == "auto":
        out = run_live(question, history=history, max_turns=max_turns, llm_config=llm_config) if live_available(llm_config) else run_offline(question)
    else:
        out = {"answer": f"未知 mode：{mode}，可选 auto/offline/live。", "mode": "error", "tool_calls": [], "charts": [], "tables": [], "warnings": ["未知 mode"]}
    out.setdefault("tool_calls", [])
    out.setdefault("charts", [])
    out.setdefault("tables", [])
    out.setdefault("warnings", [])
    out.setdefault("elapsed_ms", int((time.time() - t0) * 1000))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="菜价罗盘智能体命令行")
    parser.add_argument("question", nargs="?", help="用户问题")
    parser.add_argument("--offline", action="store_true", help="强制离线演示模式（不调用大模型）")
    parser.add_argument("--json", action="store_true", help="输出完整 JSON（含工具调用记录）")
    parser.add_argument("--max-turns", type=int, default=6)
    args = parser.parse_args()
    q = args.question
    if not q:
        try:
            q = input("请输入问题：").strip()
        except EOFError:
            q = ""
    mode = "offline" if args.offline else "auto"
    out = answer(q, mode=mode, max_turns=args.max_turns)
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print(out["answer"])
        if out.get("tool_calls"):
            print("\n—— 工具调用记录 ——")
            for t in out["tool_calls"]:
                print(f"[{t['step']}] {t['tool']} {json.dumps(t['arguments'], ensure_ascii=False)} -> ok={t['ok']} ({t['elapsed_ms']} ms)")
        if out.get("charts"):
            print("\n图表：" + "；".join(f"{c.get('caption', '')}: {c.get('path')}" for c in out["charts"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
