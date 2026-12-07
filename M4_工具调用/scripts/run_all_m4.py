r"""
run_all_m4.py —— M4 全自动执行 + 完整日志

【做什么】

    1. 检查服务（不可达则报错退出）
    2. 依次跑 M4-1 ~ M4-6
    3. 每一步的输出写进独立日志文件
    4. 单步失败不影响后续（记录后继续）
    5. 最后生成一份汇总

【为什么用 Python 而不是 .bat】

    - 能捕获每一步的异常，不会因为一个报错中断全部
    - 能精确控制日志编码（避免 GBK 乱码）
    - 能做结构化汇总（JSON）

【日志结构】

    结果\run_YYYYMMDD_HHMMSS\
        step1_tool_loop.log
        step2_selection.log
        step3_rag_tool.log
        step4_failure.log
        step5_multi.log
        step6_compare.log
        run_summary.md          ← 人看的汇总
        run_meta.json           ← 机器看的元数据
        run_console.log         ← 全程控制台输出

【用法】

    python run_all_m4.py --port 8082 --model qwen7b-base
    python run_all_m4.py --port 8082 --model qwen7b-base --skip 6    # 跳过第6步
    python run_all_m4.py --port 8082 --model qwen7b-base --only 2    # 只跑第2步
"""

import argparse
import io
import json
import os
import subprocess
import sys
import time
import traceback
import urllib.request
from datetime import datetime

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_BASE = os.path.abspath(os.path.join(HERE, "..", "结果"))
PYTHON = sys.executable


# ============================================================
# 日志
# ============================================================
class RunLogger:
    def __init__(self, out_dir):
        self.out_dir = out_dir
        self.console_path = os.path.join(out_dir, "run_console.log")
        self.console_f = open(self.console_path, "w", encoding="utf-8")

    def log(self, msg, level="INFO"):
        ts = datetime.now().strftime("%H:%M:%S")
        line = "[%s][%s] %s" % (ts, level, msg)
        try:
            print(line)
        except Exception:
            pass
        self.console_f.write(line + "\n")
        self.console_f.flush()

    def section(self, title):
        bar = "=" * 78
        self.log("")
        self.log(bar)
        self.log(title)
        self.log(bar)

    def close(self):
        self.console_f.close()


# ============================================================
# 步骤定义
# ============================================================
STEPS = [
    {
        "id": 1,
        "name": "M4-1 最小可运行",
        "script": "tool_loop.py",
        "args": ["--port", "{port}", "--model", "{model}"],
        "desc": "跑通四步循环：工具调用 → 执行 → 结果回传 → 作答",
        "timeout": 600,
    },
    {
        "id": 2,
        "name": "M4-2 多工具选择",
        "script": "test_selection.py",
        "args": ["--port", "{port}", "--model", "{model}"],
        "desc": "16 题，测工具选择准确率、过度调用率",
        # 16 题 × 平均 15 秒 ≈ 4 分钟，留 25 分钟余量
        "timeout": 1500,
    },
    {
        "id": 3,
        "name": "M4-3 RAG 改造对比",
        "script": "test_rag_tool.py",
        "args": ["--port", "{port}", "--model", "{model}"],
        "desc": "10 题，对比强制RAG vs 工具调用的延迟",
        # 10 题 × 2 方案 × 25 秒 ≈ 8 分钟，留 25 分钟
        "timeout": 1500,
    },
    {
        "id": 4,
        "name": "M4-4 故障注入",
        "script": "test_failure.py",
        "args": ["--port", "{port}", "--model", "{model}", "--slow", "3"],
        "desc": "工具故意失败，看模型会不会编造",
        "timeout": 900,
    },
    {
        "id": 5,
        "name": "M4-5 多轮调用",
        "script": "test_multi.py",
        "args": ["--port", "{port}", "--model", "{model}"],
        "desc": "5 题需要调 2~3 次工具，测死循环",
        "timeout": 1200,
    },
    {
        "id": 6,
        "name": "M4-6 三方案对比",
        "script": "eval_compare.py",
        "args": ["--port", "{port}", "--model", "{model}"],
        "desc": "20 题 × 3 方案，最耗时的一步",
        # 20 题 × 3 方案 × 20 秒 ≈ 20 分钟，留 40 分钟
        "timeout": 2400,
    },
]


def check_service(port, logger):
    url = "http://127.0.0.1:%d/health" % port
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            body = r.read().decode("utf-8", errors="ignore")
        logger.log("服务在线：%s  %s" % (url, body.strip()), "OK")
        return True
    except Exception as e:
        logger.log("服务不可达：%s (%s)" % (url, e), "FAIL")
        return False


