# 菜价罗盘 —— 基于新发地批发价格的蔬菜价格波动分析与采购参考智能体

《Python大数据分析与应用》课程项目源文件。

用户用自然语言提问，智能体自主选择并调用封装好的统计/绘图工具，返回**统计表、图表和带口径的文字解读**，并完整展示工具调用记录（工具名、参数、返回值）便于核对。所有数字均由 `tools.py` 从真实数据计算，**大语言模型不做心算、不编造数字**。

---

## 1. 快速开始

### 环境要求

- Python 3.10 及以上（本项目在 Python 3.13.14 与 3.14.0 上均验证通过）
- 依赖：`matplotlib`（绘图）、`pandas`（仅审计 notebook 使用）；`pytest`（仅运行测试时需要）。其余（数据读取、工具计算、Web 界面、智能体）全部使用 Python 标准库。

```bash
pip install -r requirements.txt
```

### 启动界面（任选其一）

```bash
python app.py            # 启动后自动打开浏览器 http://127.0.0.1:8765/
```

或双击 `启动.bat`（Windows）。脚本按以下顺序自动寻找**真正能运行**的 Python：`py -3` 启动器 → PATH 中的 `python` → 常见安装目录；缺少 `matplotlib` 时会自动执行 `pip install -r requirements.txt`；无论成功失败窗口都会停住显示结果，不会一闪而过。

> **双击 `启动.bat` 没反应 / 闪退？** 常见原因是系统 PATH 里的 `python` 实际指向 Microsoft Store 的空壳占位程序（运行后退出码 49、没有任何输出），旧脚本会误以为 Python 已安装，于是“启动成功”却什么都没发生。新版脚本已避开该问题；若仍失败，请按窗口提示排查，或手动执行：
> ```powershell
> py -3 --version        # 能打印 Python 3.x 即可（py 启动器随 python.org 安装包默认安装）
> py -3 app.py           # 直接用 py 启动
> ```
> 若提示找不到 Python，请到 python.org 安装 3.10+ 并勾选 “Add python.exe to PATH”。
>
> 未配置模型密钥时自动进入**离线演示模式**：由本地规则解析品种/月份/意图，调用同一套真实工具计算并生成回答，回答开头明确标注“离线演示模式，未调用大模型”。此时界面仍可完整体验 8 个示例问题、图表和工具调用记录。

### 配置大模型（可选，启用在线 function calling）

**方式一（推荐）：在界面里填写 API Key 并选择模型 —— 支持硅基流动 SiliconFlow 等**

