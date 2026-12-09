r"""
llm_client.py —— 云端 LLM 客户端（M10）

═══════════════════════════════════════════════════════════════════════════════
【这个文件做什么】

    包一层 M9 的 call_model，加上生产化必需的能力：
        ① 限流（令牌桶）
        ② 重试（指数退避 + 抖动）
        ③ 降级（主模型 → 备用模型）
        ④ 指标记录（TTFT / E2E / 错误码）

═══════════════════════════════════════════════════════════════════════════════
【和 M9 的关系】

    M9 的 agent_core.call_model：只管发请求
    M10 的 LLMClient：         发请求 + 生产级保护

    M10 复用 M9 的 config.ini，不重复配 key。

═══════════════════════════════════════════════════════════════════════════════
【用法】

    from llm_client import LLMClient

    client = LLMClient(provider="dashscope")
    r = client.chat([{"role": "user", "content": "你好"}])
    print(r["content"], r["ttft"], r["elapsed"])
"""

import json
import os
import random
import sys
import time
import urllib.error
import urllib.request

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


HERE = os.path.dirname(os.path.abspath(__file__))
M9_SCRIPTS = os.path.abspath(
    os.path.join(HERE, "..", "..", "M9_Agent编排", "scripts"))

if M9_SCRIPTS not in sys.path:
    sys.path.insert(0, M9_SCRIPTS)


# ═══════════════════════════════════════════════════════════════════════════
# 错误分类（决定要不要重试/降级）
# ═══════════════════════════════════════════════════════════════════════════
class RateLimitError(Exception):
    """429 限流。"""
    pass


class ServiceError(Exception):
    """5xx 服务故障。"""
    pass


class TimeoutError_(Exception):
    """超时。"""
    pass


class AuthError(Exception):
    """401/403 认证失败——【不可重试，不可降级】。"""
    pass


class BadRequestError(Exception):
    """400 参数错误——【不可重试，不可降级】（代码 bug）。"""
    pass


class ModelNotFoundError(Exception):
    """
    404 模型不存在。

    【可以降级】—— 这个模型下线了，换个模型可能能跑。
    但要注意：如果是配置写错了，降级会掩盖问题。
    所以降级后要记录一条 WARNING。
    """
    pass


# 哪些可以重试
RETRYABLE = (RateLimitError, ServiceError, TimeoutError_)
# 哪些降级没意义（代码/凭据错误）
FATAL = (AuthError, BadRequestError)
# 哪些"可以降级但要记警告"（配置问题）
DEGRADABLE_WITH_WARNING = (ModelNotFoundError,)
# 【所有要原样抛出的类型】——不要被包装成 RuntimeError
PASSTHROUGH = FATAL + DEGRADABLE_WITH_WARNING


# ═══════════════════════════════════════════════════════════════════════════
# 配置加载（复用 M9 的 config.ini）
# ═══════════════════════════════════════════════════════════════════════════
def load_provider_config(provider=None):
    """
    从 M9 的 config.ini 读配置。

    Returns:
        {"provider", "base_url", "model", "api_key", "timeout"}
    """
    try:
        from agent_core import load_config
        cfg = load_config(provider)
        return {
            "provider": cfg["provider"],
            "base_url": cfg["base_url"],
            "model": cfg["model"],
            "api_key": cfg["api_key"],
            "timeout": cfg["timeout"],
        }
    except Exception as e:
        raise RuntimeError(
            "读取 M9 配置失败：%s\n"
            "请确认 ../M9_Agent编排/config.ini 存在且填好了 api_key" % e
        ) from None


