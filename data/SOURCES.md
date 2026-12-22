# 菜价罗盘 · 数据来源与口径说明

> 更新日期：2026-12-22

## 1. 最终使用的数据集

| 文件 | 内容 |
|---|---|
| `data/xinfadi_veg_daily_2025-01-01_2026-12-21.csv` | **主分析表**：72,663 行、152 个蔬菜品种、705 个有报价日；列：`date, product, avg_price, low_price, high_price, n_records, origin`；价格单位 **元/斤** |
| `data/raw/xinfadi_veg_quotes_2025-01-01_2026-12-21.jsonl` | **原始蔬菜报价**（合并去重）88,413 条，字段：`id, prodName, prodCat, prodPcat, lowPrice, highPrice, avgPrice, unitInfo, place, specInfo, pubDate` |
| `data/raw/monthly/xinfadi_veg_YYYY-MM.jsonl` + `.meta.json` | 24 个月度抓取分块与元数据（中间产物，提交时可省略） |
| `data/build_summary.json` | 清洗摘要（单位分布、缺失日期、覆盖天数等） |
| `data/数据质量与核对报告.md` | 质量检查 + 与现成参考数据集交叉核对结果 |

### 关键数据事实

- 时间范围：**2025-01-01 ～ 2026-12-21**（区间 720 天，705 天有报价）。
- 原始报价：88,413 条蔬菜报价，其中单位“斤”88,293 条、“袋”120 条（清洗时剔除“袋”）。
- 清洗后：72,663 行“日 × 品种”，152 个品种；2025 年 36,698 行 / 150 品种，2026 年 35,965 行 / 145 品种。
- 缺失日期 15 天，全部为春节休市：`2025-01-28 ~ 2025-02-04`（8 天）、`2026-02-17 ~ 2026-02-23`（7 天）；未插值。
- 日均记录数：最少 82、中位 106、最多 148 条。
- 产地缺失：15,289 行（21.04%）。
- 均价范围：0.3 ～ 260.5 元/斤。
- 价格关系异常（源数据 low>avg 或 high<avg）：5 行（如 2026-07-31 兰花 36/33/30、2025-03-31 百合 220/215/210），保留不改，报告中说明。
- 覆盖不足 30 天的品种：9 个，做长期排行时需设 `min_days` 阈值。

### 数据来源

- 北京新发地批发市场官网“价格行情”：http://www.xinfadi.com.cn/priceDetail.html
- 公开接口：`POST http://www.xinfadi.com.cn/getPriceData.html`（无需登录；按 `pubDateStartTime` / `pubDateEndTime` 闭区间查询，`limit` + `current` 分页）
- 采集方式：`scripts/fetch_xinfadi_range.py` 按月窗口、每页 1000 条、请求间隔 0.35 秒分页抓取；失败自动重试（抓取中遇到 3 次 503，均已重试成功）。2026-12-22 重新抓取 2025-01-01～2026-12-21，接口每月返回总数与去重后记录数逐月一致。

## 2. 清洗口径

`scripts/build_dataset.py` 执行，与参考数据集口径一致：

1. 只保留一级分类 `prodCat == "蔬菜"` 的记录（抓取阶段已筛选）；
2. 只保留 `unitInfo == "斤"` 的记录（其他单位 120 条“袋”不纳入）；
3. 价格字段转 float，缺失的最低/最高价用均价兜底；
4. 同一 `(date, product)` 的多规格/多产地报价聚合为一行：
   - `avg_price` = 各条报价 `avgPrice` 的算术平均（保留 3 位小数）
   - `low_price` = 各条最低价的最小值；`high_price` = 各条最高价的最大值
   - `n_records` = 参与聚合的原始报价条数
   - `origin` = 产地（接口 `place` 字段）合并去重，`/` 连接、排序
5. 丢弃均价 <= 0 或日期非法的记录；
6. 不做缺失日期插值，不剔除 5 行源数据价格关系异常记录（保留并标注）。

## 3. 与现成参考数据集交叉核对

