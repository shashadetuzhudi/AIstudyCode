r"""
fallback.py —— 降级路由（M10）

═══════════════════════════════════════════════════════════════════════════════
【核心原则】

    降级要降"能用别的顶上的错误"，不降"代码/配置错误"。

    ✅ 该降级：
        429 限流   → 换模型可能不同配额
        500/503    → 服务故障
        超时       → 可能只是那一次慢

    ❌ 不该降级：
        401 认证失败 → key 错了，换模型也没用
        400 参数错误 → 代码 bug，降级会掩盖问题

    如果无脑降级，你会把 bug 藏起来。

═══════════════════════════════════════════════════════════════════════════════
【用法】

    from fallback import FallbackRouter

    router = FallbackRouter([
        {"provider": "dashscope", "model": "qwen4-max"},
        {"provider": "dashscope", "model": "qwen-turbo"},
    ])

    r = router.chat([{"role": "user", "content": "你好"}])
    print(r["content"], r["level"])     # level=0 表示没降级
"""

import os
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from llm_client import (AuthError, BadRequestError, LLMClient,
                        ModelNotFoundError, RateLimitError, ServiceError,
                        TimeoutError_)


# ═══════════════════════════════════════════════════════════════════════════
class FallbackRouter:
    """
    降级路由。

    按顺序尝试多个模型，直到成功或全部失败。
    """

    def __init__(self, chain, limiter=None, max_retries_per_level=1,
                 verbose=False):
        """
        Args:
            chain: 降级链，从主到备
                    [{"provider": "dashscope", "model": "qwen4-max"},
                     {"provider": "dashscope", "model": "qwen-turbo"}]
            limiter: 限流器（共享）
            max_retries_per_level: 每级重试次数
        """
        self.chain = chain
        self.verbose = verbose

        # 为每一级建 client
        self.clients = []
        for i, item in enumerate(chain):
            try:
                c = LLMClient(
                    provider=item.get("provider"),
                    limiter=limiter,
                    max_retries=max_retries_per_level,
                )
                # 覆盖 model
                if item.get("model"):
                    c.default_model_override = item["model"]
                self.clients.append({
                    "client": c,
                    "model": item.get("model"),
                    "provider": item.get("provider"),
                    "label": item.get("label") or item.get("model") or item.get("provider"),
                })
            except Exception as e:
                if verbose:
                    print("  [降级链] 跳过 %s：%s" % (item, e))

        if not self.clients:
            raise RuntimeError("降级链为空，没有任何可用模型")

        # 统计
        self.stats = {
            "total_calls": 0,
            "level_hits": [0] * len(self.clients),   # 每级命中次数
            "fatal_errors": 0,                        # 不可降级的错误
            "all_failed": 0,
        }

    def chat(self, messages, tools=None, max_tokens=None, timeout=None):
        """
        按降级链尝试。

        Returns:
            {
                "content": ..., "tool_calls": ..., "finish_reason": ...,
                "level": int,          # 0=主模型, 1=第一备选, ...
                "label": str,          # 实际用的模型名
                "attempts": [...],     # 每一级的尝试记录
                "elapsed": float,
            }

        Raises:
            AuthError / BadRequestError（不可降级的错误，直接抛）
            RuntimeError（全部失败）
        """
        self.stats["total_calls"] += 1
        t0 = time.time()
        attempts = []
        last_err = None

        for level, item in enumerate(self.clients):
            client = item["client"]
            label = item["label"]

            if self.verbose:
                print("  [降级] 第 %d 级：%s" % (level, label))

            try:
                r = client.chat(
                    messages,
                    tools=tools,
                    max_tokens=max_tokens,
                    timeout=timeout,
                    model=item["model"],
                    use_fallback=False,     # 走自己的链路，不用 inner fallback
                )
                self.stats["level_hits"][level] += 1

                r["level"] = level
                r["label"] = label
                r["attempts"] = attempts
                r["elapsed"] = round(time.time() - t0, 2)
                return r

            except (AuthError, BadRequestError) as e:
                # 【关键】不可降级：直接抛
                #   401/403 = key 错了，换模型没用
                #   400    = 代码 bug，降级会掩盖
                self.stats["fatal_errors"] += 1
                attempts.append({
                    "level": level,
                    "label": label,
                    "error": "FATAL: %s" % str(e)[:100],
                })
                if self.verbose:
                    print("    ❌ 不可降级错误：%s" % str(e)[:80])
                raise

            except ModelNotFoundError as e:
                # 【可以降级，但要警告】
                #   模型下线了 → 换模型
                #   配置写错了 → 降级会掩盖，所以记 WARNING
                self.stats["warnings"] = self.stats.get("warnings", 0) + 1
                attempts.append({
                    "level": level,
                    "label": label,
                    "error": "MODEL_NOT_FOUND: %s" % str(e)[:100],
                })
                last_err = e

                if self.verbose:
                    print("    ⚠️ 模型不存在，降级（注意检查配置）：%s" % str(e)[:80])
                continue

            except Exception as e:
                # 可降级：记下，试下一级
                attempts.append({
                    "level": level,
                    "label": label,
                    "error": str(e)[:100],
                })
                last_err = e

                if self.verbose:
                    print("    ⚠️ 失败，试下一级：%s" % str(e)[:80])
                continue

        # 全部失败
        self.stats["all_failed"] += 1
        raise RuntimeError(
            "降级链全部失败（%d 级）：%s" % (
                len(self.clients), str(last_err)[:200]))

    def stats_report(self):
        s = dict(self.stats)
        s["level_hits"] = list(s["level_hits"])
        if s["total_calls"]:
            s["fallback_rate"] = round(
                100 * sum(s["level_hits"][1:]) / s["total_calls"], 1)
        else:
            s["fallback_rate"] = 0
        return s


