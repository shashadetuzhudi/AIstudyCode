r"""
health_check.py —— 三级健康检查（M10）

═══════════════════════════════════════════════════════════════════════════════
【为什么 /health 不够】

    第二阶段踩过的坑：
        TCP 8082 LISTENING  PID 9712
        Get-Process -Id 9712 → 找不到进程（幽灵端口）
        但 /health 照样返回 {"status": "ok"}
        实际请求全部超时

    云端更麻烦：DashScope 根本没有 /health 端点。

═══════════════════════════════════════════════════════════════════════════════
【三级检查】

    第 1 级：网络可达
        TCP 443 能不能连上
        → 只说明"服务器活着"

    第 2 级：认证有效
        发一个请求看 HTTP 状态
        → 401 = key 有问题

    第 3 级：能真实推理 ★
        max_tokens=5 的请求，看 content 非空
        → 这才叫健康

═══════════════════════════════════════════════════════════════════════════════
【用法】

    from health_check import HealthChecker

    hc = HealthChecker()
    r = hc.check_all()
    print(r["healthy"], r["level"])
"""

import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

import os

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from llm_client import (AuthError, BadRequestError, RateLimitError,
                        ServiceError, TimeoutError_, load_provider_config)


# ═══════════════════════════════════════════════════════════════════════════
class HealthChecker:
    """
    三级健康检查器。
    """

    def __init__(self, provider=None, timeout_net=5, timeout_infer=30):
        """
        Args:
            provider:       供应商（local / dashscope）
            timeout_net:    网络检查超时
            timeout_infer:  推理检查超时（要短，不能卡很久）
        """
        self.cfg = load_provider_config(provider)
        self.timeout_net = timeout_net
        self.timeout_infer = timeout_infer

        # 上一次检查结果（用于判断"从健康变不健康"）
        self.last_healthy = None

    # --------------------------------------------------------
    # 第 1 级：网络
    # --------------------------------------------------------
    def check_network(self):
        """
        TCP 连接检查。

        Returns:
            {"ok": bool, "detail": str, "ms": float}
        """
        base = self.cfg["base_url"]
        parsed = urllib.parse.urlparse(base)
        host = parsed.hostname
        port = parsed.port or (443 if parsed.scheme == "https" else 80)

        t0 = time.time()
        try:
            sock = socket.create_connection((host, port), timeout=self.timeout_net)
            sock.close()
            ms = (time.time() - t0) * 1000
            return {
                "ok": True,
                "detail": "%s:%d 可达" % (host, port),
                "ms": round(ms, 1),
            }
        except Exception as e:
            ms = (time.time() - t0) * 1000
            return {
                "ok": False,
                "detail": "%s:%d 不可达：%s" % (host, port, str(e)[:100]),
                "ms": round(ms, 1),
            }

    # --------------------------------------------------------
    # 第 2 级：认证
    # --------------------------------------------------------
    def check_auth(self):
        """
        发一个最小请求，看能不能通过认证。

        不用 max_tokens=1，因为有的模型最少要 2。

        Returns:
            {"ok": bool, "detail": str, "status": int, "ms": float}
        """
        cfg = self.cfg
        url = cfg["base_url"].rstrip("/") + "/chat/completions"

        import json
        body = {
            "model": cfg["model"],
            "messages": [{"role": "user", "content": "hi"}],
            "max_tokens": 2,
            "temperature": 0,
        }

        headers = {"Content-Type": "application/json"}
        if cfg["api_key"]:
            headers["Authorization"] = "Bearer " + cfg["api_key"]

        req = urllib.request.Request(
            url,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )

        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_infer) as r:
                r.read()
            ms = (time.time() - t0) * 1000
            return {
                "ok": True,
                "detail": "认证通过",
                "status": 200,
                "ms": round(ms, 1),
            }
        except urllib.error.HTTPError as e:
            ms = (time.time() - t0) * 1000
            if e.code in (401, 403):
                return {
                    "ok": False,
                    "detail": "认证失败（%d）—— api_key 无效或过期" % e.code,
                    "status": e.code,
                    "ms": round(ms, 1),
                }
            if e.code == 429:
                return {
                    "ok": False,
                    "detail": "被限流（429）—— 但 key 是有效的",
                    "status": e.code,
                    "ms": round(ms, 1),
                }
            if e.code in (400, 404):
                body_err = e.read().decode("utf-8", errors="ignore")
                return {
                    "ok": False,
                    "detail": "请求错误（%d）：%s" % (e.code, body_err[:100]),
                    "status": e.code,
                    "ms": round(ms, 1),
                }
            return {
                "ok": False,
                "detail": "HTTP %d" % e.code,
                "status": e.code,
                "ms": round(ms, 1),
            }
        except Exception as e:
            ms = (time.time() - t0) * 1000
            return {
                "ok": False,
                "detail": "请求失败：%s" % str(e)[:100],
                "status": 0,
                "ms": round(ms, 1),
            }

    # --------------------------------------------------------
    # 第 3 级：真实推理
    # --------------------------------------------------------
    def check_inference(self):
        """
        发一个真实推理请求，看有没有实际输出。

        【重要：推理模型的特殊性】

            qwen4-max 这类"推理模型"会先输出 reasoning_content（思考过程），
            再输出 content（正式回答）。

            如果 max_tokens 太小，token 全被思考过程吃光，
            content 会是空的，finish_reason=length。

            实测：
                max_tokens=5~20  → content 空，reasoning 有内容
                max_tokens=50    → content="好"，reasoning 有内容

            所以这里要：
                ① max_tokens 给够（至少 50）
                ② 同时检查 reasoning_content，只要有一个非空就算健康

        Returns:
            {"ok": bool, "detail": str, "content": str, "ms": float}
        """
        cfg = self.cfg
        url = cfg["base_url"].rstrip("/") + "/chat/completions"

        import json
        body = {
            "model": cfg["model"],
            "messages": [{"role": "user", "content": "回复一个字"}],
            # 【关键】推理模型需要足够的 token 才能吐出 content
            "max_tokens": 60,
            "temperature": 0,
        }

        headers = {"Content-Type": "application/json"}
        if cfg["api_key"]:
            headers["Authorization"] = "Bearer " + cfg["api_key"]

        req = urllib.request.Request(
            url,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )

        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_infer) as r:
                raw = r.read()
            ms = (time.time() - t0) * 1000

            data = json.loads(raw.decode("utf-8"))
            choices = data.get("choices") or []
            if not choices:
                return {
                    "ok": False,
                    "detail": "响应里没有 choices",
                    "content": "",
                    "ms": round(ms, 1),
                }

            msg = choices[0].get("message", {})
            finish = choices[0].get("finish_reason", "")

            content = (msg.get("content") or "").strip()
            reasoning = (msg.get("reasoning_content") or "").strip()

            # 【关键】content 或 reasoning 有一个非空，就说明模型在干活
            if content:
                return {
                    "ok": True,
                    "detail": "推理正常（content %d 字符）" % len(content),
                    "content": content[:30],
                    "kind": "content",
                    "ms": round(ms, 1),
                }

            if reasoning:
                return {
                    "ok": True,
                    "detail": "推理正常（推理模型，reasoning %d 字符，content 因 token 用尽为空）"
                              % len(reasoning),
                    "content": reasoning[:30],
                    "kind": "reasoning",
                    "ms": round(ms, 1),
                }

            return {
                "ok": False,
                "detail": "模型返回空内容（finish_reason=%s）" % finish,
                "content": "",
                "ms": round(ms, 1),
            }

        except Exception as e:
            ms = (time.time() - t0) * 1000
            return {
                "ok": False,
                "detail": "推理失败：%s" % str(e)[:100],
                "content": "",
                "ms": round(ms, 1),
            }

    # --------------------------------------------------------
    # 综合检查
    # --------------------------------------------------------
    def check_all(self):
        """
        三级全查。

        Returns:
            {
                "healthy": bool,
                "level": int,            # 通过到第几级（0/1/2/3）
                "provider": str,
                "model": str,
                "network": {...},
                "auth": {...},
                "inference": {...},
                "total_ms": float,
                "changed": bool,         # 状态是否变化
            }
        """
        t0 = time.time()

        net = self.check_network()
        auth = None
        infer = None

        if net["ok"]:
            auth = self.check_auth()
            if auth["ok"]:
                infer = self.check_inference()

        # 算通过的级别
        level = 0
        if net["ok"]:
            level = 1
            if auth and auth["ok"]:
                level = 2
                if infer and infer["ok"]:
                    level = 3

        healthy = (level == 3)

        # 状态变化
        changed = (self.last_healthy is not None and self.last_healthy != healthy)
        self.last_healthy = healthy

        return {
            "healthy": healthy,
            "level": level,
            "provider": self.cfg["provider"],
            "model": self.cfg["model"],
            "network": net,
            "auth": auth,
            "inference": infer,
            "total_ms": round((time.time() - t0) * 1000, 1),
            "changed": changed,
        }

    # --------------------------------------------------------
    def wait_until_healthy(self, timeout=300, interval=5, verbose=True):
        """
        等健康（用于启动时）。

        Returns:
            (是否健康, 最后一次检查结果)
        """
        t0 = time.time()
        while time.time() - t0 < timeout:
            r = self.check_all()
            if r["healthy"]:
                if verbose:
                    print("  ✅ 服务健康（第 %d 级，%.0f ms）" % (
                        r["level"], r["total_ms"]))
                return True, r

            if verbose:
                print("  ⏳ 第 %d 级失败：%s" % (
                    r["level"] + 1,
                    (r["network"] if not r["network"]["ok"]
                     else r["auth"] if not (r["auth"] or {}).get("ok")
                     else r["inference"])["detail"][:80]))

            time.sleep(interval)

        return False, r


