#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按月份窗口抓取北京新发地市场公开价格行情（蔬菜原始报价）。

数据来源：
    新发地官网价格行情 http://www.xinfadi.com.cn/priceDetail.html
    公开接口 POST http://www.xinfadi.com.cn/getPriceData.html

设计要点：
    1. 接口按 pubDateStartTime / pubDateEndTime 闭区间查询，limit + current 分页；
    2. 按月分段抓取，逐页请求，默认每页 1000 条、每次请求间隔 0.35 秒；
    3. 失败自动重试（最长 6 次，退避等待），中断后重跑会跳过已完成的月份；
    4. 只保存“蔬菜”类原始报价，字段精简为 11 个，便于追溯且控制文件体积；
    5. 每个月写一个 JSONL 文件 + 一个 meta.json，全部完成后可重复运行做增量补抓。

用法：
    python scripts/fetch_xinfadi_range.py --start 2025-01-01 --end 2026-12-21
"""

import argparse
import calendar
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime
from pathlib import Path

API_URL = "http://www.xinfadi.com.cn/getPriceData.html"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)
KEEP_FIELDS = [
    "id", "prodName", "prodCat", "prodPcat",
    "lowPrice", "highPrice", "avgPrice",
    "unitInfo", "place", "specInfo", "pubDate",
]


def parse_date(s: str) -> date:
    return datetime.strptime(s, "%Y-%m-%d").date()


def month_windows(start: date, end: date):
    """按自然月切分日期区间，返回 (year, month, window_start, window_end)。"""
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        last_day = calendar.monthrange(y, m)[1]
        w_start = max(start, date(y, m, 1))
        w_end = min(end, date(y, m, last_day))
        yield y, m, w_start, w_end
        m += 1
        if m == 13:
            y, m = y + 1, 1


def post_page(start: str, end: str, limit: int, current: int, timeout: int = 60) -> dict:
    """请求一页数据，带重试。"""
    body = urllib.parse.urlencode({
        "limit": limit,
        "current": current,
        "pubDateStartTime": start,
        "pubDateEndTime": end,
        "prodPcatid": "",
        "prodCatid": "",
        "prodName": "",
    }).encode("utf-8")
    last_err = None
    for attempt in range(1, 7):
        try:
            req = urllib.request.Request(API_URL, data=body, method="POST")
            req.add_header("Content-Type", "application/x-www-form-urlencoded")
            req.add_header("User-Agent", UA)
            req.add_header("Referer", "https://www.xinfadi.com.cn/priceDetail.html")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            wait = min(3 * attempt, 15)
            print(f"    [retry {attempt}/6] page={current} {exc!r}, wait {wait}s", flush=True)
            time.sleep(wait)
    raise RuntimeError(f"请求失败（已重试 6 次）: {last_err!r}")


def record_key(r: dict):
    """用于去重的稳定键：优先用接口 id，没有 id 时用字段组合。"""
    rid = r.get("id")
    if rid is not None:
        return ("id", rid)
    return (
        "composite",
        r.get("pubDate"), r.get("prodName"), r.get("prodPcat"),
        r.get("lowPrice"), r.get("highPrice"), r.get("avgPrice"),
        r.get("place"), r.get("specInfo"), r.get("unitInfo"),
    )


def fetch_month(y: int, m: int, w_start: date, w_end: date, limit: int, sleep_s: float,
                out_dir: Path) -> dict:
    """抓取一个月份窗口并写入 JSONL + meta；已完成则直接跳过。"""
    tag = f"{y:04d}-{m:02d}"
    chunk_path = out_dir / f"xinfadi_veg_{tag}.jsonl"
    meta_path = out_dir / f"xinfadi_veg_{tag}.meta.json"

    # 断点续跑：meta 完整且文件行数一致则跳过
    if meta_path.exists() and chunk_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            with chunk_path.open("r", encoding="utf-8") as f:
                n_lines = sum(1 for line in f if line.strip())
            if meta.get("status") == "ok" and meta.get("n_veg_saved") == n_lines:
                print(f"[skip] {tag}: {n_lines} 条蔬菜报价（已完成）", flush=True)
                return meta
        except Exception:  # noqa: BLE001
            pass

    start_s = w_start.strftime("%Y/%m/%d")
    end_s = w_end.strftime("%Y/%m/%d")
    print(f"[fetch] {tag}: {start_s} ~ {end_s}", flush=True)

    first = post_page(start_s, end_s, limit, 1)
    total = int(first.get("count") or 0)
    pages = max(1, (total + limit - 1) // limit)
    print(f"    api_count={total}, pages={pages}", flush=True)

    all_ids = set()          # 全部品类去重键（用于核对接口 total）
    fetched_rows = 0         # 全部品类累计行数（含分页重复）
    veg_records = {}         # 蔬菜记录，按去重键保存
    page_lists = [first.get("list") or []]
    for p in range(2, pages + 1):
        time.sleep(sleep_s)
        resp = post_page(start_s, end_s, limit, p)
        page_lists.append(resp.get("list") or [])
        if p % 5 == 0 or p == pages:
            print(f"    page {p}/{pages}", flush=True)

    for lst in page_lists:
        for r in lst:
            fetched_rows += 1
            all_ids.add(record_key(r))
            if r.get("prodCat") == "蔬菜":
                veg_records[record_key(r)] = {k: r.get(k) for k in KEEP_FIELDS}

    # 按月写入临时文件后再原子替换，避免中断留下半截文件
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = chunk_path.with_suffix(".jsonl.tmp")
    with tmp_path.open("w", encoding="utf-8") as f:
        for key in sorted(veg_records, key=lambda k: str(k)):
            f.write(json.dumps(veg_records[key], ensure_ascii=False) + "\n")
    os.replace(tmp_path, chunk_path)

    meta = {
        "month": tag,
        "window_start": w_start.isoformat(),
        "window_end": w_end.isoformat(),
        "api_count_all_categories": total,
        "pages": pages,
        "fetched_rows_all_categories": fetched_rows,
        "unique_rows_all_categories": len(all_ids),
        "n_veg_saved": len(veg_records),
        "status": "ok",
        "saved_at": datetime.now().isoformat(timespec="seconds"),
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    diff = total - len(all_ids)
    flag = "" if diff == 0 else f" [WARN: unique比api_count少 {diff}]"
    print(f"    saved veg={len(veg_records)} rows (all unique={len(all_ids)}/{total}){flag}", flush=True)
    return meta


def main() -> int:
    parser = argparse.ArgumentParser(description="抓取新发地蔬菜原始报价（按月份分页）")
    parser.add_argument("--start", default="2025-01-01", help="开始日期 YYYY-MM-DD")
    parser.add_argument("--end", default="2026-12-21", help="结束日期 YYYY-MM-DD")
    parser.add_argument("--limit", type=int, default=1000, help="每页条数")
    parser.add_argument("--sleep", type=float, default=0.35, help="每次请求间隔秒数")
    parser.add_argument("--out", default=None, help="输出目录，默认 data/raw/monthly")
    args = parser.parse_args()

    root = Path(__file__).resolve().parents[1]
    out_dir = Path(args.out) if args.out else root / "data" / "raw" / "monthly"
    start = parse_date(args.start)
    end = parse_date(args.end)

    total_veg = 0
    t0 = time.time()
    for y, m, ws, we in month_windows(start, end):
        meta = fetch_month(y, m, ws, we, args.limit, args.sleep, out_dir)
        total_veg += int(meta.get("n_veg_saved", 0))
    print(f"\nDONE: {start} ~ {end}, 蔬菜原始记录累计 {total_veg} 条，用时 {time.time()-t0:.1f}s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
