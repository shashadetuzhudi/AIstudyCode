r"""
metrics.py —— 指标收集（M10）

═══════════════════════════════════════════════════════════════════════════════
【为什么要看 P99 而不是平均值】

    100 个请求：99 个 1 秒，1 个 100 秒

    平均值 = (99×1 + 100) / 100 = 1.99 秒     ← 看起来还行
    P99    = 100 秒                            ← 那 1 个用户想骂人

    平均值掩盖个别慢请求。P99 才是"最差的那 1% 用户"。

═══════════════════════════════════════════════════════════════════════════════
【五个必看指标】

    TTFT     首字延迟（用户感知最强）
    E2E      端到端延迟
    QPS      每秒请求数（要对比配额）
    P50/95/99 分位延迟
    错误率    按错误码分类

═══════════════════════════════════════════════════════════════════════════════
【用法】

    from metrics import MetricsCollector

    m = MetricsCollector()
    m.record(ttft=1.2, e2e=3.4, success=True, provider="dashscope")
    print(m.report())
"""

import statistics
import sys
import threading
import time

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


# ═══════════════════════════════════════════════════════════════════════════
class MetricsCollector:
    """
    线程安全的指标收集器。
    """

    def __init__(self):
        self.lock = threading.Lock()

        self.ttfts = []
        self.e2es = []
        self.success = 0
        self.failed = 0
        self.errors = {}            # 错误类型 → 次数
        self.by_provider = {}       # provider → {"success", "failed", "ttft_sum"}
        self.by_level = {}          # 降级层级 → 次数

        self.started = time.time()

    # --------------------------------------------------------
    def record(self, ttft=None, e2e=None, success=True,
               error_type=None, provider=None, level=None):
        """
        记一次请求。

        Args:
            ttft:       首字延迟（秒）
            e2e:        端到端延迟（秒）
            success:    是否成功
            error_type: 错误类型（失败时）
            provider:   供应商
            level:      降级层级（0=主模型）
        """
        with self.lock:
            if ttft is not None:
                self.ttfts.append(ttft)
            if e2e is not None:
                self.e2es.append(e2e)

            if success:
                self.success += 1
            else:
                self.failed += 1
                if error_type:
                    self.errors[error_type] = self.errors.get(error_type, 0) + 1

            if provider:
                d = self.by_provider.setdefault(
                    provider, {"success": 0, "failed": 0, "ttft_sum": 0.0, "n": 0})
                if success:
                    d["success"] += 1
                else:
                    d["failed"] += 1
                if ttft is not None:
                    d["ttft_sum"] += ttft
                    d["n"] += 1

            if level is not None:
                self.by_level[level] = self.by_level.get(level, 0) + 1

    # --------------------------------------------------------
    @staticmethod
    def _percentile(data, p):
        """
        算分位数。

        用线性插值，和 numpy 的默认行为一致。
        """
        if not data:
            return 0.0
        s = sorted(data)
        if len(s) == 1:
            return s[0]
        k = (len(s) - 1) * (p / 100.0)
        f = int(k)
        c = min(f + 1, len(s) - 1)
        if f == c:
            return s[int(k)]
        return s[f] + (s[c] - s[f]) * (k - f)

    # --------------------------------------------------------
    def report(self):
        """
        返回完整报告。

        Returns:
            {
                "total": int,
                "success": int, "failed": int,
                "success_rate": float,
                "duration_sec": float,
                "qps": float,
                "ttft": {"p50","p95","p99","avg","min","max"},
                "e2e": {...},
                "errors": {...},
                "by_provider": {...},
                "by_level": {...},
            }
        """
        with self.lock:
            total = self.success + self.failed
            duration = time.time() - self.started

            def stats(arr):
                if not arr:
                    return {"p50": 0, "p95": 0, "p99": 0,
                            "avg": 0, "min": 0, "max": 0, "n": 0}
                return {
                    "p50": round(self._percentile(arr, 50), 2),
                    "p95": round(self._percentile(arr, 95), 2),
                    "p99": round(self._percentile(arr, 99), 2),
                    "avg": round(statistics.mean(arr), 2),
                    "min": round(min(arr), 2),
                    "max": round(max(arr), 2),
                    "n": len(arr),
                }

            return {
                "total": total,
                "success": self.success,
                "failed": self.failed,
                "success_rate": round(100 * self.success / total, 1) if total else 0,
                "duration_sec": round(duration, 1),
                "qps": round(total / duration, 2) if duration > 0 else 0,
                "ttft": stats(self.ttfts),
                "e2e": stats(self.e2es),
                "errors": dict(self.errors),
                "by_provider": {
                    k: {
                        "success": v["success"],
                        "failed": v["failed"],
                        "avg_ttft": round(v["ttft_sum"] / v["n"], 2) if v["n"] else 0,
                    }
                    for k, v in self.by_provider.items()
                },
                "by_level": dict(self.by_level),
            }

    # --------------------------------------------------------
    def print_report(self, title="指标报告"):
        """打印一份可读报告。"""
        r = self.report()

        print()
        print("=" * 70)
        print(title)
        print("=" * 70)
        print()

        print("【总体】")
        print("  总请求：  %d" % r["total"])
        print("  成功：    %d（%.1f%%）" % (r["success"], r["success_rate"]))
        print("  失败：    %d" % r["failed"])
        print("  总耗时：  %.1f 秒" % r["duration_sec"])
        print("  QPS：     %.2f" % r["qps"])
        print()

        if r["ttft"]["n"]:
            print("【首字延迟 TTFT（秒）】")
            t = r["ttft"]
            print("  P50=%.2f  P95=%.2f  P99=%.2f  平均=%.2f  [%.2f ~ %.2f]" % (
                t["p50"], t["p95"], t["p99"], t["avg"], t["min"], t["max"]))
            print()

        if r["e2e"]["n"]:
            print("【端到端延迟 E2E（秒）】")
            e = r["e2e"]
            print("  P50=%.2f  P95=%.2f  P99=%.2f  平均=%.2f  [%.2f ~ %.2f]" % (
                e["p50"], e["p95"], e["p99"], e["avg"], e["min"], e["max"]))
            print()

        if r["errors"]:
            print("【错误分布】")
            for k, v in sorted(r["errors"].items(), key=lambda x: -x[1]):
                print("  %-24s %d 次" % (k, v))
            print()

        if r["by_provider"]:
            print("【按供应商】")
            for k, v in r["by_provider"].items():
                print("  %-14s 成功 %d / 失败 %d  avg TTFT %.2f" % (
                    k, v["success"], v["failed"], v["avg_ttft"]))
            print()

        if r["by_level"]:
            print("【按降级层级】")
            for k in sorted(r["by_level"]):
                print("  L%d（%s）：%d 次" % (
                    k, "主模型" if k == 0 else "第 %d 备选" % k, r["by_level"][k]))
            print()

        print("=" * 70)

        return r