# ═══════════════════════════════════════════════════════════════════════════
# 自测
# ═══════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    print("=" * 70)
    print("health_check 自测")
    print("=" * 70)
    print()

    try:
        hc = HealthChecker()
    except Exception as e:
        print("❌ 配置失败：%s" % e)
        sys.exit(1)

    print("配置：%s / %s" % (hc.cfg["provider"], hc.cfg["model"]))
    print()

    # ---- 逐级检查 ----
    print("【第 1 级：网络】")
    r1 = hc.check_network()
    print("  %s %s（%.0f ms）" % ("✅" if r1["ok"] else "❌", r1["detail"], r1["ms"]))
    print()

    print("【第 2 级：认证】")
    r2 = hc.check_auth()
    print("  %s %s（%d，%.0f ms）" % (
        "✅" if r2["ok"] else "❌", r2["detail"], r2["status"], r2["ms"]))
    print()

    print("【第 3 级：真实推理】")
    r3 = hc.check_inference()
    print("  %s %s（%.0f ms）" % ("✅" if r3["ok"] else "❌", r3["detail"], r3["ms"]))
    if r3.get("content"):
        print("  返回：%r" % r3["content"])
    print()

    # ---- 综合 ----
    print("【综合检查】")
    r = hc.check_all()
    print("  健康：%s" % ("✅ 是" if r["healthy"] else "❌ 否"))
    print("  通过级别：%d / 3" % r["level"])
    print("  总耗时：%.0f ms" % r["total_ms"])
    print()

    if r["level"] < 3:
        print("  ⚠️ 未达到第 3 级，说明：")
        if r["level"] == 0:
            print("     网络不通 —— 检查网络/防火墙")
        elif r["level"] == 1:
            print("     认证失败 —— 检查 api_key")
        elif r["level"] == 2:
            print("     推理失败 —— 模型名是否正确？配额够吗？")

    print()
    print("=" * 70)