#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按指导书第 5 节组装最终交付文件夹（不包含虚拟环境、缓存、月度中间分块与开发期临时文件）。"""

from __future__ import annotations

import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DELIVER_ROOT = ROOT.parent / "提交"
DELIVER = DELIVER_ROOT / "第66组-Python大数据-菜价罗盘"
SRC_DIR = DELIVER / "01 项目源文件"

VIDEO_TXT = """B站视频链接：（录制并上传后替换本行；请勿填写虚假链接）

建议视频标题：【Python大数据分析】菜价罗盘——新发地蔬菜价格波动分析与采购参考智能体

视频要求：
- 时长 5～8 分钟；由一名成员录屏讲解即可，无需出镜；
- 展示智能体调用工具的过程与输出的图表；
- 解释主要发现，并演示一个关键数字的核对过程（见 01 项目源文件/scripts/recompute_key_number.py）；
- 完成后上传 B 站，把视频链接替换本文件第一行，并删除本说明或保留作为备注均可。

讲稿与录屏清单：01 项目源文件/data/output/视频讲稿与录屏清单.md
录制前检查清单：01 项目源文件/README.md 第 6 节
提示：故意虚假填写视频链接违反课程“不得伪造运行结果”的要求，请务必上传后再填写。
"""


def ignore_data(dir_path: str, names):
    """拷贝 data 时忽略月度原始分块（中间产物，合并后的原始 JSONL 已保留）。"""
    ignored = []
    for n in names:
        if n in {"__pycache__", ".pytest_cache"}:
            ignored.append(n)
        if n.endswith(".miora"):  # 预览面板生成的元数据旁文件，不属于项目内容
            ignored.append(n)
        if Path(dir_path).name == "raw" and n == "monthly":
            ignored.append(n)
        if Path(dir_path).name == "output" and n == "logs":  # 运行期诊断日志不属于交付物
            ignored.append(n)
    return ignored


def ignore_report(dir_path: str, names):
    ignored = []
    for n in names:
        if n in {"_preview", "__pycache__"}:
            ignored.append(n)
        if n == "菜价罗盘_项目分析报告.pdf":  # 成品 PDF 只在交付顶层保留一份（02 项目分析报告.pdf）
            ignored.append(n)
    return ignored


def ignore_notebooks(dir_path: str, names):
    """拷贝 notebooks 时忽略 Jupyter 检查点缓存。"""
    ignored = []
    for n in names:
        if n in {".ipynb_checkpoints", "__pycache__"}:
            ignored.append(n)
    return ignored


def copytree(src: Path, dst: Path, ignore=None):
    shutil.copytree(src, dst, ignore=ignore)


def main() -> int:
    if DELIVER.exists():
        shutil.rmtree(DELIVER)
    SRC_DIR.mkdir(parents=True, exist_ok=True)

    # 1) 核心程序与说明
    for f in ["app.py", "agent.py", "tools.py", "requirements.txt", "README.md", "启动.bat", ".env.example"]:
        shutil.copyfile(ROOT / f, SRC_DIR / f)

    # 2) 界面、审计 notebook、测试、脚本
    copytree(ROOT / "ui", SRC_DIR / "ui")
    if (ROOT / "notebooks").exists():
        copytree(ROOT / "notebooks", SRC_DIR / "notebooks", ignore=ignore_notebooks)
    copytree(ROOT / "tests", SRC_DIR / "tests")
    scripts_dst = SRC_DIR / "scripts"
    scripts_dst.mkdir(exist_ok=True)
    for f in ["fetch_xinfadi_range.py", "build_dataset.py", "validate_against_ready.py",
              "recompute_key_number.py", "run_required_questions.py", "generate_report_assets.py",
              "build_audit_notebook.py", "e2e_ui_playwright.py", "run_live_verification.py"]:
        if (ROOT / "scripts" / f).exists():
            shutil.copyfile(ROOT / "scripts" / f, scripts_dst / f)

    # 3) 数据与输出（排除月度中间分块与缓存）
    copytree(ROOT / "data", SRC_DIR / "data", ignore=ignore_data)

    # 4) 报告源文件（便于继续修改）
    copytree(ROOT / "report", SRC_DIR / "report", ignore=ignore_report)

    # 5) 指导书要求的顶层三项
    shutil.copyfile(ROOT / "report" / "菜价罗盘_项目分析报告.pdf", DELIVER / "02 项目分析报告.pdf")
    (DELIVER / "03 项目演示视频.txt").write_text(VIDEO_TXT, encoding="utf-8")

    # 6) 清理任何可能混入的缓存
    for p in DELIVER.rglob("__pycache__"):
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
    for p in DELIVER.rglob(".pytest_cache"):
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
    for p in DELIVER.rglob("*.pyc"):
        try:
            p.unlink()
        except OSError:
            pass

    # 7) 统计
    files = [p for p in DELIVER.rglob("*") if p.is_file()]
    total = sum(p.stat().st_size for p in files)
    print(f"delivery: {DELIVER}")
    print(f"files: {len(files)}, total: {total/1024/1024:.1f} MB")
    for p in sorted(DELIVER.iterdir()):
        print("  -", p.name, "(dir)" if p.is_dir() else f"({p.stat().st_size/1024:.0f} KB)")

    # 8) 重新打包 ZIP（顶层为交付文件夹）
    zip_path = DELIVER_ROOT / f"{DELIVER.name}.zip"
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for p in sorted(files):
            zf.write(p, p.relative_to(DELIVER_ROOT).as_posix())
    print(f"zip: {zip_path} ({zip_path.stat().st_size/1024/1024:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