# ═══════════════════════════════════════════════════════════════════════════
# 自测
# ═══════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    print("=" * 70)
    print("metrics 自测")
    print("=" * 70)
    print()

    # ---- 测试 1：P99 的意义 ----
    print("【测试 1：为什么 P99 比平均值重要】")
    print()

    data = [1.0] * 99 + [100.0]       # 99 个 1 秒，1 个 100 秒

    m = MetricsCollector.__new__(MetricsCollector)
    p50 = MetricsCollector._percentile(data, 50)
    p95 = MetricsCollector._percentile(data, 95)
    p99 = MetricsCollector._percentile(data, 99)
    avg = statistics.mean(data)

    print("  100 个请求：99 个 1 秒，1 个 100 秒")
    print()
    print("  平均值：%.2f 秒   ← 看起来还行" % avg)
    print("  P50：   %.2f 秒" % p50)
    print("  P95：   %.2f 秒   ← 开始暴露" % p95)
    print("  P99：   %.2f 秒   ← 最差用户体验" % p99)
    print()
    print("  → 平均值 1.99 秒完全掩盖了那个 100 秒的请求")
    print()

    # ---- 测试 2：完整收集 ----
    print("【测试 2：模拟 20 个请求】")
    print()

    import random
    m = MetricsCollector()

    for i in range(20):
        # 模拟：90% 成功，10% 失败
        if random.random() < 0.9:
            ttft = random.uniform(0.5, 2.0)
            e2e = ttft + random.uniform(1.0, 3.0)
            m.record(ttft=ttft, e2e=e2e, success=True,
                     provider="dashscope", level=0)
        else:
            m.record(success=False, error_type="RateLimitError",
                     provider="dashscope", level=1)

    # 故意加一个超慢的
    m.record(ttft=15.0, e2e=30.0, success=True, provider="dashscope", level=0)

    m.print_report("模拟测试")

    print()
    print("=" * 70)
    print("自测完成")
    print("=" * 70)