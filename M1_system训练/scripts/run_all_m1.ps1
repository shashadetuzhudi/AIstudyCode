# run_all_m1.ps1 —— M1 实验全自动执行脚本
#
# 作用：自动跑完 A/B/C/D 四组实验的全部流程：
#   1. 训练 A/B 组（不带 system）
#   2. 合并 A/B 组
#   3. 测试 A/B 组
#   4. 训练 C/D 组（带 system）
#   5. 合并 C/D 组
#   6. 测试 C/D 组
#   7. 汇总四份报告到一份
#   8. 全部日志落盘，出错时记录错误并继续
#
# 用法：
#   在你机器上打开 PowerShell，执行：
#     Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
#     F:\AI\lora-lab\run_all_m1.ps1
#
#   或者直接：
#     pwsh -ExecutionPolicy Bypass -File F:\AI\lora-lab\run_all_m1.ps1
#
# 预计耗时：1.5 ~ 2.5 小时（取决于 CPU 速度）
#
# 产物：
#   F:\AI\lora-lab\m1_logs\           —— 每一步的完整日志
#   F:\AI\lora-lab\m1_report_*.txt    —— 四份测试报告
#   F:\AI\lora-lab\m1_汇总报告.md      —— 四组合并后的汇总
#   F:\AI\lora-lab\m1_状态.txt         —— 执行进度和结果汇总
#
# 中途想停：Ctrl+C

# ============================================================
# 配置
# ============================================================
$ErrorActionPreference = "Continue"
$ProgressPreference = "SilentlyContinue"

# 关键：强制 Python 用 UTF-8 输出，否则打印 ♡ 会报 UnicodeEncodeError
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"
# 让控制台显示 UTF-8
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

$WorkingDir = "F:\AI\lora-lab"
$LogDir = Join-Path $WorkingDir "m1_logs"
$StatusFile = Join-Path $WorkingDir "m1_状态.txt"
$Python = Join-Path $WorkingDir ".venv311\Scripts\python.exe"

# 记录开始时间
$StartTime = Get-Date

# ============================================================
# 工具函数
# ============================================================
function Write-Status {
    param([string]$Message, [string]$Level = "INFO")
    $ts = Get-Date -Format "HH:mm:ss"
    $line = "[$ts][$Level] $Message"
    Write-Host $line
    $line | Out-File -FilePath $StatusFile -Append -Encoding utf8
}

function Run-Step {
    param(
        [string]$Name,
        [string]$LogFile,
        [string[]]$Arguments
    )

    Write-Status "开始: $Name"
    $stepStart = Get-Date

    # 执行命令，输出同时写到日志和屏幕
    # 注意：先清空 $LASTEXITCODE，避免沿用上一条命令的退出码造成误判
    $global:LASTEXITCODE = 0
    $processFailed = $false

    try {
        & $Python @Arguments 2>&1 | Tee-Object -FilePath $LogFile
        $exitCode = $LASTEXITCODE
        if ($null -eq $exitCode) { $exitCode = 0 }
    }
    catch {
        # 程序根本无法启动（路径错误、不是有效可执行文件等）
        $processFailed = $true
        $exitCode = -1
        Write-Host ("[ERROR] 命令执行异常: " + $_.Exception.Message) -ForegroundColor Red
    }

    $elapsed = (Get-Date) - $stepStart
    $mins = [math]::Round($elapsed.TotalMinutes, 1)

    # 额外判断：日志里出现典型 Python 报错，也视为失败
    $errorInLog = $false
    if (Test-Path $LogFile) {
        $tail = Get-Content $LogFile -Tail 20 -ErrorAction SilentlyContinue
        if ($tail -match "Traceback \(most recent call last\)|ModuleNotFoundError|FileNotFoundError|MemoryError") {
            $errorInLog = $true
        }
    }

    if (($exitCode -eq 0) -and (-not $processFailed) -and (-not $errorInLog)) {
        Write-Status "完成: $Name (耗时 $mins 分钟)" "OK"
        return $true
    }

    Write-Status "失败: $Name (退出码 $exitCode, 耗时 $mins 分钟)" "FAIL"
    if ($errorInLog) {
        Write-Status "  日志末尾检测到 Python 报错，详见 $LogFile" "FAIL"
    }
    return $false
}

