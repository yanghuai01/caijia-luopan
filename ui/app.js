(function () {
  "use strict";

  // 界面脚本版本标记：确认浏览器实际加载的是带「API 设置」的新版脚本。
  // 旧缓存 / 旧文件里没有这一行，index.html 里的看门狗会据此在页面顶部给出提示。
  window.__CJLPUI__ = "1.1";
  (function () {
    var bootWarn = document.getElementById("ui-boot-warning");
    if (bootWarn) bootWarn.remove();
  })();

  const chat = document.getElementById("chat");
  const welcome = document.getElementById("welcome");
  const composer = document.getElementById("composer");
  const questionEl = document.getElementById("question");
  const sendBtn = document.getElementById("send-btn");
  const samplesEl = document.getElementById("samples");
  const modeBadge = document.getElementById("mode-badge");
  const modeText = document.getElementById("mode-text");
  const modeHint = document.getElementById("mode-hint");
  const openSettingsBtn = document.getElementById("open-settings");
  const keyDot = document.getElementById("key-dot");
  const settingsBackdrop = document.getElementById("settings-backdrop");
  const settingsCloseBtn = document.getElementById("settings-close");
  const providerSelect = document.getElementById("provider-select");
  const providerNote = document.getElementById("provider-note");
  const baseUrlInput = document.getElementById("base-url");
  const apiKeyInput = document.getElementById("api-key");
  const keyTip = document.getElementById("key-tip");
  const toggleKeyBtn = document.getElementById("toggle-key");
  const modelSelect = document.getElementById("model-select");
  const modelCustom = document.getElementById("model-custom");
  const modelTip = document.getElementById("model-tip");
  const fetchModelsBtn = document.getElementById("fetch-models");
  const settingsStatus = document.getElementById("settings-status");
  const testConnBtn = document.getElementById("test-conn");
  const applySettingsBtn = document.getElementById("apply-settings");
  const clearKeyBtn = document.getElementById("clear-key");
  const offlineModeEl = document.getElementById("offline-mode");

  const FALLBACK_SAMPLES = [
    "2026 年 11 月大白菜的月均价是多少？环比、同比各是多少？有多少天有报价？",
    "2025-01-01 到 2026-12-21 哪些蔬菜价格波动最大？给出前 10 名（至少 365 天数据）并画图；再说明把门槛放宽到 30 天会有什么变化。",
    "菠菜哪几个月通常最贵？用季节指数说明。",
    "最新一天土豆的价格处于过去一年的什么分位？中位数是多少？",
    "画出 2026 年黄瓜的日价格走势图（元/公斤）。",
    "2025 年和 2026 年春节所在月份（2025-01、2026-02）的蔬菜均价对比，并说明缺失日期的影响。"
  ];

  let busy = false;
  let chatInner = null;

  // ---- 模型与 API 设置状态（密钥只保存在页面内存中：不使用 localStorage/sessionStorage，刷新即清除）----
  const llmState = { enabled: false, apiKey: "", baseUrl: "", model: "", provider: "" };
  let presets = [];
  let backendStale = false; // 连到旧版后台服务（如旧启动窗口未关闭、端口被占用）时为 true
  const envInfo = { configured: false, model: null };

  // ---- 错误可见化：脚本异常时在页面顶部显示醒目提示，避免“点了没反应”却看不到原因 ----
  let uiErrorBanner = null;
  function showUiError(text) {
    if (!uiErrorBanner) {
      uiErrorBanner = document.createElement("div");
      uiErrorBanner.className = "ui-error-banner";
      uiErrorBanner.setAttribute("role", "alert");
      uiErrorBanner.title = "点击关闭";
      uiErrorBanner.addEventListener("click", () => uiErrorBanner.remove());
      document.body.appendChild(uiErrorBanner);
    }
    if (!uiErrorBanner.textContent) {
      uiErrorBanner.textContent = text;
    }
  }
  window.addEventListener("error", (ev) => {
    const msg = (ev && (ev.message || (ev.error && ev.error.message))) || "未知脚本错误";
    showUiError("界面脚本出错：" + msg + "。请先刷新页面；若仍报错，请关闭所有启动窗口后重新双击 启动.bat。");
  });
  window.addEventListener("unhandledrejection", (ev) => {
    const r = ev && ev.reason;
    const msg = (r && (r.message || String(r))) || "未知异步错误";
    showUiError("界面脚本出错：" + msg + "。请刷新页面重试。");
  });

  // Lightbox
  const lightbox = document.createElement("div");
  lightbox.className = "lightbox";
  lightbox.innerHTML = '<img alt="图表放大预览" />';
  document.body.appendChild(lightbox);
  lightbox.addEventListener("click", () => lightbox.classList.remove("open"));
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") lightbox.classList.remove("open");
  });

  function openLightbox(src) {
    lightbox.querySelector("img").src = src;
    lightbox.classList.add("open");
  }

  function escapeHtml(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function inlineFormat(s) {
    return s
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*([^*\n]+)\*/g, "<em>$1</em>");
  }

  // Markdown 表格辅助：拆分 | a | b | 一行，判断 |---|---| 分隔行
  function splitMarkdownTableRow(line) {
    let s = String(line || "").trim();
    if (s.charAt(0) === "|") s = s.slice(1);
    if (s.charAt(s.length - 1) === "|") s = s.slice(0, -1);
    return s.split("|").map((c) => c.trim());
  }

  function isMarkdownTableSeparator(line) {
    const t = String(line || "").trim();
    if (t.indexOf("-") < 0 || t.indexOf("|") < 0) return false;
    const cells = splitMarkdownTableRow(t);
    return cells.length > 0 && cells.every((c) => /^:?-{2,}:?$/.test(c));
  }

  function renderMarkdownTable(headCells, rows) {
    let html = '<div class="table-scroll md-table-wrap"><table class="data-table md-table"><thead><tr>';
    headCells.forEach((c) => { html += "<th>" + inlineFormat(escapeHtml(c)) + "</th>"; });
    html += "</tr></thead><tbody>";
    rows.forEach((r) => {
      html += "<tr>";
      headCells.forEach((_, k) => { html += "<td>" + inlineFormat(escapeHtml(r[k] == null ? "" : r[k])) + "</td>"; });
      html += "</tr>";
    });
    html += "</tbody></table></div>";
    return html;
  }

  function renderMarkdownLite(text) {
    const src = String(text || "").replace(/\r\n/g, "\n");
    const lines = src.split("\n");
    const html = [];
    let inList = false;
    let para = [];

    function flushPara() {
      if (para.length) {
        const joined = para.map(inlineFormat).join("<br/>");
        if (joined.trim()) html.push("<p>" + joined + "</p>");
        para = [];
      }
    }
    function closeList() {
      if (inList) { html.push("</ul>"); inList = false; }
    }

    for (let i = 0; i < lines.length; i++) {
      const trimmed = lines[i].trim();

      // 标题：在线模型常返回 "## 小标题"，渲染成小标题而不是原样显示 # 号
      const heading = /^(#{1,6})\s+(.+?)\s*#*$/.exec(trimmed);
      if (heading) {
        flushPara(); closeList();
        const level = Math.min(heading[1].length + 2, 5); // # → h3，## → h4，### 及更深 → h5
        html.push("<h" + level + ' class="md-h">' + inlineFormat(escapeHtml(heading[2])) + "</h" + level + ">");
        continue;
      }

      // Markdown 表格：表头行 + |---|---| 分隔行 + 数据行，渲染成带边框的表格
      if (trimmed.indexOf("|") >= 0 && i + 1 < lines.length && isMarkdownTableSeparator(lines[i + 1])) {
        flushPara(); closeList();
        const headCells = splitMarkdownTableRow(trimmed);
        const rows = [];
        let j = i + 2;
        while (j < lines.length && lines[j].trim() && lines[j].indexOf("|") >= 0 && !isMarkdownTableSeparator(lines[j])) {
          rows.push(splitMarkdownTableRow(lines[j]));
          j += 1;
        }
        html.push(renderMarkdownTable(headCells, rows));
        i = j - 1;
        continue;
      }

      if (!trimmed) {
        flushPara(); closeList();
        continue;
      }
      if (/^([-*_])\1{2,}$/.test(trimmed)) {
        // 单独一行的 --- / *** 视为分隔线，不显示为文字
        flushPara(); closeList();
        continue;
      }
      if (/^[-•]\s+/.test(trimmed)) {
        flushPara();
        if (!inList) { html.push("<ul>"); inList = true; }
        html.push("<li>" + inlineFormat(escapeHtml(trimmed.replace(/^[-•]\s+/, ""))) + "</li>");
      } else if (/^\d+\.\s+/.test(trimmed)) {
        flushPara(); closeList();
        html.push("<p>" + inlineFormat(escapeHtml(trimmed)) + "</p>");
      } else {
        closeList();
        para.push(escapeHtml(trimmed));
      }
    }
    flushPara(); closeList();
    return html.join("");
  }

  function ensureChatInner() {
    if (!chatInner) {
      chatInner = document.createElement("div");
      chatInner.className = "chat-inner";
      chat.appendChild(chatInner);
    }
    return chatInner;
  }

  function scrollToBottom() {
    requestAnimationFrame(() => { chat.scrollTop = chat.scrollHeight; });
  }

  function renderTable(tbl) {
    const wrap = document.createElement("div");
    wrap.className = "table-wrap";
    const title = document.createElement("p");
    title.className = "table-title";
    title.textContent = tbl.title || "";
    wrap.appendChild(title);

    const scroll = document.createElement("div");
    scroll.className = "table-scroll";
    const table = document.createElement("table");
    table.className = "data-table";
    const thead = document.createElement("thead");
    const trh = document.createElement("tr");
    (tbl.columns || []).forEach((c) => {
      const th = document.createElement("th");
      th.textContent = c;
      trh.appendChild(th);
    });
    thead.appendChild(trh);
    table.appendChild(thead);
    const tbody = document.createElement("tbody");
    (tbl.rows || []).forEach((row) => {
      const tr = document.createElement("tr");
      row.forEach((cell) => {
        const td = document.createElement("td");
        td.textContent = cell == null ? "—" : String(cell);
        tr.appendChild(td);
      });
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    scroll.appendChild(table);
    wrap.appendChild(scroll);
    if (tbl.note) {
      const note = document.createElement("p");
      note.className = "data-note";
      note.style.color = "var(--muted)";
      note.style.marginTop = "6px";
      note.textContent = tbl.note;
      wrap.appendChild(note);
    }
    return wrap;
  }

  function renderCharts(charts) {
    if (!charts || !charts.length) return null;
    const grid = document.createElement("div");
    grid.className = "chart-grid";
    charts.forEach((c) => {
      const fig = document.createElement("figure");
      fig.className = "chart-card";
      fig.style.margin = "0";
      const img = document.createElement("img");
      img.src = "/" + String(c.path || "").replace(/^\/+/, "");
      img.alt = c.caption || "分析图表";
      img.loading = "lazy";
      img.addEventListener("click", () => openLightbox(img.src));
      fig.appendChild(img);
      const cap = document.createElement("figcaption");
      cap.textContent = c.caption || c.path || "";
      fig.appendChild(cap);
      grid.appendChild(fig);
    });
    return grid;
  }

  function renderToolLog(toolCalls) {
    const details = document.createElement("details");
    details.className = "tool-log";
    const summary = document.createElement("summary");
    const okCount = (toolCalls || []).filter((t) => t.ok).length;
    summary.textContent = `工具调用记录（${(toolCalls || []).length} 步，成功 ${okCount} 步）— 展开查看参数与返回值`;
    details.appendChild(summary);

    (toolCalls || []).forEach((t) => {
      const item = document.createElement("div");
      item.className = "tool-item";

      const head = document.createElement("div");
      head.className = "tool-head";
      head.innerHTML = `
        <span class="tool-step">${escapeHtml(t.step)}</span>
        <span class="tool-name">${escapeHtml(t.tool)}</span>
        <span class="tool-status ${t.ok ? "ok" : "fail"}">${t.ok ? "成功" : "失败"}</span>
        <span class="tool-time">${escapeHtml(t.elapsed_ms != null ? t.elapsed_ms + " ms" : "")}</span>
      `;
      item.appendChild(head);

      const argsLabel = document.createElement("p");
      argsLabel.className = "tool-sub";
      argsLabel.textContent = "输入参数";
      item.appendChild(argsLabel);
      const preArgs = document.createElement("pre");
      preArgs.className = "json";
      preArgs.textContent = JSON.stringify(t.arguments || {}, null, 2);
      item.appendChild(preArgs);

      const resLabel = document.createElement("p");
      resLabel.className = "tool-sub";
      resLabel.textContent = "返回结果（摘要）";
      item.appendChild(resLabel);
      const preRes = document.createElement("pre");
      preRes.className = "json";
      try {
        preRes.textContent = JSON.stringify(t.result || { error: t.error }, null, 2);
      } catch (e) {
        preRes.textContent = String(t.result);
      }
      item.appendChild(preRes);
      details.appendChild(item);
    });
    return details;
  }

  function buildAgentCard(data) {
    const card = document.createElement("div");
    card.className = "card";

    const head = document.createElement("div");
    head.className = "agent-head";
    const isLive = data.mode === "live";
    const isLiveErr = data.mode === "live_error";
    const modeLabel = isLiveErr ? "在线调用失败" : (isLive ? "在线大模型" : "离线演示");
    const elapsed = data.elapsed_ms != null ? `${(data.elapsed_ms / 1000).toFixed(1)} s` : "";
    const modelSuffix = (isLive || isLiveErr) && data.model ? " · " + escapeHtml(data.model) : "";
    head.innerHTML = `
      <div class="agent-id"><span class="mini-mark">菜</span>菜价罗盘 · 分析结果</div>
      <div class="agent-meta">
        <span class="tag ${isLive ? "live" : ""}">${modeLabel}${modelSuffix}</span>
        ${elapsed ? `<span>${escapeHtml(elapsed)}</span>` : ""}
      </div>
    `;
    card.appendChild(head);

    const body = document.createElement("div");
    body.className = "agent-body";

    const answer = document.createElement("div");
    answer.className = "answer";
    answer.innerHTML = renderMarkdownLite(data.answer || "");
    body.appendChild(answer);

    if (data.warnings && data.warnings.length) {
      const warn = document.createElement("div");
      warn.className = "warnings";
      warn.innerHTML = "<strong>提示与限制</strong><ul>" + data.warnings.map((w) => "<li>" + escapeHtml(w) + "</li>").join("") + "</ul>";
      body.appendChild(warn);
    }

    const charts = renderCharts(data.charts || []);
    if (charts) body.appendChild(charts);

    (data.tables || []).forEach((tbl) => body.appendChild(renderTable(tbl)));

    if (data.tool_calls && data.tool_calls.length) {
      body.appendChild(renderToolLog(data.tool_calls));
    }

    const foot = document.createElement("p");
    foot.style.cssText = "margin:12px 0 0;font-size:11.5px;color:var(--muted);line-height:1.6;";
    foot.textContent = "所有数值由 tools.py 读取 data/ 下的真实数据计算；展开“工具调用记录”可核对工具名、参数与返回。";
    body.appendChild(foot);

    card.appendChild(body);
    return card;
  }

  function appendUser(question) {
    const wrap = document.createElement("div");
    wrap.className = "msg msg-user";
    const bubble = document.createElement("div");
    bubble.className = "bubble";
    bubble.textContent = question;
    wrap.appendChild(bubble);
    ensureChatInner().appendChild(wrap);
  }

  function appendLoading(text) {
    const wrap = document.createElement("div");
    wrap.className = "msg msg-agent";
    const card = document.createElement("div");
    card.className = "card";
    card.innerHTML = `
      <div class="agent-head">
        <div class="agent-id"><span class="mini-mark">菜</span>菜价罗盘 · 分析结果</div>
        <div class="agent-meta"><span class="tag">分析中</span></div>
      </div>
      <div class="agent-body">
        <div class="loading"><span class="spinner"></span><span>${escapeHtml(text || "正在解析问题、选择工具并计算…")}</span></div>
      </div>
    `;
    wrap.appendChild(card);
    ensureChatInner().appendChild(wrap);
    return wrap;
  }

  async function ask(question) {
    const q = String(question || "").trim();
    if (!q || busy) return;
    busy = true;
    sendBtn.disabled = true;
    if (welcome) welcome.style.display = "none";

    const useLlm = llmState.enabled && !!llmState.apiKey;
    appendUser(q);
    const loading = appendLoading(useLlm ? "正在调用大模型理解问题并决定调用哪些工具，随后由本地工具计算…" : "正在解析问题、选择工具并计算…");
    scrollToBottom();

    try {
      const payload = { question: q, mode: "auto" };
      if (useLlm) {
        // 密钥随本次请求转发给本机服务端，不落盘；服务端只在这一次 call 里使用
        payload.llm = {
          api_key: llmState.apiKey,
          base_url: llmState.baseUrl,
          model: llmState.model,
          provider: llmState.provider
        };
      }
      const resp = await fetch("/api/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      const data = await resp.json();
      if (!resp.ok || data.error) {
        throw new Error(data.error || ("HTTP " + resp.status));
      }
      const agentWrap = document.createElement("div");
      agentWrap.className = "msg msg-agent";
      agentWrap.appendChild(buildAgentCard(data));
      loading.replaceWith(agentWrap);
    } catch (err) {
      const failWrap = document.createElement("div");
      failWrap.className = "msg msg-agent";
      const card = document.createElement("div");
      card.className = "card";
      card.innerHTML = `
        <div class="agent-head">
          <div class="agent-id"><span class="mini-mark">菜</span>菜价罗盘 · 分析结果</div>
          <div class="agent-meta"><span class="tag">请求失败</span></div>
        </div>
        <div class="agent-body">
          <div class="warnings"><strong>无法完成本次分析</strong><br/>${escapeHtml(err.message || String(err))}<br/>请确认服务仍在运行（app.py），或稍后重试。</div>
        </div>
      `;
      failWrap.appendChild(card);
      loading.replaceWith(failWrap);
    } finally {
      busy = false;
      sendBtn.disabled = false;
      questionEl.focus();
      scrollToBottom();
    }
  }

  function renderSamples(samples) {
    samplesEl.innerHTML = "";
    (samples && samples.length ? samples : FALLBACK_SAMPLES).forEach((s) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "sample-btn";
      btn.textContent = s;
      btn.addEventListener("click", () => {
        // 与手动输入发送保持一致：推荐问题发出后清空输入框（问题本身已显示在对话气泡里）
        questionEl.value = "";
        autoResize();
        ask(s);
      });
      samplesEl.appendChild(btn);
    });
  }

  function autoResize() {
    questionEl.style.height = "auto";
    questionEl.style.height = Math.min(questionEl.scrollHeight, 140) + "px";
  }

  async function loadStatus() {
    try {
      const resp = await fetch("/api/status");
      const st = await resp.json();
      if (st.data) {
        document.getElementById("badge-range").textContent = st.data.date_range.join(" ~ ");
        document.getElementById("badge-rows").textContent = Number(st.data.n_rows).toLocaleString("zh-CN") + " 行";
        document.getElementById("badge-products").textContent = st.data.n_products + " 个品种";
      }
      presets = Array.isArray(st.presets) ? st.presets : [];
      const features = Array.isArray(st.features) ? st.features : [];
      backendStale = !Array.isArray(st.presets) || features.indexOf("llm_settings") < 0;
      envInfo.configured = !!st.live_available;
      envInfo.model = st.model || null;
      renderProviderOptions();
      updateHeaderMode();
      renderSamples(st.sample_questions || FALLBACK_SAMPLES);
    } catch (err) {
      renderSamples(FALLBACK_SAMPLES);
      modeText.textContent = "状态未知";
      modeHint.textContent = "无法连接服务状态接口，但仍可尝试提问。";
    }
  }

  // ============================ API 设置弹窗 ============================
  function presetById(id) {
    return presets.find((p) => p.id === id) || null;
  }

  function updateHeaderMode() {
    if (llmState.enabled && llmState.apiKey) {
      modeBadge.classList.add("live");
      modeText.textContent = "在线大模型 · " + (llmState.model || "已配置");
      modeHint.textContent = "界面密钥仅存当前页面内存，刷新即清除；提问由大模型自主调用工具。";
      keyDot.hidden = false;
    } else if (envInfo.configured) {
      modeBadge.classList.add("live");
      modeText.textContent = "在线大模型 · " + (envInfo.model || "已配置");
      modeHint.textContent = "已通过环境变量配置密钥：真实 function calling 自主选工具。";
      keyDot.hidden = true;
    } else {
      modeBadge.classList.remove("live");
      modeText.textContent = "离线演示模式";
      modeHint.textContent = "未配置密钥：本地规则调度真实工具，不调用大模型。点「API 设置」填写硅基流动 API Key 可启用在线模式。";
      keyDot.hidden = true;
    }
    if (backendStale) {
      modeHint.textContent = "检测到旧版后台服务（多为之前打开的启动窗口未关闭）：请关闭所有黑色窗口后重新双击 启动.bat，再刷新本页。";
      showUiError("检测到旧版后台服务：当前页面已是最新界面，但后台仍在运行旧代码。请关闭所有启动窗口后重新双击 启动.bat。");
    }
  }

  function renderProviderOptions() {
    providerSelect.innerHTML = "";
    presets.forEach((p) => {
      const opt = document.createElement("option");
      opt.value = p.id;
      opt.textContent = p.label || p.id;
      providerSelect.appendChild(opt);
    });
  }

  function clearStatus() {
    settingsStatus.hidden = true;
    settingsStatus.className = "settings-status";
    settingsStatus.textContent = "";
  }

  function setStatus(text, kind) {
    settingsStatus.hidden = false;
    settingsStatus.className = "settings-status " + (kind || "info");
    settingsStatus.textContent = text;
  }

  function setFormBusy(flag) {
    [testConnBtn, fetchModelsBtn, applySettingsBtn, clearKeyBtn].forEach((b) => { b.disabled = flag; });
  }

  function currentModel() {
    if (!modelSelect.classList.contains("hidden") && modelSelect.value && modelSelect.value !== "__custom__") {
      return modelSelect.value.trim();
    }
    return modelCustom.value.trim();
  }

  function setModelOptions(models, selected) {
    const list = (models || []).filter(Boolean);
    const target = selected || "";
    modelSelect.innerHTML = "";
    if (list.length) {
      list.forEach((m) => {
        const opt = document.createElement("option");
        opt.value = m;
        opt.textContent = m;
        modelSelect.appendChild(opt);
      });
      const customOpt = document.createElement("option");
      customOpt.value = "__custom__";
      customOpt.textContent = "手动输入模型 ID…";
      modelSelect.appendChild(customOpt);
      modelSelect.classList.remove("hidden");
      if (target && list.indexOf(target) >= 0) {
        modelSelect.value = target;
        modelCustom.value = "";
        modelCustom.classList.add("hidden");
      } else if (target) {
        modelSelect.value = "__custom__";
        modelCustom.value = target;
        modelCustom.classList.remove("hidden");
      } else {
        modelSelect.value = list[0];
        modelCustom.value = "";
        modelCustom.classList.add("hidden");
      }
    } else {
      modelSelect.classList.add("hidden");
      modelCustom.classList.remove("hidden");
      modelCustom.value = target;
    }
  }

  function applyPresetToForm(preset, override) {
    const ov = override || {};
    providerSelect.value = preset.id;
    baseUrlInput.value = ov.baseUrl != null && ov.baseUrl !== "" ? ov.baseUrl : (preset.base_url || "");
    providerNote.textContent = preset.note || "";
    keyTip.textContent = preset.key_hint || "";
    if (preset.key_url) {
      const a = document.createElement("a");
      a.href = preset.key_url;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.textContent = " 打开控制台 ↗";
      keyTip.appendChild(a);
    }
    const selected = ov.model != null && ov.model !== "" ? ov.model : (preset.default_model || "");
    setModelOptions(preset.models || [], selected);
    modelTip.textContent = "";
  }

  // 「离线模式」复选框：勾选后主按钮变为「离线进入」，不填 API Key 也能直接进入界面（本地规则调度）
  function syncOfflineUi() {
    const offline = !!(offlineModeEl && offlineModeEl.checked);
    applySettingsBtn.textContent = offline ? "离线进入" : "保存并进入";
    applySettingsBtn.classList.toggle("offline", offline);
  }

  function fillFormFromState() {
    if (offlineModeEl) offlineModeEl.checked = false; // 每次打开默认不勾选，避免填了 Key 却误走离线
    syncOfflineUi();
    if (!presets.length) {
      providerNote.textContent = "无法读取服务商预设（/api/status 未返回 presets），可直接填写 Base URL、API Key 与模型 ID。";
      setModelOptions([], llmState.model || "");
      baseUrlInput.value = llmState.baseUrl || "https://api.siliconflow.cn/v1";
      apiKeyInput.value = llmState.apiKey || "";
      return;
    }
    const preset = presetById(llmState.provider) || presets[0];
    applyPresetToForm(preset, llmState.enabled ? { baseUrl: llmState.baseUrl, model: llmState.model } : null);
    apiKeyInput.value = llmState.enabled ? (llmState.apiKey || "") : "";
    apiKeyInput.type = "password";
    toggleKeyBtn.textContent = "显示";
  }

  // 界面自检打点：仅用于排查「API 设置点了没反应」——把点击目标与弹窗实际显示状态发给本机服务端日志
  //（只含尺寸/元素 id 等诊断信息，不含任何密钥；发送失败不影响正常使用）
  function reportUiEvent(event, extra) {
    try {
      const payload = Object.assign(
        {
          event: event,
          ui: window.__CJLPUI__ || "",
          viewport: [window.innerWidth, window.innerHeight],
          dpr: window.devicePixelRatio || 1,
          screen: [window.screen ? window.screen.width : 0, window.screen ? window.screen.height : 0]
        },
        extra || {}
      );
      fetch("/api/ui-event", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        keepalive: true
      }).then(function (r) { return r.text(); }).catch(function () {});
    } catch (err) { /* 诊断失败不影响使用 */ }
  }

  // 采集“把弹窗藏起来”的样式规则（诊断用：某些安全软件/浏览器扩展的弹窗拦截样式会把 .modal-backdrop 设成 display:none）
  function collectModalDisplayRules() {
    const out = [];
    try {
      Array.from(document.styleSheets).forEach((sheet) => {
        let rules;
        try { rules = sheet.cssRules; } catch (err) { out.push("blocked:" + (sheet.href || "inline")); return; }
        const walk = (list, media, depth) => {
          Array.from(list || []).forEach((rule) => {
            if (depth < 3 && rule.cssRules && rule.conditionText) {
              walk(rule.cssRules, (media ? media + " / " : "") + String(rule.conditionText).slice(0, 60), depth + 1);
              return;
            }
            if (!rule.selectorText || !rule.style) return;
            const hiddenBy = [];
            ["display", "visibility", "opacity"].forEach((prop) => {
              const v = rule.style.getPropertyValue(prop);
              if (v && (v === "none" || v === "hidden" || Number(v) === 0)) {
                hiddenBy.push(prop + ":" + v + (rule.style.getPropertyPriority(prop) ? " !important" : ""));
              }
            });
            if (!hiddenBy.length) return;
            try {
              if (settingsBackdrop.matches(rule.selectorText)) {
                out.push((media ? "[" + media + "] " : "") + String(rule.selectorText).slice(0, 80) + " => " + hiddenBy.join(", "));
              }
            } catch (err) { /* 忽略无法匹配的选择器 */ }
          });
        };
        walk(rules, "", 0);
      });
    } catch (err) {
      out.push("scan_error:" + String((err && err.message) || err));
    }
    return out.slice(0, 12);
  }

  function openSettings() {
    // 先确保弹窗一定显示，再填充表单：即使填充过程出现异常，也不会“点了没反应”
    settingsBackdrop.hidden = false;
    // 诊断：记录强制显示前的计算样式。用户端日志曾出现 hidden=false 但 display=none，
    // 说明有别处样式（多为安全软件/浏览器扩展的弹窗拦截）把 .modal-backdrop 隐藏了。
    let preDisplay = "";
    try { preDisplay = window.getComputedStyle(settingsBackdrop).display; } catch (err) { /* 忽略 */ }
    // 用内联 !important 强制显示：优先级高于任何样式表规则；closeSettings 时移除，恢复由 CSS 控制
    try {
      settingsBackdrop.style.setProperty("display", "flex", "important");
      settingsBackdrop.style.setProperty("visibility", "visible", "important");
      settingsBackdrop.style.setProperty("opacity", "1", "important");
    } catch (err) { /* 忽略 */ }
    clearStatus();
    try {
      fillFormFromState();
    } catch (err) {
      setStatus("打开设置面板时填充表单出错：" + (err && err.message ? err.message : String(err)) + "。可直接手动填写 Base URL、API Key 与模型 ID。", "err");
    }
    if (backendStale) {
      setStatus("检测到旧版后台服务（端口被旧的启动窗口占用）：请关闭所有黑色窗口后重新双击 启动.bat，再刷新本页，否则无法测试连接或应用界面密钥。", "err");
    }
    // 自检打点：记录弹窗设置 hidden=false 之后的真实显示状态（供服务端日志排查）
    try {
      const rect = settingsBackdrop.getBoundingClientRect();
      const cs = window.getComputedStyle(settingsBackdrop);
      reportUiEvent("open_settings", {
        hidden: !!settingsBackdrop.hidden,
        preDisplay: preDisplay,
        display: cs.display,
        visibility: cs.visibility,
        opacity: cs.opacity,
        rect: [Math.round(rect.left), Math.round(rect.top), Math.round(rect.width), Math.round(rect.height)],
        active: document.activeElement && document.activeElement.id ? document.activeElement.id : "",
        hasAttr: settingsBackdrop.hasAttribute("hidden"),
        elCount: document.querySelectorAll("#settings-backdrop").length,
        sheetHrefs: Array.from(document.styleSheets).map((s) => String(s.href || "inline").replace(window.location.origin, "")).slice(0, 10),
        displayRules: collectModalDisplayRules()
      });
    } catch (err) {
      reportUiEvent("open_settings_report_error", { error: String((err && err.message) || err) });
    }
    setTimeout(() => {
      try {
        if (!apiKeyInput.value) apiKeyInput.focus();
        else applySettingsBtn.focus();
      } catch (err) { /* 忽略焦点异常 */ }
    }, 40);
  }

  function closeSettings() {
    settingsBackdrop.hidden = true;
    try {
      settingsBackdrop.style.removeProperty("display");
      settingsBackdrop.style.removeProperty("visibility");
      settingsBackdrop.style.removeProperty("opacity");
    } catch (err) { /* 忽略 */ }
  }

  function normalizeBaseInput(v) {
    let u = String(v || "").trim();
    if (!u) return "";
    if (!/^https?:\/\//i.test(u)) u = "https://" + u;
    u = u.replace(/\/+$/, "");
    u = u.replace(/\/(chat\/completions|models)$/i, "");
    return u;
  }

  function collectForm() {
    return {
      provider: providerSelect.value || "custom",
      api_key: apiKeyInput.value.trim(),
      base_url: normalizeBaseInput(baseUrlInput.value),
      model: currentModel()
    };
  }

  function validateForm(cfg, needModel) {
    if (!cfg.api_key) return "请先填写 API Key（硅基流动控制台创建的 sk-... 密钥）。";
    if (!cfg.base_url) return "请填写 Base URL（硅基流动为 https://api.siliconflow.cn/v1）。";
    if (needModel && !cfg.model) return "请选择或填写模型 ID。";
    return "";
  }

  async function testConnection() {
    const cfg = collectForm();
    const problem = validateForm(cfg, true);
    if (problem) { setStatus(problem, "err"); return; }
    clearStatus();
    setFormBusy(true);
    setStatus("正在用一次最小对话请求测试连接…", "info");
    try {
      const resp = await fetch("/api/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ llm: cfg })
      });
      if (resp.status === 404) {
        throw new Error("后台服务是旧版本（缺少 /api/test 接口）：请关闭所有启动窗口后重新双击 启动.bat，再刷新本页");
      }
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || ("HTTP " + resp.status));
      if (data.ok) {
        const reply = data.reply ? "，模型回复：“" + data.reply + "”" : "";
        setStatus("连接成功：模型 " + data.model + " 已正常响应（耗时 " + data.elapsed_ms + " ms）" + reply + "。可以点「保存并进入」开始提问。", "ok");
      } else {
        setStatus("连接失败：" + (data.error || "未知错误") + "。请检查密钥、Base URL 与模型 ID。", "err");
      }
    } catch (err) {
      setStatus("测试请求失败：" + (err.message || String(err)), "err");
    } finally {
      setFormBusy(false);
    }
  }

  async function fetchModels() {
    const cfg = collectForm();
    if (!cfg.api_key) { setStatus("请先填写 API Key，再获取模型列表。", "err"); return; }
    if (!cfg.base_url) { setStatus("请先填写 Base URL，再获取模型列表。", "err"); return; }
    clearStatus();
    setFormBusy(true);
    setStatus("正在从 " + cfg.base_url + "/models 获取模型列表…", "info");
    try {
      const resp = await fetch("/api/models", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ llm: { api_key: cfg.api_key, base_url: cfg.base_url } })
      });
      if (resp.status === 404) {
        throw new Error("后台服务是旧版本（缺少 /api/models 接口）：请关闭所有启动窗口后重新双击 启动.bat，再刷新本页");
      }
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || ("HTTP " + resp.status));
      if (data.ok && Array.isArray(data.models) && data.models.length) {
        const preset = presetById(cfg.provider);
        const preferred = [cfg.model, preset && preset.default_model].filter(Boolean);
        const ordered = data.models.slice().sort((a, b) => {
          const ia = preferred.indexOf(a);
          const ib = preferred.indexOf(b);
          if (ia >= 0 || ib >= 0) return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
          return a.toLowerCase() < b.toLowerCase() ? -1 : 1;
        });
        setModelOptions(ordered, cfg.model && ordered.indexOf(cfg.model) >= 0 ? cfg.model : ordered[0]);
        modelTip.textContent = "已获取 " + data.count + " 个对话模型（接口共返回 " + (data.total_returned != null ? data.total_returned : data.count) + " 个，已过滤向量 / 绘图 / 语音等非对话模型）。";
        setStatus("模型列表获取成功：已填入下拉框，选择后建议点「测试连接」。", "ok");
      } else if (data.ok) {
        modelTip.textContent = "接口返回了模型列表，但过滤后没有可用的对话模型。";
        setStatus("没有找到对话模型：请手动填写模型 ID，或确认该服务是否提供对话接口。", "err");
      } else {
        setStatus("获取模型列表失败：" + (data.error || "未知错误") + "。可直接使用预设模型或手动填写模型 ID。", "err");
      }
    } catch (err) {
      setStatus("获取模型列表请求失败：" + (err.message || String(err)) + "。可直接使用预设模型或手动填写模型 ID。", "err");
    } finally {
      setFormBusy(false);
    }
  }

  function applySettings() {
    if (offlineModeEl && offlineModeEl.checked) {
      // 勾选「离线模式」：不校验 Key，清空内存中的密钥并直接关闭弹窗进入界面
      clearKeyAndOffline();
      return;
    }
    if (backendStale) {
      setStatus("后台服务是旧版本，无法应用界面密钥：请关闭所有启动窗口后重新双击 启动.bat，再刷新本页后重试。", "err");
      return;
    }
    const cfg = collectForm();
    const problem = validateForm(cfg, true);
    if (problem) { setStatus(problem + " 不想填的话，勾选下方「离线模式」即可直接进入。", "err"); return; }
    llmState.enabled = true;
    llmState.apiKey = cfg.api_key;
    llmState.baseUrl = cfg.base_url;
    llmState.model = cfg.model;
    llmState.provider = cfg.provider;
    updateHeaderMode();
    closeSettings();
  }

  function clearKeyAndOffline() {
    llmState.enabled = false;
    llmState.apiKey = "";
    llmState.baseUrl = "";
    llmState.model = "";
    llmState.provider = "";
    apiKeyInput.value = "";
    modelCustom.value = "";
    if (offlineModeEl) offlineModeEl.checked = false;
    syncOfflineUi();
    updateHeaderMode();
    closeSettings();
  }

  openSettingsBtn.addEventListener("click", openSettings);
  // 捕获阶段记录对「API 设置」的点击（区分：点击没到按钮 / 到了但弹窗没显示）
  document.addEventListener("click", (e) => {
    try {
      const t = e.target;
      const btn = t && t.closest ? t.closest("#open-settings") : null;
      if (btn) {
        reportUiEvent("click_open_settings", { target: (t && (t.id || t.tagName)) || "" });
      }
    } catch (err) { /* 忽略 */ }
  }, true);
  settingsCloseBtn.addEventListener("click", closeSettings);
  settingsBackdrop.addEventListener("mousedown", (e) => {
    if (e.target === settingsBackdrop) closeSettings();
  });

  providerSelect.addEventListener("change", () => {
    const preset = presetById(providerSelect.value);
    if (preset) {
      applyPresetToForm(preset, null);
      clearStatus();
    }
  });

  modelSelect.addEventListener("change", () => {
    if (modelSelect.value === "__custom__") {
      modelCustom.classList.remove("hidden");
      modelCustom.focus();
    } else {
      modelCustom.classList.add("hidden");
    }
  });

  toggleKeyBtn.addEventListener("click", () => {
    const show = apiKeyInput.type === "password";
    apiKeyInput.type = show ? "text" : "password";
    toggleKeyBtn.textContent = show ? "隐藏" : "显示";
  });

  if (offlineModeEl) {
    offlineModeEl.addEventListener("change", syncOfflineUi);
  }
  testConnBtn.addEventListener("click", testConnection);
  fetchModelsBtn.addEventListener("click", fetchModels);
  applySettingsBtn.addEventListener("click", applySettings);
  clearKeyBtn.addEventListener("click", clearKeyAndOffline);

  [apiKeyInput, baseUrlInput, modelCustom].forEach((el) => {
    el.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        applySettings();
      }
    });
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !settingsBackdrop.hidden) {
      closeSettings();
    }
  });

  composer.addEventListener("submit", (e) => {
    e.preventDefault();
    ask(questionEl.value);
    questionEl.value = "";
    autoResize();
  });

  questionEl.addEventListener("input", autoResize);
  questionEl.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      if (!busy) {
        composer.requestSubmit();
      }
    }
  });

  // 打开页面默认自动弹出「模型与 API 设置」启动窗（填 Key 选模型，或勾选「离线模式」直接进入）；
  // /?q=... 直接运行一个问题（截图与演示用，此时不弹设置窗）；/?settings=1 强制弹出；/?settings=0 跳过弹窗。
  const params = new URLSearchParams(window.location.search);
  const autoQ = params.get("q");
  const autoSettings = params.get("settings");
  loadStatus().then(() => {
    if (autoSettings === "1" || (autoSettings !== "0" && !autoQ)) {
      setTimeout(openSettings, 120);
    }
    if (autoQ) {
      questionEl.value = autoQ;
      autoResize();
      setTimeout(() => ask(autoQ), 350);
    }
  });
})();
