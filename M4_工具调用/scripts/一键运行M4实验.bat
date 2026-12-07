@echo off
chcp 65001 >nul
REM ============================================================
REM  M4 工具调用实验 · 一键运行
REM
REM  用法：放到 M4_工具调用\scripts\ 下双击运行
REM
REM  前提：7B 服务已在 8082 端口运行
REM     python serve_model.py --model qwen7b --port 8082
REM ============================================================

setlocal
cd /d "%~dp0"

set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
set PYTHON=F:\AI\lora-lab\.venv311\Scripts\python.exe

echo ============================================
echo  M4 工具调用实验
echo ============================================
echo.

if not exist "%PYTHON%" (
    echo [错误] 找不到 Python: %PYTHON%
    pause
    exit /b 1
)

REM 检查服务
echo 检查 8082 服务...
"%PYTHON%" -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8082/health', timeout=3); print('  服务在线')" 2>nul
if errorlevel 1 (
    echo.
    echo [错误] 8082 服务不可达
    echo 请先启动：
    echo   python "F:\DeepSeekProject\2026-11-27-本地AI训练入门\M5_服务化评测\scripts\serve_model.py" --model qwen7b --port 8082
    echo.
    pause
    exit /b 1
)

echo.
echo ============================================
echo  M4-1 最小可运行（单工具 calculator）
echo ============================================
echo.
"%PYTHON%" tool_loop.py --port 8082 --model qwen7b-base
echo.
echo 按任意键继续 M4-2...
pause >nul

echo.
echo ============================================
echo  M4-2 多工具选择（16 题）
echo ============================================
echo.
"%PYTHON%" test_selection.py --port 8082 --model qwen7b-base
echo.
echo 按任意键继续 M4-3...
pause >nul

echo.
echo ============================================
echo  M4-3 RAG 改造成工具（闲聊 vs 知识）
echo ============================================
echo.
"%PYTHON%" test_rag_tool.py --port 8082 --model qwen7b-base
echo.
echo 按任意键继续 M4-4...
pause >nul

echo.
echo ============================================
echo  M4-4 故障注入
echo ============================================
echo.
"%PYTHON%" test_failure.py --port 8082 --model qwen7b-base --slow 3
echo.
echo 按任意键继续 M4-5...
pause >nul

echo.
echo ============================================
echo  M4-5 多轮工具调用
echo ============================================
echo.
"%PYTHON%" test_multi.py --port 8082 --model qwen7b-base
echo.
echo 按任意键继续 M4-6...
pause >nul

echo.
echo ============================================
echo  M4-6 三方案对比（较慢，约 15 分钟）
echo ============================================
echo.
"%PYTHON%" eval_compare.py --port 8082 --model qwen7b-base

echo.
echo ============================================
echo  全部完成
echo ============================================
echo.
echo 结果文件：
echo   F:\DeepSeekProject\2026-11-27-本地AI训练入门\M4_工具调用\结果\
echo.
pause
endlocal