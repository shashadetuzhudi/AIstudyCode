r"""
run_all.py —— 一次跑完所有 M9 实验（支持 local + dashscope）

═══════════════════════════════════════════════════════════════════════════════
【这个脚本做什么】

    按顺序跑 exp1~exp5，每个实验都用唯一目录保存结果和日志。

    支持一次跑两个供应商，自动生成两套结果。

═══════════════════════════════════════════════════════════════════════════════
【用法】

    # 跑默认供应商（读 config.ini）
    python run_all.py

    # 指定供应商
    python run_all.py --provider dashscope

    # ★ 一次跑两个，各有独立结果
    python run_all.py --both

    # 只跑某几个
    python run_all.py --only exp1 exp4
"""

import argparse
import os
import subprocess
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
RESULT_ROOT = os.path.abspath(os.path.join(HERE, "..", "结果"))
RUNS_DIR = os.path.join(RESULT_ROOT, "runs")

PYTHON = sys.executable


# ═══════════════════════════════════════════════════════════════════════════
# 实验清单
# ═══════════════════════════════════════════════════════════════════════════
EXPERIMENTS = [
    {
        "id": "exp1",
        "name": "原生 tool_calls 多步能力",
        "script": "exp1_native_multistep.py",
        "needs_model": True,
    },
    {
        "id": "exp2",
        "name": "ReAct 循环",
        "script": "exp2_react_loop.py",
        "needs_model": True,
    },
    {
        "id": "exp3",
        "name": "子智能体（小任务）",
        "script": "exp3_sub_agent.py",
        "needs_model": True,
    },
    {
        "id": "exp3b",
        "name": "子智能体（大任务）",
        "script": "exp3b_sub_agent_scale.py",
        "needs_model": True,
    },
    {
        "id": "exp4",
        "name": "防死循环",
        "script": "exp4_deadloop.py",
        "needs_model": True,
    },
    {
        "id": "exp5",
        "name": "完整 Agent + 状态",
        "script": "exp5_full_agent.py",
        "needs_model": True,
    },
]


def count_runs_before():
    """记录跑之前的运行目录数，用于判断新增了哪些。"""
    if not os.path.isdir(RUNS_DIR):
        return set()
    return set(os.listdir(RUNS_DIR))


def collect_new_runs(before):
    """找出跑完之后新增的运行目录。"""
    if not os.path.isdir(RUNS_DIR):
        return []
    after = set(os.listdir(RUNS_DIR))
    new = sorted(after - before)
    return new


def run_one(exp, provider, extra_args=None):
    """
    跑一个实验。

    Returns:
        (成功?, 耗时, 日志尾巴)
    """
    script = os.path.join(HERE, exp["script"])
    if not os.path.exists(script):
        return False, 0.0, "脚本不存在"

    cmd = [PYTHON, script]
    if provider:
        cmd += ["--provider", provider]
    if extra_args:
        cmd += extra_args

    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"

    t0 = time.time()
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=1800,
            env=env,
            cwd=HERE,
        )
        elapsed = time.time() - t0
        tail = (proc.stdout or "")[-1500:]
        return proc.returncode == 0, elapsed, tail
    except subprocess.TimeoutExpired:
        return False, time.time() - t0, "超时（30 分钟）"
    except Exception as e:
        return False, time.time() - t0, str(e)[:300]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", default=None, help="local / dashscope")
    parser.add_argument("--both", action="store_true",
                        help="依次跑 local 和 dashscope")
    parser.add_argument("--only", nargs="*", default=None,
                        help="只跑指定实验，如 --only exp1 exp4")
    parser.add_argument("--quiet", action="store_true", help="少打印")
    args = parser.parse_args()

    # ---- 选实验 ----
    exps = EXPERIMENTS
    if args.only:
        exps = [e for e in EXPERIMENTS if e["id"] in args.only]
        if not exps:
            print("❌ 没有匹配的实验。可选：%s" % ", ".join(e["id"] for e in EXPERIMENTS))
            return 1

    # ---- 选供应商 ----
    providers = ["local", "dashscope"] if args.both else [args.provider]

    total_start = time.time()
    summary = []

    for prov in providers:
        prov_label = prov or "default"

        print()
        print("#" * 78)
        print("# 供应商：%s" % prov_label)
        print("#" * 78)

        before = count_runs_before()

        for i, exp in enumerate(exps, 1):
            print()
            print("=" * 78)
            print("[%d/%d] %s —— %s" % (i, len(exps), exp["id"], exp["name"]))
            print("=" * 78)

            ok, elapsed, tail = run_one(exp, prov)

            status = "✅ 成功" if ok else "❌ 失败"
            print("  %s  耗时 %.1f 秒" % (status, elapsed))

            if not ok and not args.quiet:
                print()
                print("  --- 输出尾部 ---")
                for line in tail.split("\n")[-15:]:
                    if line.strip():
                        print("  " + line)
                print("  ---------------")

            summary.append({
                "provider": prov_label,
                "experiment": exp["id"],
                "name": exp["name"],
                "success": ok,
                "elapsed": round(elapsed, 1),
            })

        # ---- 本次新增的运行目录 ----
        new_runs = collect_new_runs(before)
        print()
        print("  本次生成 %d 个运行目录：" % len(new_runs))
        for r in new_runs:
            print("    %s" % r)

    # ═══════════════════════════════════════════════════════
    # 总汇总
    # ═══════════════════════════════════════════════════════
    total_elapsed = time.time() - total_start

    print()
    print("=" * 78)
    print("总汇总")
    print("=" * 78)
    print()
    print("%-12s %-10s %-10s %-12s" % ("供应商", "实验", "结果", "耗时"))
    print("-" * 78)

    for s in summary:
        print("%-12s %-10s %-10s %-12s" % (
            s["provider"],
            s["experiment"],
            "✅" if s["success"] else "❌",
            "%.1f 秒" % s["elapsed"],
        ))

    ok_n = sum(1 for s in summary if s["success"])
    print("-" * 78)
    print("成功 %d / %d，总耗时 %.1f 秒" % (ok_n, len(summary), total_elapsed))
    print()

    # ---- 列出所有运行 ----
    print("所有运行目录：")
    print()
    if os.path.isdir(RUNS_DIR):
        for name in sorted(os.listdir(RUNS_DIR), reverse=True)[:20]:
            d = os.path.join(RUNS_DIR, name)
            if not os.path.isdir(d):
                continue
            files = os.listdir(d)
            has_log = "run.log" in files
            has_result = "result.json" in files
            print("  %-52s result=%s log=%s" % (
                name,
                "✓" if has_result else "✗",
                "✓" if has_log else "✗",
            ))
    print()

    print("查看某个运行：")
    print("  结果：cat 结果/runs/<名字>/result.json")
    print("  日志：cat 结果/runs/<名字>/run.log")
    print()

    return 0 if ok_n == len(summary) else 2


if __name__ == "__main__":
    sys.exit(main())