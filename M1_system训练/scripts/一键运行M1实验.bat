@echo off
chcp 65001 >nul
REM ============================================================
REM 一键开始 M1 实验（双击运行即可）
REM
REM 用法：把本文件放到 F:\AI\lora-lab\ 下，双击运行。
REM 或者右键 -> 以管理员身份运行（一般不需要）。
REM
REM 它会自动：
REM   1. 训练 A/B 组 -> 合并 -> 测试
REM   2. 训练 C/D 组 -> 合并 -> 测试
REM   3. 生成汇总报告
REM
REM 中途停止：按 Ctrl+C，然后按 Y 确认。
REM ============================================================

setlocal
cd /d "%~dp0"

REM 关键：强制 Python 用 UTF-8 输出（否则打印 ♡ 会报 UnicodeEncodeError）
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1

echo ============================================
echo  M1 实验全自动执行
echo ============================================
echo.
echo 工作目录: %CD%
echo 预计耗时: 4 ~ 7 小时 (1000条数据)
echo.

REM 检查 PowerShell 脚本是否存在
if not exist "%~dp0run_all_m1.ps1" (
    echo [错误] 找不到 run_all_m1.ps1
    echo 请确认它和本文件在同一个目录下。
    echo.
    pause
    exit /b 1
)

echo 按任意键开始...
pause >nul

echo.
echo 正在启动...
echo.

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0run_all_m1.ps1"

echo.
echo ============================================
echo  执行结束
echo ============================================
echo.
echo 查看结果：
echo   日志目录: %CD%\m1_logs\
echo   测试报告: %CD%\m1_report_*.txt
echo   汇总报告: %CD%\m1_汇总报告.md
echo   执行状态: %CD%\m1_状态.txt
echo.

pause
endlocal