r"""
exp1_bench_concurrency.py —— 实验 10-1：并发压测

═══════════════════════════════════════════════════════════════════════════════
【目的】

    搞清楚：云端在实际调用中，多少并发会开始出问题。

    不是看文档的理论配额，是测"实际表现"：
        · 你的网络到云端的延迟
        · 429 什么时候开始出现
        · P99 什么时候开始暴涨

═══════════════════════════════════════════════════════════════════════════════
【用法】

    # 保守（省钱）
    python exp1_bench_concurrency.py --levels 1,2 --requests-per-level 3 --max-tokens 50

    # 完整
    python exp1_bench_concurrency.py --levels 1,2,4,8 --requests-per-level 5
"""

import argparse
import json
import os
import sys
import threading
import time

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))

# 【M10 自己的结果目录】——不要写到 M9 里
RESULT_ROOT = os.path.abspath(os.path.join(HERE, "..", "结果"))
sys.path.insert(0, HERE)

M9 = os.path.abspath(os.path.join(HERE, "..", "..", "M9_Agent编排", "scripts"))
if M9 not in sys.path:
    sys.path.insert(0, M9)

from llm_client import LLMClient
from metrics import MetricsCollector
from result_io import RunRecorder


# ═══════════════════════════════════════════════════════════════════════════
# 一个请求任务
# ═══════════════════════════════════════════════════════════════════════════
def run_one(client, idx, results, lock, max_tokens):
    """跑一个请求，把结果写进 results。"""
    t0 = time.time()
    try:
        r = client.chat(
            [{"role": "user", "content": "用一句话介绍你自己"}],
            max_tokens=max_tokens,
        )
        with lock:
            results.append({
                "idx": idx,
                "success": True,
                "ttft": r["ttft"],
                "e2e": r["elapsed"],
                "provider": r["provider"],
                "model": r["model"],
            })
    except Exception as e:
        err_type = type(e).__name__
        with lock:
            results.append({
                "idx": idx,
                "success": False,
                "error": str(e)[:200],
                "error_type": err_type,
                "e2e": round(time.time() - t0, 2),
            })


# ═══════════════════════════════════════════════════════════════════════════
def bench_level(concurrency, n_requests, max_tokens, verbose=True):
    """
    测一个并发级别。

    并发 concurrency 个线程，共发 n_requests 个请求。
    """
    print()
    print("─" * 70)
    print("并发 = %d，请求数 = %d" % (concurrency, n_requests))
    print("─" * 70)

    client = LLMClient(max_retries=1)     # 压测不重试，要测"真实失败"
    results = []
    lock = threading.Lock()

    m = MetricsCollector()
    t0 = time.time()

    # ---- 分批：每批 concurrency 个 ----
    batches = (n_requests + concurrency - 1) // concurrency

    for b in range(batches):
        start = b * concurrency
        end = min(start + concurrency, n_requests)
        count = end - start

        threads = []
        for i in range(count):
            t = threading.Thread(
                target=run_one,
                args=(client, start + i, results, lock, max_tokens),
            )
            threads.append(t)
            t.start()

        for t in threads:
            t.join()

        if verbose:
            done = len(results)
            ok = sum(1 for r in results if r["success"])
            print("  批次 %d/%d：完成 %d/%d，成功 %d" % (
                b + 1, batches, done, n_requests, ok))

    total_time = time.time() - t0

    # ---- 汇总 ----
    for r in results:
        m.record(
            ttft=r.get("ttft"),
            e2e=r.get("e2e"),
            success=r["success"],
            error_type=r.get("error_type"),
            provider=r.get("provider"),
        )

    rep = m.report()
    rep["concurrency"] = concurrency
    rep["total_time"] = round(total_time, 2)

    print()
    print("  【结果】")
    print("    总耗时：%.2f 秒" % total_time)
    print("    QPS：   %.2f" % rep["qps"])
    print("    成功：  %d / %d（%.1f%%）" % (
        rep["success"], rep["total"], rep["success_rate"]))

    if rep["ttft"]["n"]:
        print("    TTFT：  P50=%.2f  P95=%.2f  P99=%.2f" % (
            rep["ttft"]["p50"], rep["ttft"]["p95"], rep["ttft"]["p99"]))
    if rep["e2e"]["n"]:
        print("    E2E：   P50=%.2f  P95=%.2f  P99=%.2f" % (
            rep["e2e"]["p50"], rep["e2e"]["p95"], rep["e2e"]["p99"]))

    if rep["errors"]:
        print("    错误：  %s" % json.dumps(rep["errors"], ensure_ascii=False))

    return rep


