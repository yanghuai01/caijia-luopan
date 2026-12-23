#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把按月抓取的蔬菜原始报价清洗为“日 × 品种”分析表。

清洗口径（与参考数据集保持一致，便于交叉核对）：
    1. 只保留一级分类为“蔬菜”的记录（抓取阶段已筛选）；
    2. 只保留 unitInfo == "斤" 的记录；
    3. 价格字段转 float，缺失的最低/最高价用均价兜底；
    4. 同一 (date, product) 的多规格/多产地报价聚合为一行：
       均价取均值（保留 3 位小数），最低价取最小，最高价取最大，产地合并去重；
    5. 丢弃均价 <= 0 的记录。

输入（二选一，自动选择）：
    - data/raw/monthly/xinfadi_veg_YYYY-MM.jsonl（逐月原始蔬菜报价，开发目录使用）；
    - data/raw/xinfadi_veg_quotes_<start>_<end>.jsonl（已合并去重的原始报价，提交包仅保留这一份）。
输出：
    - data/xinfadi_veg_daily_2025-01-01_2026-12-21.csv  （清洗后的日度品种表）
    - data/raw/xinfadi_veg_quotes_2025-01-01_2026-12-21.jsonl（合并去重后的原始蔬菜报价）
    - data/build_summary.json（清洗摘要）

用法：
    python scripts/build_dataset.py --start 2025-01-01 --end 2026-12-21
