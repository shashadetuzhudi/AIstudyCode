r"""
rate_limiter.py —— 限流器（M10）

═══════════════════════════════════════════════════════════════════════════════
【两种限流模型】

    ① 信号量（Semaphore）—— 控制"同时几个"
        最多 N 个在跑，超出的等
        不限制"每秒几个"

    ② 令牌桶（TokenBucket）—— 控制"每秒几个"
        桶里有令牌才能发，没令牌就等
        允许短时突发（桶里攒的令牌）

═══════════════════════════════════════════════════════════════════════════════
【云端该用哪个】

    云端 API 的配额是【每分钟请求数（RPM）】
    → 这是"速率"限制
    → 用令牌桶

    本地 llama-server 的限制是【槽位数】
    → 这是"并发"限制
    → 用信号量

═══════════════════════════════════════════════════════════════════════════════
【令牌桶怎么工作】

    参数：
        rate      每秒补几个令牌
        capacity  桶最多装几个

    流程：
        ① 请求前先取一个令牌
        ② 有令牌 → 立刻发
        ③ 没令牌 → 算一下还差多久，sleep 后重试

    例子（rate=5, capacity=10）：
        t=0.0s  桶里有 10 个 → 连发 10 个（瞬间用光）
        t=0.2s  补了 1 个 → 可以发第 11 个
        ...
        t=2.0s  补了 10 个 → 桶满，多余的丢弃

═══════════════════════════════════════════════════════════════════════════════
【用法】

    from rate_limiter import TokenBucket, SemaphoreLimiter

    limiter = TokenBucket(rate=5, capacity=10)
    limiter.acquire()          # 拿不到就阻塞等待
    call_api()
"""

import sys
import threading
import time

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


# ═══════════════════════════════════════════════════════════════════════════
# 令牌桶
# ═══════════════════════════════════════════════════════════════════════════
class TokenBucket:
    """
    令牌桶限流器。

    线程安全。
    """

    def __init__(self, rate=5.0, capacity=10, verbose=False):
        """
        Args:
            rate:      每秒补几个令牌
            capacity:  桶容量（突发上限）
            verbose:   是否打印等待
        """
        if rate <= 0:
            raise ValueError("rate 必须 > 0")
        if capacity < 1:
            raise ValueError("capacity 必须 >= 1")

        self.rate = float(rate)
        self.capacity = float(capacity)
        self.verbose = verbose

        self.tokens = float(capacity)     # 初始满桶
        self.last_refill = time.time()
        self.lock = threading.Lock()

        # 统计
        self.stats = {
            "acquired": 0,
            "waited": 0,
            "total_wait": 0.0,
        }

    def _refill(self):
        """按流逝时间补令牌。"""
        now = time.time()
        elapsed = now - self.last_refill
        if elapsed > 0:
            self.tokens = min(self.capacity, self.tokens + elapsed * self.rate)
            self.last_refill = now

    def acquire(self, timeout=None):
        """
        取一个令牌（阻塞）。

        Args:
            timeout: 最长等待秒数（None 表示无限等）

        Returns:
            True（成功）/ False（超时）

        Raises:
            TimeoutError: timeout 到了还拿不到
        """
        start = time.time()

        while True:
            with self.lock:
                self._refill()

                if self.tokens >= 1.0:
                    self.tokens -= 1.0
                    self.stats["acquired"] += 1
                    waited = time.time() - start
                    if waited > 0.01:
                        self.stats["waited"] += 1
                        self.stats["total_wait"] += waited
                    return True

                # 算还要等多久
                need = 1.0 - self.tokens
                wait = need / self.rate

            # 检查超时
            if timeout is not None:
                remaining = timeout - (time.time() - start)
                if remaining <= 0:
                    raise TimeoutError(
                        "等待令牌超时（%.1f 秒）" % timeout)
                wait = min(wait, remaining)

            if self.verbose:
                print("  [限流] 令牌不足，等待 %.2f 秒" % wait)

            time.sleep(wait)

    def try_acquire(self):
        """非阻塞取令牌，拿不到立刻返回 False。"""
        with self.lock:
            self._refill()
            if self.tokens >= 1.0:
                self.tokens -= 1.0
                self.stats["acquired"] += 1
                return True
            return False

    def available(self):
        """当前可用令牌数。"""
        with self.lock:
            self._refill()
            return self.tokens

    def stats_report(self):
        s = dict(self.stats)
        if s["acquired"]:
            s["avg_wait"] = round(s["total_wait"] / max(1, s["waited"]), 3)
        else:
            s["avg_wait"] = 0
        s["total_wait"] = round(s["total_wait"], 2)
        return s