# ============================================================
# 前置检查
# ============================================================
Write-Status "=========================================="
Write-Status "M1 实验全自动执行"
Write-Status "=========================================="

# 检查工作目录
if (-not (Test-Path $WorkingDir)) {
    Write-Status "工作目录不存在：$WorkingDir" "FAIL"
    exit 1
}

# 检查 Python
if (-not (Test-Path $Python)) {
    Write-Status "找不到 Python：$Python" "FAIL"
    Write-Status "请确认 .venv311 存在且路径正确" "FAIL"
    exit 1
}

# 建日志目录
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
Write-Status "日志目录：$LogDir"

# 检查脚本
$scripts = @("train_m1.py", "merge_m1.py", "test_m1.py")
foreach ($s in $scripts) {
    $p = Join-Path $WorkingDir $s
    if (-not (Test-Path $p)) {
        Write-Status "找不到脚本：$p" "FAIL"
        Write-Status "请先把 M1_system实验\scripts\ 下的脚本复制到 $WorkingDir" "FAIL"
        exit 1
    }
}
Write-Status "脚本检查通过"

# 检查数据
$dataDir = Join-Path $WorkingDir "data\m1"
$dataFiles = @("zakou_security_1000_base.jsonl", "zakou_security_1000_sys.jsonl")
foreach ($f in $dataFiles) {
    $p = Join-Path $dataDir $f
    if (-not (Test-Path $p)) {
        Write-Status "找不到数据：$p" "FAIL"
        Write-Status "请先把数据复制到 $dataDir" "FAIL"
        exit 1
    }
}
Write-Status "数据检查通过"

# 检查基座模型
$baseModel = "F:\AI\models\Qwen2.5-0.5B-Instruct"
if (-not (Test-Path $baseModel)) {
    Write-Status "找不到基座模型：$baseModel" "FAIL"
    exit 1
}
Write-Status "基座模型检查通过"

Write-Status ""
Write-Status "前置检查全部通过，开始执行"
Write-Status ""

# ============================================================
# 第一阶段：A/B 组（不带 system 训练）
# ============================================================
Write-Status "=========================================="
Write-Status "阶段 1/2：A/B 组（训练时不带 system）"
Write-Status "=========================================="

$ok = Run-Step -Name "训练 A/B 组" `
    -LogFile (Join-Path $LogDir "1_train_nosys.log") `
    -Arguments @("train_m1.py", "--mode", "nosys")

if (-not $ok) {
    Write-Status "A/B 组训练失败，跳过后续 A/B 步骤" "WARN"
}
else {
    $ok = Run-Step -Name "合并 A/B 组" `
        -LogFile (Join-Path $LogDir "2_merge_nosys.log") `
        -Arguments @("merge_m1.py", "--mode", "nosys")

    if ($ok) {
        Run-Step -Name "测试 A 组（训练无+推理无）" `
            -LogFile (Join-Path $LogDir "3_test_A.log") `
            -Arguments @("test_m1.py", "--model", "nosys", "--system", "none") | Out-Null

        Run-Step -Name "测试 B 组（训练无+推理有）" `
            -LogFile (Join-Path $LogDir "4_test_B.log") `
            -Arguments @("test_m1.py", "--model", "nosys", "--system", "sec") | Out-Null
    }
}

# ============================================================
# 第二阶段：C/D 组（带 system 训练）
# ============================================================
Write-Status ""
Write-Status "=========================================="
Write-Status "阶段 2/2：C/D 组（训练时带 system）"
Write-Status "=========================================="

$ok = Run-Step -Name "训练 C/D 组" `
    -LogFile (Join-Path $LogDir "5_train_sys.log") `
    -Arguments @("train_m1.py", "--mode", "sys")

