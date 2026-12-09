r"""
exp2_rate_limit.py —— 实验 10-2：限流对比

═══════════════════════════════════════════════════════════════════════════════
【目的】

    验证：三种限流策略，哪种最能避免 429 且不牺牲太多吞吐。

    三种策略：
        none         无限制（基线）—— 很快遇到 429
        semaphore    信号量（限制同时 N 个）
        tokenbucket  令牌桶（限制每秒 N 个 + 突发容量）

═══════════════════════════════════════════════════════════════════════════════
【用法】

    # 全部测一遍
    python exp2_rate_limit.py --mode all

    # 单独测
    python exp2_rate_limit.py --mode none
    python exp2_rate_limit.py --mode semaphore --limit 2
    python exp2_rate_limit.py --mode tokenbucket --rate 1 --capacity 3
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
from rate_limiter import SemaphoreLimiter, TokenBucket
from result_io import RunRecorder


# ═══════════════════════════════════════════════════════════════════════════
def make_limiter(mode, limit=2, rate=1.0, capacity=3):
    """按模式建限流器。"""
    if mode == "none":
        return None
    if mode == "semaphore":
        return SemaphoreLimiter(limit=limit)
    if mode == "tokenbucket":
        return TokenBucket(rate=rate, capacity=capacity)
    raise ValueError("未知模式：%s" % mode)


def worker(client, limiter, sem_for_release, idx, results, lock, max_tokens):
    """
    跑一个请求。

    【注意】信号量需要手动 release，
            所以用 sem_for_release 标记。
    """
    t_wait_start = time.time()
    acquired = False
    try:
        if limiter is not None:
            limiter.acquire()
            if sem_for_release:
                acquired = True

        wait_time = time.time() - t_wait_start

        r = client.chat(
            [{"role": "user", "content": "用一句话介绍你自己"}],
            max_tokens=max_tokens,
        )

        with lock:
            results.append({
                "idx": idx,
                "success": True,
                "wait": round(wait_time, 2),
                "ttft": r["ttft"],
                "e2e": r["elapsed"],
            })
    except Exception as e:
        with lock:
            results.append({
                "idx": idx,
                "success": False,
                "wait": round(wait_time, 2),
                "error": str(e)[:150],
                "error_type": type(e).__name__,
            })
    finally:
        if acquired:
            limiter.release()


def run_mode(mode, n_requests, concurrency, limit, rate, capacity,
             max_tokens, verbose=True):
    """跑一种限流模式。"""
    print()
    print("=" * 70)
    print("模式：%s" % mode)
    if mode == "semaphore":
        print("  同时上限：%d" % limit)
    elif mode == "tokenbucket":
        print("  速率：%.1f/秒，突发容量：%d" % (rate, capacity))
    print("=" * 70)

    limiter = make_limiter(mode, limit, rate, capacity)
    is_sem = (mode == "semaphore")

    client = LLMClient(max_retries=1)      # 不重试，要测真实 429
    results = []
    lock = threading.Lock()

    t0 = time.time()

    # 并发起 n_requests 个请求（总并发受 concurrency 限制）
    threads = []
    for i in range(n_requests):
        t = threading.Thread(
            target=worker,
            args=(client, limiter, is_sem, i, results, lock, max_tokens),
        )
        threads.append(t)
        t.start()

        # 控制同时启动的数量（避免一次开 100 个线程）
        if len(threads) >= concurrency:
            threads[0].join()
            threads.pop(0)

    for t in threads:
        t.join()

    total = time.time() - t0
    time.sleep(0.1)      # 确保所有结果都写进 results

    # ---- 汇总 ----
    ok = [r for r in results if r["success"]]
    fail = [r for r in results if not r["success"]]

    err_types = {}
    for r in fail:
        et = r.get("error_type", "Unknown")
        err_types[et] = err_types.get(et, 0) + 1

    # 429 数
    n_429 = err_types.get("RateLimitError", 0)

    # 平均等待
    waits = [r["wait"] for r in results if r.get("wait", 0) > 0.01]
    avg_wait = sum(waits) / len(waits) if waits else 0

    # 延迟
    ttfts = [r["ttft"] for r in ok if r.get("ttft")]
    e2es = [r["e2e"] for r in ok if r.get("e2e")]

    def pct(arr, p):
        if not arr:
            return 0
        s = sorted(arr)
        k = (len(s) - 1) * p / 100
        f = int(k)
        c = min(f + 1, len(s) - 1)
        return s[f] + (s[c] - s[f]) * (k - f)

    summary = {
        "mode": mode,
        "n_requests": n_requests,
        "concurrency": concurrency,
        "total_time": round(total, 2),
        "success": len(ok),
        "failed": len(fail),
        "success_rate": round(100 * len(ok) / n_requests, 1) if n_requests else 0,
        "qps": round(n_requests / total, 2) if total > 0 else 0,
        "rate_limited": n_429,
        "rate_limit_rate": round(100 * n_429 / n_requests, 1) if n_requests else 0,
        "avg_wait": round(avg_wait, 2),
        "ttft_p50": round(pct(ttfts, 50), 2),
        "ttft_p99": round(pct(ttfts, 99), 2),
        "e2e_p50": round(pct(e2es, 50), 2),
        "e2e_p99": round(pct(e2es, 99), 2),
        "liters": {
            "mode": mode,
            "limit": limit if mode == "semaphore" else None,
            "rate": rate if mode == "tokenbucket" else None,
            "capacity": capacity if mode == "tokenbucket" else None,
        },
        "errors": err_types,
        "details": results,
    }

    # 打印
    print()
    print("  【结果】")
    print("    总耗时：   %.2f 秒" % total)
    print("    QPS：      %.2f" % summary["qps"])
    print("    成功：     %d / %d（%.1f%%）" % (
        len(ok), n_requests, summary["success_rate"]))
    print("    429 限流： %d（%.1f%%）" % (n_429, summary["rate_limit_rate"]))
    print("    平均等待： %.2f 秒" % avg_wait)
    if ttfts:
        print("    TTFT：     P50=%.2f  P99=%.2f" % (
            summary["ttft_p50"], summary["ttft_p99"]))
    if e2es:
        print("    E2E：      P50=%.2f  P99=%.2f" % (
            summary["e2e_p50"], summary["e2e_p99"]))
    if err_types:
        print("    错误分布： %s" % json.dumps(err_types, ensure_ascii=False))

    return summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", default="all",
                        choices=["all", "none", "semaphore", "tokenbucket"])
    parser.add_argument("--requests", type=int, default=8,
                        help="总请求数")
    parser.add_argument("--concurrency", type=int, default=8,
                        help="同时启动的线程数")
    parser.add_argument("--limit", type=int, default=2,
                        help="信号量的并发上限")
    parser.add_argument("--rate", type=float, default=1.0,
                        help="令牌桶的每秒令牌数")
    parser.add_argument("--capacity", type=int, default=3,
                        help="令牌桶的容量")
    parser.add_argument("--max-tokens", type=int, default=30)
    parser.add_argument("--provider", default=None)
    args = parser.parse_args()

    # ---- 配置 ----
    try:
        from llm_client import load_provider_config
        cfg = load_provider_config(args.provider)
    except Exception as e:
        print("❌ 配置失败：%s" % e)
        return 1

    rec = RunRecorder("exp2_rate_limit", provider=cfg["provider"], model=cfg["model"], result_root=RESULT_ROOT)

    rec.log("")
    rec.log("实验 10-2：限流对比")
    rec.log("请求数：%d，并发：%d" % (args.requests, args.concurrency))
    rec.log("")

    print("=" * 70)
    print("实验 10-2：限流对比")
    print("=" * 70)
    print()
    print("provider：%s / %s" % (cfg["provider"], cfg["model"]))
    print("总请求数：%d" % args.requests)
    print("并发线程：%d" % args.concurrency)
    print("结果目录：%s" % rec.dir)

    modes = ["none", "semaphore", "tokenbucket"] if args.mode == "all" else [args.mode]

    results = []

    for mode in modes:
        try:
            s = run_mode(
                mode, args.requests, args.concurrency,
                args.limit, args.rate, args.capacity,
                args.max_tokens,
            )
            results.append(s)

            rec.log("")
            rec.log("模式 %s：" % mode)
            rec.log("  耗时 %.2f 秒，QPS %.2f" % (s["total_time"], s["qps"]))
            rec.log("  成功 %d / %d，429 %d 个，平均等待 %.2f 秒" % (
                s["success"], s["n_requests"], s["rate_limited"], s["avg_wait"]))

        except Exception as e:
            print()
            print("  ❌ 模式 %s 失败：%s" % (mode, str(e)[:150]))
            rec.log("模式 %s 失败：%s" % (mode, str(e)[:200]))

    # ---- 对比表 ----
    if len(results) >= 2:
        print()
        print("=" * 70)
        print("对比")
        print("=" * 70)
        print()

        print("%-14s %-10s %-10s %-12s %-12s" % (
            "策略", "QPS", "成功", "429率", "平均等待"))
        print("-" * 70)

        for r in results:
            print("%-14s %-10.2f %-10s %-12s %-12.2f" % (
                r["mode"],
                r["qps"],
                "%.0f%%" % r["success_rate"],
                "%.0f%%" % r["rate_limit_rate"],
                r["avg_wait"],
            ))

        print()

        # ---- 结论 ----
        print("=" * 70)
        print("结论")
        print("=" * 70)
        print()

        by_mode = {r["mode"]: r for r in results}

        none_r = by_mode.get("none")
        sem_r = by_mode.get("semaphore")
        tb_r = by_mode.get("tokenbucket")

        if none_r and none_r["rate_limited"] > 0:
            print("  · 无限制：%d/%d 个请求被 429，说明确实会触发限流" % (
                none_r["rate_limited"], none_r["n_requests"]))
        elif none_r:
            print("  · 无限制：没有触发 429（请求量还不够大）")

        if sem_r:
            print("  · 信号量：429 %d 个，比无限制%s" % (
                sem_r["rate_limited"],
                "少" if none_r and sem_r["rate_limited"] < none_r["rate_limited"] else "一样"))

        if tb_r:
            print("  · 令牌桶：429 %d 个，平均等待 %.2f 秒" % (
                tb_r["rate_limited"], tb_r["avg_wait"]))

        print()
        print("  核心权衡：")
        print("    限流越严 → 429 越少，但平均等待越长")
        print("    目标：429 率 < 5%，且延迟可接受")

    # ---- 保存 ----
    for r in results:
        # 去掉 details 避免文件过大
        slim = {k: v for k, v in r.items() if k != "details"}
        rec.record(slim)

    saved = rec.finish({
        "experiment": "exp2_rate_limit",
        "n_requests": args.requests,
        "concurrency": args.concurrency,
        "limit": args.limit,
        "rate": args.rate,
        "capacity": args.capacity,
    })

    print()
    print("结果已保存：%s" % saved)
    print()

    return 0


if __name__ == "__main__":
    sys.exit(main())