def run_step(step, out_dir, port, model, logger):
    """
    执行一步，返回 (success, elapsed, log_path, error_msg)
    """
    script = os.path.join(HERE, step["script"])
    if not os.path.exists(script):
        logger.log("脚本不存在：%s" % script, "FAIL")
        return False, 0.0, None, "脚本不存在"

    args = [a.format(port=port, model=model) for a in step["args"]]
    cmd = [PYTHON, script] + args

    log_path = os.path.join(out_dir, "step%d_%s.log" % (
        step["id"], step["script"].replace(".py", "")))

    logger.log("命令：%s" % " ".join(cmd))
    logger.log("日志：%s" % log_path)

    t0 = time.time()
    error_msg = None

    try:
        # 用 utf-8 跑子进程，输出写文件
        with open(log_path, "w", encoding="utf-8", errors="replace") as lf:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                cwd=HERE,
                env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"},
            )

            # 实时转发到控制台（只显示重要行）
            for line in proc.stdout:
                lf.write(line)
                lf.flush()
                s = line.rstrip()
                if not s:
                    continue
                # 只转发关键行，避免日志爆炸
                if any(k in s for k in [
                    "[OK]", "[FAIL]", "汇总", "总计", "工具调用率",
                    "过度调用", "漏调", "死循环", "编造", "诚实",
                    "对比结果", "得分", "平均延迟", "Traceback",
                    "Error", "错误", "失败", "结果已保存",
                ]):
                    logger.log("  | %s" % s[:150])

            proc.wait(timeout=step["timeout"])
            exit_code = proc.returncode

    except subprocess.TimeoutExpired:
        logger.log("超时（%d 秒），强制结束" % step["timeout"], "FAIL")
        try:
            proc.kill()
        except Exception:
            pass
        error_msg = "超时"
        exit_code = -1
    except Exception as e:
        logger.log("执行异常：%s" % e, "FAIL")
        logger.log(traceback.format_exc()[:800], "FAIL")
        error_msg = str(e)
        exit_code = -1

    elapsed = time.time() - t0
    success = (exit_code == 0)

    if success:
        logger.log("完成（%.1f 分钟）" % (elapsed / 60), "OK")
    else:
        logger.log("失败（退出码 %s，%.1f 分钟）" % (exit_code, elapsed / 60), "FAIL")
        if error_msg is None:
            error_msg = "退出码 %s" % exit_code

    return success, elapsed, log_path, error_msg