# ═══════════════════════════════════════════════════════════════════════════
# 自测
# ═══════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    print("=" * 70)
    print("fallback 自测")
    print("=" * 70)
    print()

    from llm_client import load_provider_config

    try:
        cfg = load_provider_config()
        model = cfg["model"]
        provider = cfg["provider"]
    except Exception as e:
        print("❌ 配置失败：%s" % e)
        sys.exit(1)

    print("当前配置：%s / %s" % (provider, model))
    print()

    # ---- 测试 1：只有一级（正常） ----
    print("【测试 1：单级降级链】")
    print()

    router = FallbackRouter(
        [{"provider": provider, "model": model}],
        verbose=True,
    )

    try:
        r = router.chat(
            [{"role": "user", "content": "说一个字"}],
            max_tokens=60,
        )
        print("  ✅ 成功")
        print("     回答：%r" % r["content"][:30])
        print("     level：%d（0=没降级）" % r["level"])
        print("     label：%s" % r["label"])
        print("     耗时：%.2f 秒" % r["elapsed"])
    except Exception as e:
        print("  ❌ 失败：%s" % e)

    print()

    # ---- 测试 2：两级（第二级是假配置） ----
    print("【测试 2：降级链里有一个不存在的模型】")
    print()

    router2 = FallbackRouter(
        [
            {"provider": provider, "model": "不存在的模型-xxx", "label": "主(假)"},
            {"provider": provider, "model": model, "label": "备(真)"},
        ],
        max_retries_per_level=0,
        verbose=True,
    )

    try:
        r = router2.chat(
            [{"role": "user", "content": "说一个字"}],
            max_tokens=60,
        )
        print("  ✅ 降级成功")
        print("     level：%d（1=降到了第 2 级）" % r["level"])
        print("     label：%s" % r["label"])
        print("     尝试记录：")
        for a in r["attempts"]:
            print("       L%d %s → %s" % (a["level"], a["label"], a["error"][:60]))
    except Exception as e:
        print("  ❌ 失败：%s" % e)

    print()

    # ---- 测试 3：不可降级的错误 ----
    print("【测试 3：不可降级的错误（错误的 key）】")
    print()

    # 临时改一个错误的 key
    import llm_client
    orig_loader = llm_client.load_provider_config

    def bad_loader(p=None):
        c = orig_loader(p)
        c["api_key"] = "sk-xxxxxxxxxxxxxxxxxxxxxxxx"
        return c

    llm_client.load_provider_config = bad_loader

    try:
        router3 = FallbackRouter(
            [
                {"provider": provider, "model": model, "label": "主"},
                {"provider": provider, "model": model, "label": "备"},
            ],
            max_retries_per_level=0,
            verbose=True,
        )
        router3.chat([{"role": "user", "content": "hi"}], max_tokens=10)
        print("  ⚠️ 居然成功了？")
    except AuthError as e:
        print("  ✅ 正确抛出了 AuthError（没有降级）")
        print("     %s" % str(e)[:100])
        print()
        print("     这说明：认证失败不会被降级掩盖。")
    except Exception as e:
        print("  其他错误：%s" % type(e).__name__)
        print("  %s" % str(e)[:150])
    finally:
        llm_client.load_provider_config = orig_loader

    print()

    # ---- 统计 ----
    print("【统计】")
    for k, v in router.stats_report().items():
        print("  %-16s %s" % (k, v))

    print()
    print("=" * 70)