# ═══════════════════════════════════════════════════════════════════════════
# 底层：发一次 HTTP 请求
# ═══════════════════════════════════════════════════════════════════════════
def _post(url, body, api_key, timeout):
    """
    发 POST，返回 (data, ttft, elapsed)。

    用流式读法来测 TTFT：读到第一块数据就算 TTFT。
    但为简单起见，这里先发非流式，用"响应头到达时间"近似 TTFT。
    """
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = "Bearer " + api_key

    req = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )

    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
        elapsed = time.time() - t0
        data = json.loads(raw.decode("utf-8"))
        return data, elapsed, elapsed
    except urllib.error.HTTPError as e:
        err = e.read().decode("utf-8", errors="ignore")
        elapsed = time.time() - t0

        # 分类
        if e.code == 429:
            raise RateLimitError("429 限流：%s" % err[:200])
        if e.code in (401, 403):
            raise AuthError("认证失败（%d）：%s" % (e.code, err[:200]))
        if e.code == 404:
            # 模型不存在 → 可以降级（换模型）
            raise ModelNotFoundError("模型不存在（404）：%s" % err[:200])
        if e.code == 400:
            # 400 参数错误 → 代码 bug，不降级
            raise BadRequestError("请求错误（400）：%s" % err[:200])
        if 500 <= e.code < 600:
            raise ServiceError("%d 服务故障：%s" % (e.code, err[:200]))

        raise BadRequestError("HTTP %d：%s" % (e.code, err[:200]))

    except urllib.error.URLError as e:
        msg = str(e)
        if "timed out" in msg.lower() or "timeout" in msg.lower():
            raise TimeoutError_("超时（%s 秒）：%s" % (timeout, msg[:150]))
        raise ServiceError("连接失败：%s" % msg[:200])


