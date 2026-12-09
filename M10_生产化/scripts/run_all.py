r"""
run_all.py —— 一键跑完 M10 所有实验

═══════════════════════════════════════════════════════════════════════════════
【用法】

    # 保守（省钱，约 0.05 元）
    python run_all.py --quick

    # 标准（约 0.15 元）
    python run_all.py

    # 只跑某几个
    python run_all.py --only exp3 exp4
"""

import argparse
import os
import subprocess
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
PYTHON = sys.executable


EXPERIMENTS = [
    {
        "id": "exp0",
        "name": "环境检查",
        "script": "setup_check.py",
        "quick_args": [],
        "args": [],
    },
    {
        "id": "exp1",
        "name": "并发压测",
        "script": "exp1_bench_concurrency.py",
        "quick_args": ["--levels", "1,2", "--requests-per-level", "2", "--max-tokens", "20"],
        "args": ["--levels", "1,2,4", "--requests-per-level", "3", "--max-tokens", "30"],
    },
    {
        "id": "exp2",
        "name": "限流对比",
        "script": "exp2_rate_limit.py",
        "quick_args": ["--mode", "all", "--requests", "4", "--concurrency", "4",
                       "--rate", "1", "--capacity", "2", "--max-tokens", "20"],
        "args": ["--mode", "all", "--requests", "8", "--concurrency", "8",
                 "--rate", "1", "--capacity", "3", "--max-tokens", "30"],
    },
    {
        "id": "exp3",
        "name": "健康检查",
        "script": "exp3_health_check.py",
        "quick_args": [],
        "args": [],
    },
    {
        "id": "exp4",
        "name": "降级",
        "script": "exp4_fallback.py",
        "quick_args": ["--quiet"],
        "args": ["--quiet"],
    },
]


def run_one(exp, quick, verbose=True):
    """跑一个实验。"""
    script = os.path.join(HERE, exp["script"])
    if not os.path.exists(script):
        return False, 0.0, "脚本不存在"

    cmd = [PYTHON, script] + (exp["quick_args"] if quick else exp["args"])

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
        tail = (proc.stdout or "")[-2000:]
        return proc.returncode == 0, elapsed, tail
    except subprocess.TimeoutExpired:
        return False, time.time() - t0, "超时（30 分钟）"
    except Exception as e:
        return False, time.time() - t0, str(e)[:300]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true", help="保守模式（省钱）")
    parser.add_argument("--only", nargs="*", default=None, help="只跑指定实验")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    exps = EXPERIMENTS
    if args.only:
        exps = [e for e in EXPERIMENTS if e["id"] in args.only]

    print("=" * 78)
    print("M10 生产化实验 · 一键运行")
    print("=" * 78)
    print()
    print("模式：%s" % ("保守（--quick）" if args.quick else "标准"))
    print("实验：%s" % ", ".join(e["id"] for e in exps))
    print()

    total_start = time.time()
    summary = []

    for i, exp in enumerate(exps, 1):
        print("=" * 78)
        print("[%d/%d] %s —— %s" % (i, len(exps), exp["id"], exp["name"]))
        print("=" * 78)
        print()

        ok, elapsed, tail = run_one(exp, args.quick)

        status = "✅ 成功" if ok else "❌ 失败"
        print("  %s  耗时 %.1f 秒" % (status, elapsed))

        if not ok and not args.quiet:
            print()
            print("  --- 输出尾部 ---")
            for line in tail.split("\n")[-20:]:
                if line.strip():
                    print("  " + line)
            print("  ---------------")

        summary.append({
            "id": exp["id"],
            "name": exp["name"],
            "success": ok,
            "elapsed": round(elapsed, 1),
        })
        print()

    # ---- 汇总 ----
    total = time.time() - total_start

    print("=" * 78)
    print("总汇总")
    print("=" * 78)
    print()
    print("%-8s %-16s %-10s %-12s" % ("实验", "名称", "结果", "耗时"))
    print("-" * 78)

    for s in summary:
        print("%-8s %-16s %-10s %-12s" % (
            s["id"], s["name"],
            "✅" if s["success"] else "❌",
            "%.1f 秒" % s["elapsed"],
        ))

    ok_n = sum(1 for s in summary if s["success"])
    print("-" * 78)
    print("成功 %d / %d，总耗时 %.1f 秒" % (ok_n, len(summary), total))
    print()

    # ---- 结果位置 ----
    m9_results = os.path.abspath(
        os.path.join(HERE, "..", "..", "M9_Agent编排", "结果", "runs"))

    if os.path.isdir(m9_results):
        runs = [d for d in os.listdir(m9_results) if d.startswith("2026")]
        runs.sort(reverse=True)
        recent = [r for r in runs if any(e["id"] in r for e in exps)][:10]

        if recent:
            print("最近的运行目录（在 M9 的 结果/runs 下）：")
            print()
            for r in recent:
                print("  %s" % r)
            print()

    print("查看结果：")
    print("  cd ../M9_Agent编排/scripts")
    print("  python view_runs.py")
    print()

    return 0 if ok_n == len(summary) else 2


if __name__ == "__main__":
    sys.exit(main())