# ═══════════════════════════════════════════════════════════════════════════
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--levels", default="1,2,4",
                        help="并发级别，逗号分隔")
    parser.add_argument("--requests-per-level", type=int, default=5,
                        help="每个级别发几个请求")
    parser.add_argument("--max-tokens", type=int, default=50,
                        help="输出上限（越小越省钱）")
    parser.add_argument("--provider", default=None)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    levels = [int(x.strip()) for x in args.levels.split(",")]

    # ---- 配置 ----
    try:
        from llm_client import load_provider_config
        cfg = load_provider_config(args.provider)
    except Exception as e:
        print("❌ 配置失败：%s" % e)
        return 1

    # ---- 建记录器 ----
    rec = RunRecorder("exp1_bench", provider=cfg["provider"], model=cfg["model"], result_root=RESULT_ROOT)

    rec.log("")
    rec.log("实验 10-1：并发压测")
    rec.log("provider: %s / %s" % (cfg["provider"], cfg["model"]))
    rec.log("并发级别: %s" % levels)
    rec.log("每级请求数: %d" % args.requests_per_level)
    rec.log("max_tokens: %d" % args.max_tokens)
    rec.log("")

    print("=" * 70)
    print("实验 10-1：并发压测")
    print("=" * 70)
    print()
    print("provider：%s" % cfg["provider"])
    print("model：   %s" % cfg["model"])
    print("并发级别：%s" % levels)
    print("每级请求：%d" % args.requests_per_level)
    print("输出上限：%d token" % args.max_tokens)
    print("结果目录：%s" % rec.dir)
    print()

    # ---- 逐级测试 ----
    all_results = []

    for lv in levels:
        try:
            rep = bench_level(lv, args.requests_per_level,
                              args.max_tokens, verbose=not args.quiet)
            all_results.append(rep)

            rec.log("")
            rec.log("并发 %d：" % lv)
            rec.log("  耗时 %.2f 秒，QPS %.2f" % (rep["total_time"], rep["qps"]))
            rec.log("  成功 %d / %d（%.1f%%）" % (
                rep["success"], rep["total"], rep["success_rate"]))
            rec.log("  TTFT P99 = %.2f 秒" % rep["ttft"]["p99"])
            rec.log("  E2E  P99 = %.2f 秒" % rep["e2e"]["p99"])
            if rep["errors"]:
                rec.log("  错误：%s" % rep["errors"])

        except Exception as e:
            print()
            print("  ❌ 并发 %d 失败：%s" % (lv, str(e)[:150]))
            rec.log("并发 %d 失败：%s" % (lv, str(e)[:200]))

    # ---- 汇总表 ----
    print()
    print("=" * 70)
    print("汇总")
    print("=" * 70)
    print()

    header = "%-8s %-10s %-10s %-12s %-12s %-12s" % (
        "并发", "QPS", "成功率", "TTFT(P50)", "E2E(P50)", "E2E(P99)")
    print(header)
    print("-" * 70)

    for r in all_results:
        print("%-8d %-10.2f %-10s %-12.2f %-12.2f %-12.2f" % (
            r["concurrency"],
            r["qps"],
            "%.0f%%" % r["success_rate"],
            r["ttft"]["p50"],
            r["e2e"]["p50"],
            r["e2e"]["p99"],
        ))

    print()

    # ---- 关键观察 ----
    print("=" * 70)
    print("关键观察")
    print("=" * 70)
    print()

    if len(all_results) >= 2:
        first = all_results[0]
        last = all_results[-1]

        print("  QPS 变化：")
        for r in all_results:
            print("    并发 %-2d → %.2f QPS" % (r["concurrency"], r["qps"]))
        print()

        print("  P99 变化：")
        for r in all_results:
            print("    并发 %-2d → %.2f 秒" % (r["concurrency"], r["e2e"]["p99"]))
        print()

        # 判断饱和
        max_qps = max(r["qps"] for r in all_results)
        if last["qps"] < max_qps * 0.8:
            print("  ⚠️ 并发 %d 时 QPS 开始下降（峰值 %.2f）—— 可能遇到限流" % (
                last["concurrency"], max_qps))
        else:
            print("  ✅ QPS 随并发上升，尚未饱和（最高 %.2f）" % max_qps)

        # 判断错误
        if last["failed"] > 0:
            print("  ⚠️ 并发 %d 时出现 %d 个失败：%s" % (
                last["concurrency"], last["failed"], last["errors"]))
        else:
            print("  ✅ 未出现错误")

    # ---- 保存 ----
    for r in all_results:
        rec.record(r)

    saved = rec.finish({
        "experiment": "exp1_bench_concurrency",
        "levels": levels,
        "requests_per_level": args.requests_per_level,
        "max_tokens": args.max_tokens,
    })

    print()
    print("结果已保存：%s" % saved)
    print()

    return 0


if __name__ == "__main__":
    sys.exit(main())