1. 启动界面后会**自动弹出**「模型与 API 设置」窗口（之后随时可点右上角 **「API 设置」** 再次打开）：填 Key、选模型后点 **「保存并进入」** 即可；不想填 Key 就勾选窗口底部 **「离线模式」**，按钮会变成 **「离线进入」**，点一下直接以离线演示模式进入界面；
2. 服务商默认选中 **硅基流动 SiliconFlow**，Base URL 自动填为 `https://api.siliconflow.cn/v1`。到 [硅基流动控制台](https://cloud.siliconflow.cn/) 的「API 密钥」页面新建并复制 `sk-...` 密钥，粘贴到 **API Key** 输入框（可点「显示」核对，注意录屏/截图时不要露出）；
3. 模型下拉框默认选中 **`deepseek-ai/DeepSeek-V4.1-Flash`**，并内置常用对话模型（`Qwen/Qwen2.5-72B-Instruct`、`deepseek-ai/DeepSeek-V3` 等）；也可以点 **「获取模型列表」** 实时拉取该账号可用的对话模型（自动过滤向量 / 绘图 / 语音等非对话模型），或选「手动输入模型 ID…」自行填写；
4. 点 **「测试连接」**：用一次最小对话请求验证 Key / Base URL / 模型名，成功会显示模型回复与耗时；失败会给出可操作的中文原因（如 401 密钥无效、404 模型不存在、402 余额不足等）；
5. 点 **「保存并进入」** 后，右上角徽标变为“在线大模型 · 模型名”，之后每次提问都由该模型执行真实 function calling；回答卡片标注模型名，工具调用记录照常可展开核对；
6. 也支持 阿里云百炼 DashScope、DeepSeek、OpenAI 与「自定义（OpenAI 兼容）」（如本地 Ollama：`http://127.0.0.1:11434/v1`）；
7. **密钥安全**：API Key 只保存在当前浏览器页面内存里（不写入 `localStorage` / `sessionStorage`，不写入服务器磁盘、日志或报告），随每次提问转发给本机服务端后再调用模型接口；刷新或关闭页面即清除。录屏或提交前点 **「清除密钥并切回离线」** 即可回到离线演示模式。

> **点右上角「API 设置」没反应？** 典型原因是**浏览器仍在用缓存里的旧 `app.js`**（页面是新 HTML、脚本是旧文件，按钮没有绑定事件），或**连到了之前没有关闭的旧后台进程**（旧进程占着 8765，双击 `启动.bat` 时新服务会顺延到 8766 并在窗口里提示）。新版已做三重加固：页面与静态资源统一 `Cache-Control: no-store`；HTML 里引用 `/static/app.js?v=时间戳`（每次改动前端文件后自动变化）；前端识别旧版后台并在页面顶部显示红色提示条。遇到问题时依次处理：
> 1. 关闭**所有**之前打开的黑色启动窗口（每个窗口都是一个服务进程），再重新双击 `启动.bat`（窗口应显示「服务版本：1.1」与「界面地址」）；
> 2. 在浏览器里按 `Ctrl + F5` 强制刷新页面；建议用 **Edge 或 Chrome**（360 等双核浏览器请切到「极速模式」，IE 兼容模式无法运行界面脚本）；
> 3. 快速判断是「按钮事件没绑上」还是「脚本整体没执行」：在地址栏把地址改成 `http://127.0.0.1:8765/?settings=1`（或 `http://127.0.0.1:8766/?settings=1`，以黑窗口显示的端口为准）——能自动弹出设置窗口说明后端与脚本都正常，问题在按钮点击/缓存；弹不出来且页面顶部出现红色提示条，说明脚本没有加载成功，请按提示换浏览器或强制刷新；
> 4. 若仍无效，看页面顶部红色提示条（含「界面脚本未成功加载」或「检测到旧版后台服务」）或启动窗口的报错文字，截图反馈；也可在 `菜价罗盘` 目录执行 `py -3 app.py` 直接观察输出。服务端会把每次访问追加到 `data/output/logs/ui_access.log`（仅时间、路径、状态码、大小与浏览器 UA，不含请求体与密钥）；其中 `GET /static/app.js?v=...` 这一行能确认浏览器实际加载的脚本版本；前端对「API 设置」的点击与弹窗打开后的显示状态会写入同目录 `ui_event.log`（同样不含密钥），排障时可一并提供。

> 若填写的密钥无效，回答卡片会标为“在线调用失败”并给出友好原因，不会伪造结果；想临时回到离线演示，点「清除密钥并切回离线」。

**方式二：环境变量 / 本机 `.env`（适合固定配置，不经过界面）**

推荐硅基流动：

```powershell
$env:SILICONFLOW_API_KEY="你的密钥"; python app.py     # 默认 base_url=https://api.siliconflow.cn/v1，默认模型 deepseek-ai/DeepSeek-V4.1-Flash
```

也兼容 DashScope / 任意 OpenAI 兼容服务：

```powershell
$env:DASHSCOPE_API_KEY="你的密钥"; $env:LLM_MODEL="qwen-plus"; python app.py
$env:OPENAI_API_KEY="你的密钥"; $env:OPENAI_BASE_URL="https://api.openai.com/v1"; $env:LLM_MODEL="gpt-4o-mini"; python app.py
```

或复制 `.env.example` 为 `.env` 填写（`.env` 只保存在本机，**不要提交/打包/录屏展示**）。模型配置只从环境变量 / 本机 `.env` 读取；代码、报告、README 中不包含任何真实密钥。

> 说明：界面填写的 Key 与模型只影响当次请求（`llm` 字段），不会改动环境变量或磁盘文件；新增的 `/api/test`、`/api/models`、`/api/ask`（带 `llm`）全链路与“密钥不回显”已由 `tests/test_llm_settings.py` 用本地模拟 OpenAI 服务自动化验证（不访问外网、不使用真实密钥）。

### 命令行调用

```bash
python agent.py --offline "2026 年 11 月大白菜的月均价是多少？环比、同比各是多少？有多少天有报价？"
python agent.py "2026 年 8 月番茄的月均价，与 2025 年 8 月相比涨跌多少？"        # 有密钥走在线，否则离线演示
python agent.py --offline "菠菜哪几个月通常最贵？用季节指数说明。" --json        # 输出完整工具调用记录
```

真实在线验证（强制 `mode=live`，不会回退离线/模拟；密钥仅从环境变量读取，不写入任何文件）：

```bash
SILICONFLOW_API_KEY="你的密钥" python scripts/run_live_verification.py
# 输出脱敏记录到 data/output/live_verification/online_verification_YYYY-MM-DD.json
```

### 测试

```bash
python -m pytest tests -q
```

- `tests/test_tools.py`：工具层单元测试（数据概况、月均价/同环比、序列查询、波动率排行、季节指数、历史分位、全市场月度、绘图、错误处理）
- `tests/test_agent.py`：离线智能体意图路由、8 题关键结果与“未配置密钥时不伪造在线结果”测试
- `tests/test_live_loop.py`：用本地模拟 OpenAI 兼容接口验证在线 function calling 两轮工具调用回路（不访问外网、不调用真实模型）
- `tests/test_llm_settings.py`：界面「API 设置」相关——请求级 Key/模型覆盖、`/api/test` 测试连接、`/api/models` 模型列表过滤、`app.py` 路由全链路、base_url 规范化、错误提示与“密钥绝不回显/不写入浏览器持久存储”

当前实测：**42 passed**。

---

## 2. 目录结构

```
菜价罗盘/
├── app.py                  # 本地 Web 界面入口（标准库 http.server + 原生 HTML/CSS/JS）
├── agent.py                # 智能体：在线 OpenAI 兼容 function calling + 离线演示模式
├── tools.py                # 8 个分析工具（确定性计算、参数校验、绘图）
├── ui/
│   ├── index.html          # 界面页面（含「API 设置」弹窗）
│   ├── style.css           # 界面样式
│   └── app.js              # 前端交互（示例问题、图表、表格、工具调用记录、API 设置）
├── notebooks/
│   ├── 菜价罗盘_数据分析与审计.ipynb   # 审计版全流程复现（含真实运行输出）
│   └── 菜价罗盘_数据分析与审计.html    # 同内容的 HTML 阅读版（无需 Jupyter）
├── requirements.txt        # 依赖（matplotlib、pandas、pytest）
├── .env.example            # 环境变量模板（无真实密钥，含 SILICONFLOW_API_KEY）
├── 启动.bat                # Windows 双击启动
├── README.md               # 本文件
├── data/
│   ├── xinfadi_veg_daily_2025-01-01_2026-12-21.csv   # 主分析表：72,663 行、152 品种
│   ├── raw/xinfadi_veg_quotes_2025-01-01_2026-12-21.jsonl  # 原始蔬菜报价 88,413 条
│   ├── xinfadi_veg_20260101_20260811.csv             # 现成参考数据集（交叉核对用）
│   ├── 指标口径说明.md      # 记录单位、字段、公式、分母、取整、口径边界
│   ├── 数据质量与核对报告.md # 质量检查与 22,362 行交叉核对结果
│   ├── SOURCES.md           # 数据来源、清洗口径、引用格式、未采用数据
│   ├── build_summary.json   # 清洗摘要
│   └── output/
│       ├── charts/          # 工具生成的全部图表 PNG
│       ├── tables/          # 图表对应数据 CSV
│       ├── figures/         # 报告用重命名图表
│       ├── screenshots/     # 界面截图
│       ├── test_runs/       # 8 个必测问题的 JSON 记录 + summary.md
│       ├── live_verification/  # 真实在线模型验证脱敏记录（online_verification_2026-12-23.json）
│       ├── recompute_key_number_log.txt # 关键数字复算日志
│       └── report_data.json # 报告数据摘要
├── scripts/
│   ├── fetch_xinfadi_range.py     # 按月分页抓取（2025-01-01～2026-12-21）
│   ├── build_dataset.py           # 清洗聚合生成主表
│   ├── validate_against_ready.py  # 质量检查 + 与参考数据集交叉核对
│   ├── recompute_key_number.py    # 关键数字独立复算（原始 JSONL → 主表 → 工具 → 回答）
│   ├── run_required_questions.py  # 运行 8 个必测问题 + 逐题独立复算
│   ├── generate_report_assets.py  # 生成报告图表/表格/数据摘要
│   ├── build_audit_notebook.py    # 生成并执行审计版 notebook（--execute）
│   ├── run_live_verification.py   # 真实在线模型验证（密钥只读环境变量，输出脱敏记录）
│   └── e2e_ui_playwright.py       # 可选：Playwright 界面端到端测试（模拟 SiliconFlow，不访问外网）
├── tests/
│   ├── test_tools.py
│   ├── test_agent.py
│   ├── test_live_loop.py
│   └── test_llm_settings.py
└── report/
    ├── cover.html          # 报告封面（可编辑）
    ├── haut_logo.jpg       # 封面校徽源图（cover.html 内已 base64 内嵌）
    ├── 报告源稿.md          # 报告正文 6 章（可编辑源稿）
    ├── report.css          # A4 打印样式
    ├── 菜价罗盘_项目分析报告.html
    └── 菜价罗盘_项目分析报告.pdf  # 由 HTML 打印生成；交付包顶层另存为 ../02 项目分析报告.pdf
```

### 重新生成报告 PDF（可选）

报告正文源稿为 `report/报告源稿.md`，封面为 `report/cover.html`。修改后可在项目根目录执行：

```bash
pandoc "report/报告源稿.md" -f markdown -t html5 -s --embed-resources \
  --css "report/report.css" --include-before-body="report/cover.html" \
  --metadata pagetitle="菜价罗盘 项目分析报告" -o "report/菜价罗盘_项目分析报告.html"
# 再用浏览器（Edge/Chrome，打印为 A4、无页眉页脚）导出 PDF，
# 或使用无头模式：
# msedge --headless=new --disable-gpu --no-pdf-header-footer \
#   --print-to-pdf="report/菜价罗盘_项目分析报告.pdf" "file:///绝对路径/report/菜价罗盘_项目分析报告.html"
```

封面与第 6.1 节已按第 66 组填写 5 名成员姓名、贡献排序与日期（2026-12-23）；学号、院系、专业班级、任课教师仍为空，请打印前补填。B 站视频链接在上传后替换 `03 项目演示视频.txt` 第一行。

---

## 3. 数据与口径（摘要）

- **数据来源**：北京新发地批发市场官网“价格行情”（http://www.xinfadi.com.cn/priceDetail.html），公开接口 `POST http://www.xinfadi.com.cn/getPriceData.html`；采集时间 2026-12-22；范围 **2025-01-01 ～ 2026-12-21**。
- **规模**：原始蔬菜报价 88,413 条（“斤”88,293、“袋”120 剔除）；清洗后 **72,663 行（日×品种）、152 品种、705 个有报价日**。
- **记录单位**：原始一条 = 某日某品种某规格/产地的一次挂牌报价（元/斤）；主表一行 = 某日某品种聚合（均价 = 当日有效“斤”报价的算术平均，保留 3 位小数；`n_records` 为参与聚合报价条数）。
- **单位**：元/斤；元/公斤 = ×2。
- **缺失**：15 天无报价全部为春节休市（2025-01-28～02-04、2026-02-17～02-23），不插值；月均价分母为有报价天数 `n_days`。
- **异常**：5 行源数据出现最低价>均价或最高价<均价（如 2026-07-31 兰花），保留不改并记录；产地缺失 21.04%；120 条“袋”报价剔除。
- **交叉核对**：与现成数据集重合期 22,362 个主键全部匹配，均价最大绝对差 0.001 元/斤、平均差 0.000003，`n_records/origin/low/high` 无差异。
- **重要边界**：单一市场挂牌价、无成交量权重、**不是**新发地官方加权平均价；描述性统计不做因果断言。详见 `data/指标口径说明.md`。

### 指标一览

| 指标 | 公式 / 口径 |
|---|---|
| 月均价 | 该月所有有报价日的日品种均价算术平均；分母 `n_days`；保留 3 位小数 |
| 环比 | (本月月均价 / 上月月均价 − 1) × 100%；用 3 位小数月均价计算；无上月为 null |
| 同比 | (本月月均价 / 上年同月月均价 − 1) × 100%；2025 年无 2024 基期 → null |
| 波动率 CV | 样本标准差(ddof=1) / 均值 × 100%；仅统计有效天数 ≥ `min_days`（全区间默认 365，可调 30） |
| 季节指数 | 某月均价 / 12 个月均价均值 × 100；要求 12 个月均有数据 |
| 历史分位 | 窗口内日价格 ≤ 当前价的天数 / 有效天数 × 100%；默认回看 365 天 |
| 全品种等权均价 | 每日全品种均价的均值再对报价日平均；受品种构成影响，非官方加权指数 |

---

## 4. 智能体与工具

**工具（`tools.py`，OpenAI function calling 描述见 `TOOL_SCHEMAS`）**：

| 工具 | 用途 |
|---|---|
| `get_data_overview` | 数据范围、品种数、有报价天数、缺失日期、单位、字段 |
| `query_price_series` | 品种日/周/月价格序列（元/斤与元/公斤） |
| `monthly_stats` | 某品种某月月均价、有效天数、环比、同比、最高/最低日 |
| `rank_volatility` | 价格变异系数 CV 排行（`min_days` 门槛） |
| `seasonal_profile` | 12 个月季节指数与峰谷月份 |
| `get_price_position` | 历史分位、中位数、P25/P75 |
| `market_monthly_summary` | 全品种等权蔬菜月度均价及两月对比 |
| `plot_price_chart` | trend / monthly_bar / volatility_bar / seasonal_box / heatmap 五种图 |

**智能体（`agent.py`）**：

- 在线模式：OpenAI 兼容 `chat/completions` + `tools` 函数调用循环（最多 6 轮），工具结果回传模型后生成文字解读；系统提示强制“先调工具、只用工具返回数字、写明口径/单位/n_days、不做因果断言、工具失败如实说明”。
- 模型配置：默认离线演示；在线模式支持**界面「API 设置」按次传入** `api_key / base_url / model`（硅基流动等 OpenAI 兼容服务，密钥仅浏览器内存，不落盘、不写日志、不进响应），也支持环境变量 `SILICONFLOW_API_KEY` / `DASHSCOPE_API_KEY` / `OPENAI_API_KEY`；`/api/test` 最小对话自检、`/api/models` 拉取并过滤对话模型列表，服务端返回前统一用 `_scrub_key` 抹除密钥。
- 离线演示模式：本地规则解析品种（含“西红柿→番茄”“马铃薯→土豆”等别名）、月份、日期范围、意图（月均价/波动率/季节/分位/绘图/春节月份对比/询问原因），调用**同一套真实工具**，回答明确标注未调用大模型。
- 8 个必测问题全部运行通过并逐题独立复算：见 `data/output/test_runs/summary.md` 与 `q01_*.json`…`q08_*.json`；每题的 `ui_demo_url` 可在启动 `app.py` 后直接复现。

---

## 5. 关键数字复算

```bash
python scripts/recompute_key_number.py
```

- 只读 `data/raw/xinfadi_veg_quotes_2025-01-01_2026-12-21.jsonl`，按口径独立筛选、日聚合、月平均、计算环比/同比；
- 依次核对：清洗主表 CSV → `tools.monthly_stats` 返回值 → 智能体回答文本（界面显示值）；
- 任一项不一致即 `AssertionError`；实测全部一致：
  - 2026-11 大白菜月均价 **0.316 元/斤**（0.632 元/公斤），有效报价 **30 天**；
  - 环比 **−18.77%**（2026-10：0.389 元/斤）；同比 **−54.00%**（2025-11：0.687 元/斤）。
- 完整过程见 `data/output/recompute_key_number_log.txt`。

---

## 6. 录屏前检查清单（项目演示视频 5～8 分钟）

- [ ] 依赖已安装：`python -c "import matplotlib"`；
- [ ] 启动服务：`python app.py`（或双击 `启动.bat`），确认右上角显示“离线演示模式”或“在线大模型”；
- [ ] 演示 8 个示例问题：优先展示第 1 题（月均价表格+调用记录）、第 2 题（波动率排行+图表）、第 3 题（季节指数）、第 6 题（走势图）；
- [ ] 展开“工具调用记录”展示工具名、参数、返回摘要；
- [ ] 运行关键数字复算：`python scripts/recompute_key_number.py`，展示“原始 JSONL = 主表 = 工具 = 界面回答”的一致性；
- [ ] 可选：打开 `notebooks/菜价罗盘_数据分析与审计.ipynb`（或直接看同名 `.html`）展示“原始 JSONL → 清洗复现 → 指标 → 工具 → 必测问题”的审计链路；
- [ ] 图表目录：`data/output/charts/`、报告用图：`data/output/figures/`；
- [ ] 如演示在线模式：点右上角「API 设置」→ 填硅基流动 Key → 获取模型列表 → 测试连接 → 保存并进入，确认回答卡片标注“在线大模型 · 模型名”；**录屏前点「清除密钥并切回离线」，确保画面不出现密钥**（界面密钥只存页面内存，刷新即清除）；
- [ ] 视频录制并上传 B 站后，把链接填入提交包的 `03 项目演示视频.txt`（不要编造链接）。

视频讲稿与逐段时间分配见 `data/output/视频讲稿与录屏清单.md`。

---

## 7. 引用与 AI 使用说明

- 数据：北京新发地农产品批发市场公开价格行情（http://www.xinfadi.com.cn/priceDetail.html）。
- 初始清洗数据集与清洗口径参考：George-liu-1102, *Detection and Early Warning of Vegetable Wholesale Price Fluctuations*（GitHub，MIT License，https://github.com/George-liu-1102/Detection-and-Early-Warning-of-Vegetable-Wholesale-Price-Fluctuations）。本项目独立重新抓取 2025–2026 全量数据并完成 22,362 行重合期交叉核对。
- 图表：matplotlib；界面：Python 标准库 + 原生 HTML/CSS/JS；在线模式兼容 OpenAI / DashScope 的 function calling 接口。
- 本项目的 AI 使用说明见项目分析报告第 6.2 节（如实描述 AI 编程助手完成的工作及小组核对内容）。

---

## 8. 可审计的 Jupyter 全流程复现（`notebooks/`）

`notebooks/菜价罗盘_数据分析与审计.ipynb` 面向老师与组员审计：**从原始报价出发**把报告与界面里的每个数字重算一遍，只读本地文件、**不联网、不调用大模型**，按序执行即可复现。

| 章节 | 内容 |
|---|---|
| 一 | 运行环境与四份数据文件的 SHA-256 指纹、行数 |
| 二 | 不复用 `build_dataset.py`，用 pandas 从原始 JSONL 独立复现清洗规则，与主表 72,663 个主键逐字段比对（含“舍入约定”细节：pandas `round` 与 Python 内置 `round` 在 0.0005 边界会差 0.001 元/斤，共 119 行；按主表口径对齐后 0 差异） |
| 三 | 与第三方现成数据集重合期 22,362 行交叉核对（均价最大差 0.001，其余字段零差异） |
| 四 | 缺失（15 天春节休市两段）、重复（0）、异常（5 行保留标注）、产地缺失 21.04%、0.05/0.1 元报价粒度、品种覆盖分档（≥365 天 106 个） |
| 五 | 探索性统计（逐月样本量、在报品种数、价格分位、覆盖 Top 品种）与全市场等权日价格走势图（图 0） |
| 六 | 指标口径表 + 关键数字「2026-11 大白菜月均价」四重独立复算（原始 JSONL / 主表 / `tools.monthly_stats` / 离线智能体回答文本），并运行 `scripts/recompute_key_number.py` |
| 七 | 8 个统计工具逐一调用与断言（含门槛 365→30 敏感性、4 类错误输入处理）+ 5 类图表生成（图 1～图 5） |
| 八 | 8 个必测问题离线实跑，打印工具调用链并逐题断言关键数字 |
| 九 | 审计结论清单（12 项全部通过） |

- **文件**：`notebooks/菜价罗盘_数据分析与审计.ipynb`（含真实运行输出）与同名 `.html`（不需 Jupyter 即可阅读）。
- **运行**：在 `notebooks/` 目录用 Jupyter 打开，选择任意 Python 3.10+ 内核（需 `matplotlib`、`pandas`，`requirements.txt` 已含），*Restart & Run All* 即可。notebook 会自动定位上一级项目根目录，**不要移动 `data/`、`tools.py` 与 `notebooks/` 的相对位置**。
  - 没有 Jupyter 时：`pip install notebook`（或直接用 VS Code 打开 `.ipynb` 并选择 Python 内核），然后在 `notebooks/` 目录执行 `py -3 -m notebook`（Windows）/ `python -m notebook`，浏览器会自动列出本 notebook；不想装任何东西也可以直接用浏览器打开同名 `.html` 阅读。
- **一键重建**（重新执行全部单元格并保存输出与 HTML；仅命令行重建时需要额外装 `pip install nbformat nbclient nbconvert`）：

```bash
python scripts/build_audit_notebook.py --execute
```

- notebook 的探索性图保存到 `data/output/notebook/`；工具图表与绘图数据表仍在 `data/output/charts/`、`data/output/tables/`。
- 界面端到端验证（可选，需 `pip install playwright` 并本机有 Edge）：`python scripts/e2e_ui_playwright.py` 会用本地模拟的 SiliconFlow 接口，自动完成「打开页面自动弹出设置窗 → 填 Key → 获取模型列表 → 测试连接 → 保存并进入 → 提问 → 校验在线回答与工具记录 → 刷新后密钥清除 → 勾选离线模式进入」全流程（共 12 项检查），并输出截图 `data/output/screenshots/ui_settings_modal_filled.png`、`ui_live_answer_simulated.png`（均为本地模拟接口，不代表真实在线模型）。真实在线验证请使用 `scripts/run_live_verification.py`（密钥只读环境变量，不落盘），输出脱敏记录 `data/output/live_verification/online_verification_YYYY-MM-DD.json`。

> 报告不编造成员个人隐私信息：学号、院系、专业班级、任课教师、B 站视频链接待小组补充；已填写的成员姓名来自课程分组名单（第 66 组）。