# ═══════════════════════════════════════════════════════════════════════════
# 信号量
# ═══════════════════════════════════════════════════════════════════════════
class SemaphoreLimiter:
    """
    信号量限流器：限制"同时几个"。

    适合本地 llama-server 的槽位限制。
    """

    def __init__(self, limit=4, verbose=False):
        if limit < 1:
            raise ValueError("limit 必须 >= 1")

        self.limit = limit
        self.sem = threading.Semaphore(limit)
        self.verbose = verbose

        self.stats = {
            "acquired": 0,
            "waited": 0,
            "total_wait": 0.0,
        }

    def acquire(self, timeout=None):
        """拿一个许可（阻塞）。"""
        start = time.time()

        if timeout is not None:
            ok = self.sem.acquire(timeout=timeout)
            if not ok:
                raise TimeoutError("等待许可超时（%.1f 秒）" % timeout)
        else:
            self.sem.acquire()

        waited = time.time() - start
        self.stats["acquired"] += 1
        if waited > 0.01:
            self.stats["waited"] += 1
            self.stats["total_wait"] += waited
            if self.verbose:
                print("  [限流] 等待许可 %.2f 秒" % waited)

        return True

    def release(self):
        """释放许可。"""
        self.sem.release()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *args):
        self.release()

    def stats_report(self):
        s = dict(self.stats)
        if s["acquired"]:
            s["avg_wait"] = round(s["total_wait"] / max(1, s["waited"]), 3)
        else:
            s["avg_wait"] = 0
        s["total_wait"] = round(s["total_wait"], 2)
        return s


# ═══════════════════════════════════════════════════════════════════════════
# 组合：令牌桶 + 信号量
# ═══════════════════════════════════════════════════════════════════════════
class CompositeLimiter:
    """
    组合限流：先过令牌桶（控速率），再过信号量（控并发）。

    双重保险。
    """

    def __init__(self, rate=5.0, capacity=10, concurrency=4):
        self.bucket = TokenBucket(rate=rate, capacity=capacity)
        self.sem = SemaphoreLimiter(limit=concurrency)

    def acquire(self, timeout=None):
        self.bucket.acquire(timeout=timeout)
        self.sem.acquire(timeout=timeout)
        return True

    def release(self):
        self.sem.release()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *args):
        self.release()

    def stats_report(self):
        return {
            "token_bucket": self.bucket.stats_report(),
            "semaphore": self.sem.stats_report(),
        }


# ═══════════════════════════════════════════════════════════════════════════
# 自测
# ═══════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    print("=" * 70)
    print("rate_limiter 自测")
    print("=" * 70)
    print()

    # ---- 测试 1：令牌桶的突发与限速 ----
    print("【测试 1：令牌桶 rate=2, capacity=4】")
    print("  预期：前 4 个瞬间通过，之后每 0.5 秒一个")
    print()

    bucket = TokenBucket(rate=2, capacity=4)
    t0 = time.time()

    for i in range(1, 9):
        bucket.acquire()
        # 注意：这里没有 sleep，全速请求
        print("  第 %d 个令牌：t=%.2fs（桶内剩余 %.1f）" % (
            i, time.time() - t0, bucket.available()))

    total = time.time() - t0
    print()
    print("  总耗时：%.2f 秒" % total)
    print("  理论：前 4 个瞬间 + 后 4 个需 2 秒 = 约 2 秒")
    print("  实际：%.2f 秒" % total)
    print()

    # ---- 测试 2：信号量 ----
    print("【测试 2：信号量 limit=2，模拟 4 个并发】")
    print()

    sem = SemaphoreLimiter(limit=2)
    results = []

    def worker(n):
        with sem:
            start = time.time()
            time.sleep(0.3)              # 模拟请求耗时
            results.append((n, round(time.time() - start, 2)))

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
    t0 = time.time()
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    total = time.time() - t0
    print("  4 个任务，每个 0.3 秒，并发上限 2")
    print("  总耗时：%.2f 秒（理论 0.6 秒）" % total)
    print("  各任务：%s" % results)
    print()

    # ---- 测试 3：非阻塞 ----
    print("【测试 3：try_acquire（非阻塞）】")
    b2 = TokenBucket(rate=1, capacity=2)
    print("  初始可用：%.1f" % b2.available())
    print("  第 1 次 try_acquire：%s" % b2.try_acquire())
    print("  第 2 次 try_acquire：%s" % b2.try_acquire())
    print("  第 3 次 try_acquire：%s（应该 False）" % b2.try_acquire())
    print()

    # ---- 测试 4：统计 ----
    print("【测试 4：统计】")
    print("  令牌桶统计：")
    for k, v in bucket.stats_report().items():
        print("    %-14s %s" % (k, v))
    print()

    print("=" * 70)
    print("自测完成")
    print("=" * 70)