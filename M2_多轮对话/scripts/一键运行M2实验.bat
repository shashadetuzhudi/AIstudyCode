@echo off
chcp 65001 >nul
REM ============================================================
REM  M2 多轮对话实验 · 一键运行
REM
REM  用法：放到 F:\AI\lora-lab\ 下，双击运行
REM
REM  会依次跑：
REM    1. 自动测试（风格持久性、上下文截断、话题跳跃、指令跟随）
REM    2. 对比实验（单轮 vs 多轮）
REM
REM  注意：这个脚本不会训练，只用 M1 训练好的模型。
REM        预计耗时 20~40 分钟（取决于 CPU）。
REM ============================================================

setlocal
cd /d "%~dp0"

set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1

echo ============================================
echo  M2 多轮对话实验
echo ============================================
echo.
echo 工作目录: %CD%
echo 预计耗时: 20 ~ 40 分钟
echo.

set PYTHON=%CD%\.venv311\Scripts\python.exe

if not exist "%PYTHON%" (
    echo [错误] 找不到 Python: %PYTHON%
    echo 请确认 .venv311 存在。
    pause
    exit /b 1
)

REM 检查模型
if not exist "%CD%\merged-m1-sys" (
    echo [错误] 找不到模型: %CD%\merged-m1-sys
    echo 请先跑完 M1 实验。
    pause
    exit /b 1
)

REM 检查脚本
set MISSING=0
for %%F in (chat_session.py run_tests.py compare_context.py) do (
    if not exist "%CD%\%%F" (
        echo [错误] 找不到脚本: %%F
        set MISSING=1
    )
)
if %MISSING%==1 (
    echo.
    echo 请先把 M2 的脚本复制到 %CD%
    pause
    exit /b 1
)

echo 前置检查通过。
echo.
echo 按任意键开始...
pause >nul
echo.

REM ============================================================
REM 1. 自动测试
REM ============================================================
echo ============================================
echo  第一部分：自动测试
echo ============================================
echo.

"%PYTHON%" run_tests.py --threads 6
if errorlevel 1 (
    echo.
    echo [警告] 测试过程中出现错误，请检查上面的输出
    echo.
)

REM ============================================================
REM 2. 对比实验
REM ============================================================
echo.
echo ============================================
echo  第二部分：单轮 vs 多轮对比
echo ============================================
echo.

"%PYTHON%" compare_context.py --threads 6
if errorlevel 1 (
    echo.
    echo [警告] 对比实验出现错误
    echo.
)

echo.
echo ============================================
echo  全部完成
echo ============================================
echo.
echo 结果文件：
echo   F:\DeepSeekProject\2026-11-27-本地AI训练入门\M2_多轮对话\结果\
echo.
echo 想手动聊天试试：
echo   "%PYTHON%" chat_cli.py --model sys --system on
echo.

pause
endlocal