- 参考数据：`data/xinfadi_veg_20260101_20260811.csv`，22,362 行，2026-01-01～2026-08-11，来自：
  https://github.com/George-liu-1102/Detection-and-Early-Warning-of-Vegetable-Wholesale-Price-Fluctuations
  （MIT License，Copyright (c) 2026 George-liu-1102；其 `data/veg_wholesale_xinfadi.csv` 与 `scripts/build_xinfadi_dataset.py`）。
- 核对结果（`scripts/validate_against_ready.py`）：
  - 共同主键 (date, product)：22,362 个；参考有本项目无 0 个；本项目有参考无 0 个；
  - 均价差值 ≤0.001 元/斤：22,362 / 22,362（其中 22,305 个完全一致到 1e-9，最大差 0.001，平均差 0.000003）；
  - `n_records`、`origin`、`low_price`、`high_price` 不一致均为 0。
  - 结论：**重合期逐项完全一致，抓取与清洗口径复现成功。**

## 4. 复现命令

```bash
# 1) 抓取 2025-01-01 ~ 2026-12-21 蔬菜原始报价（约 6 分钟；已抓过会跳过）
python scripts/fetch_xinfadi_range.py --start 2025-01-01 --end 2026-12-21

# 2) 清洗为日×品种主表，并合并原始报价
python scripts/build_dataset.py --start 2025-01-01 --end 2026-12-21

# 3) 质量检查 + 与参考数据集交叉核对
python scripts/validate_against_ready.py
```

脚本仅用 Python 标准库，无需 pandas / requests。

## 5. 已核查但未采用的数据

| 来源 | 内容 | 为什么没作为主数据 |
|---|---|---|
| https://github.com/xieli000/Xinfadi-Fruit-Price | 蔬菜日报价 CSV，2013-06-10 至 2016-05-05，约 11.1 万行 | 时间太旧 |
| https://github.com/L1nZzz166/xinfadi-price-crawler | 猪肉、牛肉、羊肉、禽蛋类 CSV，约 2026-06～2026-09 | 只有肉禽蛋，没有蔬菜 |
| https://github.com/froginwe11/agri-price-monitor_share | 宣称 2025-11～2026-10、170,181 条、1024 品种 | 仓库是付费展示，数据不公开 |
| 北京市公共数据开放平台“新发地批发市场 8 种‘当家菜’量价” | 8 个品种，含批发价格、交易量，页面 2026-12-22 更新 | 只有 8 个品种，需登录/userKey；可作成交量补充核验 |
| 农业农村部农产品批发价格 200 指数（https://pfsc.agri.cn/） | 全国加权价格指数（日/周/月） | 只有指数，无单品种明细；可用于外部对照 |
| Kaggle / Hugging Face | 未检索到新发地专门数据集 | 不能作为主数据 |

## 6. 引用格式（写入报告 2.1 与文末）

> 数据来源：北京新发地农产品批发市场公开价格行情（http://www.xinfadi.com.cn/priceDetail.html），采集时间 2026-12-22，时间范围 2025-01-01 至 2026-12-21。
> 初始清洗数据集与清洗口径参考：George-liu-1102. Detection and Early Warning of Vegetable Wholesale Price Fluctuations（GitHub，MIT License，https://github.com/George-liu-1102/Detection-and-Early-Warning-of-Vegetable-Wholesale-Price-Fluctuations）。本项目独立重新抓取 2025–2026 全量数据，并与之完成 22,362 行重合期交叉核对。

## 7. 口径局限（报告 5.2 必须写）

1. 单一市场（北京新发地）挂牌批发价，非全国均价、非零售价。
2. 无成交量/权重，日均价是同日各规格/产地报价的简单平均，**不是**官方“蔬菜加权平均价”。
3. 单位统一为元/斤，非“斤”报价（120 条“袋”）未纳入。
4. 春节休市共 15 天无报价，月度均值分母为有报价天数并披露；不插值。
5. 挂牌价存在 0.1 元取整、多日不调价；2025 年无 2024 基期，无法计算 2025 年同比。
6. 描述性统计，不做因果推断。