if (-not $ok) {
    Write-Status "C/D 组训练失败，跳过后续 C/D 步骤" "WARN"
}
else {
    $ok = Run-Step -Name "合并 C/D 组" `
        -LogFile (Join-Path $LogDir "6_merge_sys.log") `
        -Arguments @("merge_m1.py", "--mode", "sys")

    if ($ok) {
        Run-Step -Name "测试 C 组（训练有+推理有）" `
            -LogFile (Join-Path $LogDir "7_test_C.log") `
            -Arguments @("test_m1.py", "--model", "sys", "--system", "sec") | Out-Null

        Run-Step -Name "测试 D 组（训练有+推理无）" `
            -LogFile (Join-Path $LogDir "8_test_D.log") `
            -Arguments @("test_m1.py", "--model", "sys", "--system", "none") | Out-Null
    }
}

# ============================================================
# 汇总
# ============================================================
Write-Status ""
Write-Status "=========================================="
Write-Status "生成汇总报告"
Write-Status "=========================================="

$TotalElapsed = (Get-Date) - $StartTime
$totalMins = [math]::Round($TotalElapsed.TotalMinutes, 1)

# 检查哪些报告存在
$reportFiles = @{
    "A" = Join-Path $WorkingDir "m1_report_nosys_none.txt"
    "B" = Join-Path $WorkingDir "m1_report_nosys_sec.txt"
    "C" = Join-Path $WorkingDir "m1_report_sys_sec.txt"
    "D" = Join-Path $WorkingDir "m1_report_sys_none.txt"
}

$existingReports = @{}
foreach ($k in $reportFiles.Keys) {
    if (Test-Path $reportFiles[$k]) {
        $existingReports[$k] = $reportFiles[$k]
        Write-Status "报告 $k 存在" "OK"
    }
    else {
        Write-Status "报告 $k 缺失" "WARN"
    }
}

# 写汇总报告
$summaryPath = Join-Path $WorkingDir "m1_汇总报告.md"
$sb = New-Object System.Text.StringBuilder

[void]$sb.AppendLine("# M1 实验结果汇总")
[void]$sb.AppendLine("")
$nowStr = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
[void]$sb.AppendLine("> 自动生成时间：$nowStr")
[void]$sb.AppendLine("> 总耗时：$totalMins 分钟")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("## 四组说明")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("| 组 | 训练时 | 推理时 | 意义 |")
[void]$sb.AppendLine("|---|---|---|---|")
[void]$sb.AppendLine("| A | 无 system | 无 system | 基线：只在训练话题傲娇 |")
[void]$sb.AppendLine("| B | 无 system | 带 system | 验证：system 是否需要训练支撑 |")
[void]$sb.AppendLine("| C | 带 system | 带 system | **目标：任意话题稳定傲娇** |")
[void]$sb.AppendLine("| D | 带 system | 无 system | 验证：缺触发信号会怎样 |")
[void]$sb.AppendLine("")

foreach ($k in @("A", "B", "C", "D")) {
    [void]$sb.AppendLine("## $k 组结果")
    [void]$sb.AppendLine("")
    if ($existingReports.ContainsKey($k)) {
        $content = Get-Content $existingReports[$k] -Raw -Encoding utf8
        [void]$sb.AppendLine("``````")
        [void]$sb.AppendLine($content)
        [void]$sb.AppendLine("``````")
    }
    else {
        [void]$sb.AppendLine("**报告缺失** —— 该组执行失败，请查看日志")
    }
    [void]$sb.AppendLine("")
}

[void]$sb.AppendLine("---")
[void]$sb.AppendLine("")
[void]$sb.AppendLine("## 日志文件")
[void]$sb.AppendLine("")
Get-ChildItem $LogDir -Filter "*.log" | ForEach-Object {
    [void]$sb.AppendLine("- ``$($_.Name)`` ($([math]::Round($_.Length/1KB, 1)) KB)")
}

$sb.ToString() | Out-File -FilePath $summaryPath -Encoding utf8

Write-Status "汇总报告：$summaryPath" "OK"
Write-Status ""
Write-Status "=========================================="
Write-Status "全部完成"
Write-Status "总耗时：$([math]::Round($TotalElapsed.TotalMinutes, 1)) 分钟"
Write-Status "=========================================="
Write-Status ""
Write-Status "产物清单："
Write-Status "  日志：$LogDir"
Write-Status "  报告：$WorkingDir\m1_report_*.txt"
Write-Status "  汇总：$summaryPath"
Write-Status "  状态：$StatusFile"