"""

import argparse
import csv
import json
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path


def parse_date(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%d")


def to_float(value, fallback=None):
    if value is None or str(value).strip() == "":
        return fallback
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


def format_num(x: float) -> str:
    """去掉多余的 0，同时最多保留 3 位小数。"""
    return f"{round(float(x), 3):.3f}".rstrip("0").rstrip(".")


def main() -> int:
    parser = argparse.ArgumentParser(description="清洗新发地蔬菜原始报价")
    parser.add_argument("--start", default="2025-01-01")
    parser.add_argument("--end", default="2026-12-21")
    parser.add_argument("--monthly-dir", default=None)
    parser.add_argument("--raw-in", default=None, help="合并后的原始 JSONL；当没有月度分块时读取它")
    parser.add_argument("--out", default=None)
    parser.add_argument("--raw-out", default=None)
    parser.add_argument("--summary-out", default=None)
    args = parser.parse_args()

    root = Path(__file__).resolve().parents[1]
    monthly_dir = Path(args.monthly_dir) if args.monthly_dir else root / "data" / "raw" / "monthly"
    out_path = Path(args.out) if args.out else root / "data" / f"xinfadi_veg_daily_{args.start}_{args.end}.csv"
    raw_out = Path(args.raw_out) if args.raw_out else root / "data" / "raw" / f"xinfadi_veg_quotes_{args.start}_{args.end}.jsonl"
    summary_out = Path(args.summary_out) if args.summary_out else root / "data" / "build_summary.json"

    raw_in = Path(args.raw_in) if args.raw_in else root / "data" / "raw" / f"xinfadi_veg_quotes_{args.start}_{args.end}.jsonl"

    start_d = parse_date(args.start).date()
    end_d = parse_date(args.end).date()
    chunks = sorted(monthly_dir.glob("xinfadi_veg_????-??.jsonl"))
    if chunks:
        input_files = chunks
        input_mode = "monthly_chunks"
    elif raw_in.exists():
        # 提交包不包含 data/raw/monthly/ 中间分块，回退到已合并的原始 JSONL，保证可离线复现
        input_files = [raw_in]
        input_mode = "merged_jsonl"
    else:
        print(
            f"未找到月度文件（{monthly_dir}/xinfadi_veg_YYYY-MM.jsonl），"
            f"也未找到合并原始文件（{raw_in}）", file=sys.stderr
        )
        return 1

    # 合并所有原始记录，按接口 id 全局去重
    raw = {}
    duplicate_ids = 0
    for path in input_files:
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                r = json.loads(line)
                rid = r.get("id")
                key = ("id", rid) if rid is not None else (
                    "composite", r.get("pubDate"), r.get("prodName"), r.get("prodPcat"),
                    r.get("lowPrice"), r.get("highPrice"), r.get("avgPrice"),
                    r.get("place"), r.get("specInfo"), r.get("unitInfo"),
                )
                if key in raw:
                    duplicate_ids += 1
                    continue
                raw[key] = r

    # 基础统计（全部蔬菜原始记录）
    unit_counter = Counter(str(r.get("unitInfo")) for r in raw.values())
    cat_counter = Counter(str(r.get("prodCat")) for r in raw.values())
    raw_dates = sorted({str(r.get("pubDate", ""))[:10] for r in raw.values() if r.get("pubDate")})

    # 过滤与聚合
    groups = defaultdict(list)
    kept = 0
    dropped_unit = 0
    dropped_bad_price = 0
    for r in raw.values():
        if r.get("prodCat") != "蔬菜":
            continue
        if r.get("unitInfo") != "斤":
            dropped_unit += 1
            continue
        date_str = str(r.get("pubDate", ""))[:10]
        try:
            d = parse_date(date_str).date()
        except ValueError:
            dropped_bad_price += 1
            continue
        if d < start_d or d > end_d:
            continue
        avg = to_float(r.get("avgPrice"))
        if avg is None or avg <= 0:
            dropped_bad_price += 1
            continue
        low = to_float(r.get("lowPrice"), avg)
        high = to_float(r.get("highPrice"), avg)
        groups[(date_str, str(r.get("prodName") or "").strip())].append({
            "avg": avg,
            "low": low,
            "high": high,
            "origin": str(r.get("place") or "").strip(),
        })
        kept += 1

    rows = []
    for (date_str, product), vals in groups.items():
        avg_price = sum(v["avg"] for v in vals) / len(vals)
        origins = "/".join(sorted({v["origin"] for v in vals if v["origin"]}))
        rows.append({
            "date": date_str,
            "product": product,
            "avg_price": round(avg_price, 3),
            "low_price": min(v["low"] for v in vals),
            "high_price": max(v["high"] for v in vals),
            "n_records": len(vals),
            "origin": origins,
        })
    rows.sort(key=lambda r: (r["product"], r["date"]))

    # 写清洗后的日度品种表
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "product", "avg_price", "low_price", "high_price", "n_records", "origin"])
        for r in rows:
            w.writerow([
                r["date"], r["product"], format_num(r["avg_price"]),
                format_num(r["low_price"]), format_num(r["high_price"]),
                r["n_records"], r["origin"],
            ])

    # 写合并去重后的原始蔬菜报价（按日期、id 排序）；输入本身就是该文件时无需重写
    same_as_input = input_mode == "merged_jsonl" and raw_in.resolve() == raw_out.resolve()
    if not same_as_input:
        raw_out.parent.mkdir(parents=True, exist_ok=True)
        raw_sorted = sorted(raw.values(), key=lambda r: (str(r.get("pubDate", "")), str(r.get("id", ""))))
        with raw_out.open("w", encoding="utf-8") as f:
            for r in raw_sorted:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    # 清洗摘要
    dates = sorted({r["date"] for r in rows})
    all_dates = []
    cur = start_d
    while cur <= end_d:
        all_dates.append(cur.isoformat())
        cur += timedelta(days=1)
    missing_dates = [d for d in all_dates if d not in set(dates)]
    products = sorted({r["product"] for r in rows})
    daily_counts = Counter(r["date"] for r in rows)
    per_product_days = Counter(r["product"] for r in rows)
    price_relation_bad = sum(1 for r in rows if r["low_price"] > r["avg_price"] + 1e-9 or r["high_price"] < r["avg_price"] - 1e-9)

    def rel_path(p: Path) -> str:
        try:
            return p.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            return p.as_posix()

    summary = {
        "date_range": [args.start, args.end],
        "input_mode": input_mode,
        "monthly_chunks": len(chunks),
        "raw_veg_records": len(raw),
        "raw_duplicate_ids_removed": duplicate_ids,
        "raw_units": dict(unit_counter),
        "raw_categories": dict(cat_counter),
        "filtered_out_non_jin": dropped_unit,
        "filtered_out_bad_price_or_date": dropped_bad_price,
        "kept_quotes": kept,
        "daily_rows": len(rows),
        "n_products": len(products),
        "n_dates_with_data": len(dates),
        "first_date": dates[0] if dates else None,
        "last_date": dates[-1] if dates else None,
        "missing_dates_count": len(missing_dates),
        "missing_dates": missing_dates,
        "daily_rows_min": min(daily_counts.values()) if daily_counts else 0,
        "daily_rows_median": statistics.median(daily_counts.values()) if daily_counts else 0,
        "daily_rows_max": max(daily_counts.values()) if daily_counts else 0,
        "origin_missing_rows": sum(1 for r in rows if not r["origin"]),
        "origin_missing_pct": round(sum(1 for r in rows if not r["origin"]) / len(rows) * 100, 2) if rows else 0,
        "avg_price_min_yuan_per_jin": min((r["avg_price"] for r in rows), default=None),
        "avg_price_max_yuan_per_jin": max((r["avg_price"] for r in rows), default=None),
        "low_gt_avg_or_high_lt_avg_rows": price_relation_bad,
        "top15_products_by_days": per_product_days.most_common(15),
        "products_under_30_days": sum(1 for v in per_product_days.values() if v < 30),
        "out_csv": rel_path(out_path),
        "raw_out": rel_path(raw_out),
    }
    summary_out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"输入模式: {input_mode}（{len(input_files)} 个文件）")
    print(f"原始蔬菜报价: {len(raw)} 条（去重 {duplicate_ids}）")
    print(f"保留单位=斤报价: {kept} 条；过滤非斤 {dropped_unit} 条；异常价格/日期 {dropped_bad_price} 条")
    print(f"清洗后日×品种行数: {len(rows)}；品种数: {len(products)}；有报价日期: {len(dates)} 天")
    print(f"日期范围: {dates[0] if dates else None} ~ {dates[-1] if dates else None}")
    print(f"缺失日期: {len(missing_dates)} 天")
    print(f"输出: {out_path}")
    print(f"输出: {raw_out}")
    print(f"输出: {summary_out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