# ═══════════════════════════════════════════════════════════════════════════
# LLMClient
# ═══════════════════════════════════════════════════════════════════════════
class LLMClient:
    """
    生产级 LLM 客户端。

    能力：
        · 限流（可插拔的 limiter）
        · 重试（指数退避 + 抖动）
        · 降级（fallback_provider）
        · 指标记录
    """

    def __init__(self, provider=None, fallback_provider=None,
                 limiter=None, max_retries=3, base_wait=1.0,
                 temperature=0.1, max_tokens=400):
        """
        Args:
            provider:           主供应商（local / dashscope）
            fallback_provider:  降级供应商（可以传另一个 provider）
            limiter:            限流器（需要有 acquire() 方法）
            max_retries:        最大重试次数
            base_wait:          退避基数（1s → 2s → 4s）
        """
        self.cfg = load_provider_config(provider)
        self.fallback_cfg = None
        if fallback_provider:
            try:
                self.fallback_cfg = load_provider_config(fallback_provider)
            except Exception:
                pass

        self.limiter = limiter
        self.max_retries = max_retries
        self.base_wait = base_wait
        self.temperature = temperature
        self.max_tokens = max_tokens

        # 统计
        self.stats = {
            "calls": 0,
            "success": 0,
            "failed": 0,
            "retries": 0,
            "fallbacks": 0,
            "rate_limited": 0,
            "fatal": 0,
        }

    # --------------------------------------------------------
    # 主入口
    # --------------------------------------------------------
    def chat(self, messages, tools=None, max_tokens=None, timeout=None,
             model=None, use_fallback=True):
        """
        发一次对话请求（带重试和降级）。

        Returns:
            {
                "content": str,
                "tool_calls": [...],
                "finish_reason": str,
                "elapsed": float,
                "ttft": float,
                "provider": str,
                "model": str,
                "retries": int,
                "fell_back": bool,
            }

        Raises:
            AuthError / BadRequestError（不可降级）
            RuntimeError（全部失败）
        """
        cfg = self.cfg
        last_err = None

        # ---- 重试循环 ----
        # 【注意】max_retries 至少为 1，否则循环不执行，last_err 一直是 None
        n_tries = max(1, self.max_retries)

        for attempt in range(n_tries):
            try:
                return self._call_once(
                    cfg,
                    messages,
                    tools=tools,
                    max_tokens=max_tokens,
                    timeout=timeout,
                    model=model,
                    attempt=attempt,
                )
            except FATAL:
                # 认证/参数错误：直接抛，不重试不降级
                self.stats["fatal"] += 1
                raise
            except RETRYABLE as e:
                last_err = e
                self.stats["retries"] += 1

                if isinstance(e, RateLimitError):
                    self.stats["rate_limited"] += 1

                if attempt < n_tries - 1:
                    # 指数退避 + 抖动
                    wait = self.base_wait * (2 ** attempt)
                    wait *= (0.5 + random.random())      # 抖动
                    time.sleep(wait)
                    continue
                break
            except Exception as e:
                # 【重要】PASSTHROUGH 类型（认证/参数/模型不存在）原样抛出
                # 让上层（FallbackRouter）能正确识别，不要包装成 RuntimeError
                if isinstance(e, PASSTHROUGH):
                    self.stats["fatal"] += 1
                    raise
                last_err = e
                break

        # ---- 【关键】如果最后一次是 PASSTHROUGH 类错误，保留原类型抛出 ----
        if isinstance(last_err, PASSTHROUGH):
            self.stats["failed"] += 1
            raise last_err

        # ---- 降级 ----
        if use_fallback and self.fallback_cfg:
            self.stats["fallbacks"] += 1
            try:
                return self._call_once(
                    self.fallback_cfg,
                    messages,
                    tools=tools,
                    max_tokens=max_tokens,
                    timeout=timeout,
                    model=None,
                    attempt=0,
                    is_fallback=True,
                )
            except FATAL:
                raise
            except Exception as e:
                last_err = e

        self.stats["failed"] += 1
        # 【重要】保留原始错误信息，不要只报 None
        detail = str(last_err) if last_err else "未知错误"
        err_type = type(last_err).__name__ if last_err else "Unknown"
        raise RuntimeError(
            "%s: %s" % (err_type, detail[:400])) from last_err

    # --------------------------------------------------------
    def _call_once(self, cfg, messages, tools=None, max_tokens=None,
                   timeout=None, model=None, attempt=0, is_fallback=False):
        """发一次请求（不重试）。"""
        # ---- 限流 ----
        if self.limiter is not None:
            self.limiter.acquire()

        url = cfg["base_url"].rstrip("/") + "/chat/completions"
        model_name = model or cfg["model"]
        to = timeout or cfg["timeout"]

        body = {
            "model": model_name,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": max_tokens or self.max_tokens,
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"

        self.stats["calls"] += 1

        data, ttft, elapsed = _post(url, body, cfg["api_key"], to)

        choice = data["choices"][0]
        msg = choice["message"]

        raw_tcs = msg.get("tool_calls") or []
        tool_calls = []
        for tc in raw_tcs:
            fn = tc.get("function", {})
            tool_calls.append({
                "name": fn.get("name", ""),
                "args": fn.get("arguments", "{}"),
                "id": tc.get("id", "call_%d" % len(tool_calls)),
            })

        self.stats["success"] += 1

        content = (msg.get("content") or "").strip()
        reasoning = (msg.get("reasoning_content") or "").strip()

        # 【兼容推理模型】
        # qwen4-max 这类模型会先输出 reasoning_content，再输出 content。
        # 如果 max_tokens 用完，content 可能是空的但 reasoning 有内容。
        # 这种情况下不算"无输出"，把 reasoning 也返回。
        return {
            "content": content,
            "reasoning": reasoning,
            "tool_calls": tool_calls,
            "finish_reason": choice.get("finish_reason", ""),
            "elapsed": round(elapsed, 2),
            "ttft": round(ttft, 2),
            "provider": cfg["provider"],
            "model": model_name,
            "retries": attempt,
            "fell_back": is_fallback,
            "usage": data.get("usage", {}),
        }

    # --------------------------------------------------------
    def stats_report(self):
        """返回统计。"""
        s = dict(self.stats)
        if s["calls"]:
            s["success_rate"] = round(100 * s["success"] / s["calls"], 1)
        else:
            s["success_rate"] = 0
        return s


# ═══════════════════════════════════════════════════════════════════════════
# 自测
# ═══════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    print("=" * 70)
    print("llm_client 自测")
    print("=" * 70)
    print()

    # ---- 配置 ----
    try:
        cfg = load_provider_config()
        print("配置加载成功：")
        print("  provider: %s" % cfg["provider"])
        print("  base_url: %s" % cfg["base_url"])
        print("  model:    %s" % cfg["model"])
        print("  api_key:  %s" % ("已配置" if cfg["api_key"] else "未配置"))
    except Exception as e:
        print("❌ 配置加载失败：%s" % e)
        print()
        print("请先配置 M9 的 config.ini")
        sys.exit(1)

    print()

    # ---- 发一个请求 ----
    print("发测试请求...")
    client = LLMClient()

    try:
        t0 = time.time()
        r = client.chat(
            [{"role": "user", "content": "说一个字"}],
            max_tokens=10,
        )
        print("✅ 成功")
        print("  回答：%s" % r["content"][:50])
        print("  provider: %s / %s" % (r["provider"], r["model"]))
        print("  TTFT: %.2f 秒" % r["ttft"])
        print("  E2E:  %.2f 秒" % r["elapsed"])
        print("  重试：%d" % r["retries"])
        print("  降级：%s" % r["fell_back"])
    except Exception as e:
        print("❌ 失败：%s" % e)

    print()
    print("统计：")
    for k, v in client.stats_report().items():
        print("  %-16s %s" % (k, v))

    print()
    print("=" * 70)