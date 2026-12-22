@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title 菜价罗盘 · 新发地蔬菜价格分析智能体

rem ============================================================
rem  菜价罗盘 Windows 一键启动脚本
rem  1. 自动寻找可用的 Python 3（跳过 Microsoft Store 的空壳 python）
rem  2. 缺少 matplotlib 时自动安装 requirements.txt
rem  3. 启动本地 Web 界面，随后自动打开浏览器
rem ============================================================

set "PY="

rem --- 方式一：Windows 官方 py 启动器（推荐，不受 PATH 中商店占位程序影响）---
py -3 -c "import sys" >nul 2>nul
if not errorlevel 1 set "PY=py -3"

rem --- 方式二：PATH 中的 python（必须真的能运行才算）---
if not defined PY (
    python -c "import sys" >nul 2>nul
    if not errorlevel 1 set "PY=python"
)

rem --- 方式三：常见安装目录 ---
if not defined PY (
    for %%D in ("%LOCALAPPDATA%\Programs\Python" "%ProgramFiles%" "C:/") do (
        for /d %%S in ("%%~D\Python3*") do (
            if not defined PY if exist "%%~S\python.exe" (
                "%%~S\python.exe" -c "import sys" >nul 2>nul
                if not errorlevel 1 set PY="%%~S\python.exe"
            )
        )
    )
)

if not defined PY (
    echo.
    echo [错误] 没有找到可用的 Python 3。
    echo 请先安装 Python 3.10 或更高版本，安装时勾选 "Add python.exe to PATH"，
    echo 装好后重新双击本文件即可。
    echo.
    pause
    exit /b 1
)

echo.
echo 使用的 Python：
%PY% --version
echo.

rem --- 缺少 matplotlib 时自动安装依赖 ---
%PY% -c "import matplotlib" >nul 2>nul
if errorlevel 1 (
    echo [提示] 首次运行，正在安装依赖 matplotlib，请稍候...
    %PY% -m pip install -r requirements.txt
    if errorlevel 1 (
        echo.
        echo [错误] 依赖安装失败，请检查网络后重试，或手动执行：
        echo        %PY% -m pip install -r requirements.txt
        echo.
        pause
        exit /b 1
    )
    echo 依赖安装完成。
    echo.
)

echo 正在启动 菜价罗盘，浏览器会自动打开 http://127.0.0.1:8765/
echo 使用期间请不要关闭本窗口；结束时按 Ctrl+C 或直接关闭本窗口。
echo.
%PY% app.py
echo.
echo 服务已停止（如上方有报错信息，请截图反馈给组内负责同学）。
pause
