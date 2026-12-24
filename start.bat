@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul 2>&1
title AI 数据分析工作台

cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUNBUFFERED=1"

set "PYTHON_EXE="
if exist "%~dp0.venv\Scripts\python.exe" (
    set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
) else (
    where python >nul 2>&1
    if !errorlevel! equ 0 (
        set "PYTHON_EXE=python"
    ) else (
        where py >nul 2>&1
        if !errorlevel! equ 0 (
            set "PYTHON_EXE=py"
        )
    )
)

if not defined PYTHON_EXE (
    echo ============================================================
    echo   [错误] 未检测到可用的 Python 运行环境
    echo   请先安装 Python 3.10+ 或创建项目虚拟环境 .venv
    echo ============================================================
    pause
    exit /b 1
)

echo ============================================================
echo   AI 数据分析工作台  ·  快速启动器 (start.bat)
echo ------------------------------------------------------------
echo   工作目录 : %~dp0
echo   运行环境 : %PYTHON_EXE%
echo   日志文件 : %~dp0logs\workbench.log
echo   提示     : 此终端将实时输出操作与分析进展，关闭窗口后自动结束
echo ============================================================
echo.

"%PYTHON_EXE%" -u "%~dp0workbench_qt.py" %*
set "EXIT_CODE=%errorlevel%"

echo.
if not "%EXIT_CODE%"=="0" (
    echo ============================================================
    echo   [异常退出] 退出码: %EXIT_CODE%
    echo   请查看上方日志或 %~dp0logs\workbench.log 排查原因。
    echo ============================================================
    pause
    exit /b %EXIT_CODE%
)

echo [退出] 工作台已正常关闭。
endlocal
exit /b 0