def build_summary(records, out_dir, port, model, total_time):
    """生成人看的 Markdown 汇总。"""
    lines = []
    lines.append("# M4 工具调用实验 · 自动运行汇总")
    lines.append("")
    lines.append("> 生成时间：%s" % datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    lines.append("> 服务：http://127.0.0.1:%d" % port)
    lines.append("> 模型：%s" % model)
    lines.append("> 总耗时：%.1f 分钟" % (total_time / 60))
    lines.append("")

    ok_n = sum(1 for r in records if r["success"])
    lines.append("## 执行概况")
    lines.append("")
    lines.append("| 步骤 | 名称 | 状态 | 耗时 |")
    lines.append("|---|---|---|---|")
    for r in records:
        status = "✅ 成功" if r["success"] else "❌ 失败"
        lines.append("| %d | %s | %s | %.1f 分钟 |" % (
            r["id"], r["name"], status, r["elapsed"] / 60))
    lines.append("")
    lines.append("**%d / %d 步成功**" % (ok_n, len(records)))
    lines.append("")

    # 提取每步的关键数据
    lines.append("## 关键结果")
    lines.append("")

    for r in records:
        lines.append("### 步骤 %d：%s" % (r["id"], r["name"]))
        lines.append("")
        lines.append(r["desc"])
        lines.append("")

        if not r["success"]:
            lines.append("**失败原因**：%s" % (r.get("error") or "未知"))
            lines.append("")
            lines.append("日志：`%s`" % os.path.basename(r["log_path"] or ""))
            lines.append("")
            continue

        # 从日志里抓关键行
        log_path = r.get("log_path")
        if log_path and os.path.exists(log_path):
            try:
                content = open(log_path, encoding="utf-8", errors="replace").read()
                key_lines = []
                for line in content.split("\n"):
                    s = line.strip()
                    if any(k in s for k in [
                        "过度调用率", "漏调率", "工具选对率", "决策正确",
                        "诚实率", "编造率", "工具全调用", "关键词全中",
                        "死循环", "得分", "平均延迟", "工具触发率", "引用率",
                        "闲聊类延迟", "平均轮次", "成功率", "成功：",
                        "统计：循环", "工具明细", "答：",
                    ]):
                        key_lines.append("  " + s[:130])
                if key_lines:
                    lines.append("```")
                    lines.extend(key_lines[:20])
                    lines.append("```")
                else:
                    lines.append("（日志中未找到关键指标行）")
            except Exception as e:
                lines.append("（读取日志失败：%s）" % e)
        lines.append("")
        lines.append("完整日志：`%s`" % os.path.basename(log_path or ""))
        lines.append("")

    # 结果文件清单
    lines.append("## 结果文件")
    lines.append("")
    res_dir = os.path.join(os.path.dirname(HERE), "结果")
    if os.path.isdir(res_dir):
        for f in sorted(os.listdir(res_dir)):
            if f.endswith(".json"):
                lines.append("- `%s`" % f)
    lines.append("")

    path = os.path.join(out_dir, "run_summary.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8083)
    parser.add_argument("--model", default="qwen7b-base")
    parser.add_argument("--skip", nargs="*", type=int, default=[],
                        help="跳过哪些步骤，如 --skip 6")
    parser.add_argument("--only", nargs="*", type=int, default=None,
                        help="只跑哪些步骤，如 --only 1 2")
    args = parser.parse_args()

    # 建输出目录
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = os.path.join(OUT_BASE, "run_%s" % stamp)
    os.makedirs(out_dir, exist_ok=True)

    logger = RunLogger(out_dir)

    logger.section("M4 工具调用实验 · 全自动执行")
    logger.log("开始时间：%s" % datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    logger.log("输出目录：%s" % out_dir)
    logger.log("服务端口：%d" % args.port)
    logger.log("模型：%s" % args.model)
    logger.log("Python：%s" % PYTHON)
    logger.log("")

    # ---- 选步骤 ----
    steps = STEPS
    if args.only:
        steps = [s for s in steps if s["id"] in args.only]
    if args.skip:
        steps = [s for s in steps if s["id"] not in args.skip]

    logger.log("将执行 %d 个步骤：%s" % (
        len(steps), ", ".join("步骤%d" % s["id"] for s in steps)))
    logger.log("")

    # ---- 前置检查 ----
    logger.section("前置检查")
    if not check_service(args.port, logger):
        logger.log("", "FAIL")
        logger.log("服务未启动，无法继续。", "FAIL")
        logger.log("请先运行：", "FAIL")
        logger.log("  python \"F:\\DeepSeekProject\\2026-11-27-本地AI训练入门\\M5_服务化评测\\scripts\\serve_model.py\" "
                   "--model %s --port %d --ctx 4096" % (args.model, args.port), "FAIL")
        logger.close()
        print()
        print("=" * 78)
        print("请先启动服务，然后重跑本脚本。")
        print("日志：%s" % logger.console_path)
        print("=" * 78)
        return 1

    # ---- 逐步骤执行 ----
    t_all = time.time()
    records = []

    for step in steps:
        # 【关键】每步开始前检查服务，挂了就立即停止
        if not check_service(args.port, logger):
            logger.log("", "FAIL")
            logger.log("服务已不可用，停止后续步骤。", "FAIL")
            logger.log("已完成的步骤结果仍然保留。", "FAIL")
            records.append({
                "id": step["id"],
                "name": step["name"],
                "desc": step["desc"],
                "success": False,
                "elapsed": 0.0,
                "log_path": None,
                "error": "服务不可用，未执行",
            })
            break

        logger.section("步骤 %d / %d：%s" % (step["id"], len(steps), step["name"]))
        logger.log(step["desc"])
        logger.log("")

        success, elapsed, log_path, error = run_step(
            step, out_dir, args.port, args.model, logger)

        records.append({
            "id": step["id"],
            "name": step["name"],
            "desc": step["desc"],
            "success": success,
            "elapsed": round(elapsed, 1),
            "log_path": log_path,
            "error": error,
        })

        logger.log("")

    total_time = time.time() - t_all

    # ---- 汇总 ----
    logger.section("全部完成")
    logger.log("总耗时：%.1f 分钟" % (total_time / 60))
    ok_n = sum(1 for r in records if r["success"])
    logger.log("成功 %d / %d 步" % (ok_n, len(records)))

    for r in records:
        mark = "OK  " if r["success"] else "FAIL"
        logger.log("  [%s] 步骤%d %s" % (mark, r["id"], r["name"]))

    summary_path = build_summary(records, out_dir, args.port, args.model, total_time)

    meta = {
        "start_time": stamp,
        "port": args.port,
        "model": args.model,
        "total_time_seconds": round(total_time, 1),
        "steps": records,
    }
    meta_path = os.path.join(out_dir, "run_meta.json")
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    logger.log("")
    logger.log("汇总：%s" % summary_path)
    logger.log("元数据：%s" % meta_path)
    logger.log("控制台日志：%s" % logger.console_path)
    logger.close()

    print()
    print("=" * 78)
    print("执行结束，产物：")
    print("  %s" % out_dir)
    print()
    print("  run_summary.md    ← 先看这个")
    print("  run_meta.json     ← 结构化数据")
    print("  stepN_*.log       ← 每步详细日志")
    print("=" * 78)

    return 0 if ok_n == len(records) else 2


if __name__ == "__main__":
    sys.exit(main())