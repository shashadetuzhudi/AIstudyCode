r"""
tool_loop.py —— 四步循环引擎（M4 最核心的模块）

【这就是工具调用的全部机制】

    ┌──────────────────────────────────────────────┐
    │  messages = [{"role":"user","content":"..."}] │
    └────────────────┬─────────────────────────────┘
                     ↓
         ┌───────────────────────┐
         │ 调模型（带 tools）     │◄──────┐
         └───────────┬───────────┘       │
                     ↓                    │
            ┌────────────────┐            │
            │ 有 tool_calls? │            │
            └───┬────────┬───┘            │
             否 │        │ 是              │
                ↓        ↓                │
            ┌──────┐  ┌──────────────┐    │
            │ 返回 │  │ 执行工具      │    │
            │ 答案 │  │ 结果加进 messages│──┘
            └──────┘  └──────────────┘
                             （循环，最多 N 轮）

【三个必须记住的点】

    ① 模型不会执行任何东西 —— 它只输出 tool_calls
    ② 执行永远在你的代码里 —— execute() 那一步
    ③ 结果要用 role="tool" 塞回去 —— 否则模型不知道发生了什么

【为什么必须有 max_rounds】

    模型可能：
        - 反复调同一个工具（死循环）
        - 工具报错后不断重试
        - 永远不给出最终答案

    没有轮次上限会卡死。实践中 3~5 轮足够。

【用法】

    from tool_loop import ToolLoop

    loop = ToolLoop(base_url="http://127.0.0.1:8083", model="qwen7b-base")
    r = loop.run("17 乘 23 等于几")
    print(r["reply"])
    print(r["tool_calls"])    # 看调了什么
"""

import json
import sys
import time
import urllib.request

from tools import TOOLS, execute

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


class ToolLoop:
    def __init__(
        self,
        base_url="http://127.0.0.1:8083",
        model="qwen7b-base",
        tools=None,
        max_rounds=5,
        temperature=0.1,
        max_tokens=400,
        system_prompt=None,
        verbose=False,
        max_context_tokens=1800,     # 见下方说明
        max_tool_result_chars=1200,  # 工具结果最大字符数
        request_timeout=120,         # 单次请求超时（秒）
    ):
        """
        参数：
            base_url              llama-server 地址
            model                 模型名
            tools                 工具定义（默认用 tools.py 里的 4 个）
            max_rounds            最大调用轮次（防死循环）
            temperature           温度（工具调用要低，求稳定）
            max_tokens            单次生成上限
            system_prompt         可选：系统提示词
            verbose               是否打印每轮细节
            max_context_tokens    【关键】上下文预算

                实测发现：llama-server 实际 n_ctx 可能是 2048（不是启动参数里的 4096）。
                工具调用会把 messages 越滚越长：
                    第1轮 user ~20 token
                    第2轮 +tool_calls+tool结果 ~500 token
                    第3轮 再来一次 search_knowledge ~1200 token
                累积到 3~4 次就爆 2048，server 直接返回 400。

                所以这里设 1800 作为安全预算：
                    1800（历史）+ 400（max_tokens）= 2200 > 2048
                实际会触发裁剪，让总请求不超过上下文。

            max_tool_result_chars 单个工具结果最多保留多少字符
                search_knowledge 一次返回 2 篇 × 600 字 = 1200 字，
                多调两次就 2400 字。这里截断到 1200 字防止撑爆。
        """
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.tools = tools if tools is not None else TOOLS
        self.max_rounds = max_rounds
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.system_prompt = system_prompt
        self.verbose = verbose
        self.max_context_tokens = max_context_tokens
        self.max_tool_result_chars = max_tool_result_chars
        self.request_timeout = request_timeout

        # 统计
        self.stats = {
            "api_calls": 0,
            "tool_calls": 0,
            "total_time": 0.0,
            "truncations": 0,    # 裁剪次数
            "retries": 0,        # 400 重试次数
        }

    # --------------------------------------------------------
    # 【新增】粗略估算 token 数
    # --------------------------------------------------------
    @staticmethod
    def _estimate_tokens(messages):
        """
        粗略估算 token 数。

        中文 1 字 ≈ 1 token，英文 4 字符 ≈ 1 token。
        这个估算偏保守（高估），用来做安全预算足够。
        """
        total = 0
        for m in messages:
            content = m.get("content") or ""
            # content 可能是 None
            if isinstance(content, str):
                total += len(content)
            # 加上格式开销（role 名、分隔符等）
            total += 20
            # tool_calls 也要算
            if m.get("tool_calls"):
                total += len(json.dumps(m["tool_calls"], ensure_ascii=False))
        return total

    # --------------------------------------------------------
    # 【新增】裁剪历史，保留最近的内容
    # --------------------------------------------------------
    def _trim_messages(self, messages):
        """
        裁剪 messages 让总长度不超预算。

        策略：
            1. 永远保留 system（如果有）
            2. 永远保留第一条 user（原始问题）
            3. 从中间删（最早的 assistant/tool 交互）
            4. 如果还是太长，截断最后一条 tool 结果

        返回：裁剪后的 messages
        """
        if self._estimate_tokens(messages) <= self.max_context_tokens:
            return messages

        self.stats["truncations"] += 1

        # 分离必须保留的和可删的
        kept_head = []
        kept_tail = messages[:]

        # 保留 system
        if kept_tail and kept_tail[0].get("role") == "system":
            kept_head.append(kept_tail.pop(0))

        # 保留第一条 user
        for i, m in enumerate(kept_tail):
            if m.get("role") == "user":
                kept_head.append(kept_tail.pop(i))
                break

        # 从中间删，保留最后几条（最近的交互）
        MIN_TAIL = 3
        while kept_tail and len(kept_tail) > MIN_TAIL:
            candidate = kept_head + kept_tail
            if self._estimate_tokens(candidate) <= self.max_context_tokens:
                break
            kept_tail.pop(0)
            if self.verbose:
                print("  [裁剪] 删掉一条中间消息")

        result = kept_head + kept_tail

        # 还超，就截断 tool 结果
        if self._estimate_tokens(result) > self.max_context_tokens:
            for m in result:
                if m.get("role") == "tool" and isinstance(m.get("content"), str):
                    if len(m["content"]) > 600:
                        m["content"] = m["content"][:600] + "...[已截断]"
                        if self.verbose:
                            print("  [裁剪] 截断 tool 结果")

        return result

    # --------------------------------------------------------
    # 底层：调一次模型
    # --------------------------------------------------------
    def _call_api(self, messages, allow_tools=True, retry_depth=0):
        """
        调一次 /v1/chat/completions。

        【关键】带 400 错误兜底：
            如果 server 报 exceed_context_size_error，
            就裁剪 messages 后重试，最多重试 2 次。

        【重要】超时设置：
            默认 120 秒（不是 300）。
            7B 在 CPU 上单题正常 10~30 秒，超过 120 秒基本就是服务挂了。
            卡 300 秒会让整个批量测试停滞不前。

        返回 (message_dict, finish_reason, elapsed)
        """
        body = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }

        if allow_tools and self.tools:
            body["tools"] = self.tools
            body["tool_choice"] = "auto"

        req = urllib.request.Request(
            self.base_url + "/v1/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=self.request_timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except (TimeoutError, urllib.error.URLError) as e:
            # ---- 超时/连接失败：服务可能挂了，快速失败而不是死等 ----
            msg = str(e)
            is_timeout = ("timed out" in msg.lower()
                          or isinstance(e, TimeoutError)
                          or "timeout" in msg.lower())
            tag = "超时" if is_timeout else "连接失败"
            raise RuntimeError(
                "%s：%s（请求耗时已达 %.0f 秒上限）。"
                "请检查 8082 服务是否还在运行。" % (
                    tag, msg[:150], self.request_timeout)
            ) from None

        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="ignore")

            # ---- 400：上下文超限，裁剪后重试 ----
            is_ctx_error = (
                e.code == 400
                and ("exceed_context_size" in err_body
                     or "exceeds the available context" in err_body)
            )

            if is_ctx_error and retry_depth < 2 and len(messages) > 2:
                self.stats["retries"] += 1
                if self.verbose:
                    print("  [400] 上下文超限，裁剪后重试（第 %d 次）" % (retry_depth + 1))

                # 强制收紧预算后裁剪
                self.max_context_tokens = int(self.max_context_tokens * 0.6)
                trimmed = self._trim_messages(messages)

                # 还不行就暴力截断：只留最后 2 条 + 第一条 user
                if self._estimate_tokens(trimmed) > self.max_context_tokens:
                    kept = []
                    if trimmed and trimmed[0].get("role") == "system":
                        kept.append(trimmed[0])
                    users = [m for m in trimmed if m.get("role") == "user"]
                    if users:
                        kept.append(users[-1])
                    # 加最后两条
                    for m in trimmed[-2:]:
                        if m not in kept:
                            kept.append(m)
                    trimmed = kept

                if self.verbose:
                    print("  [400] 裁剪后估算 %d token（原 %d 条消息 → %d 条）"
                          % (self._estimate_tokens(trimmed), len(messages), len(trimmed)))

                return self._call_api(trimmed, allow_tools, retry_depth + 1)

            # ---- 其他错误：抛出（由上层工具捕获）----
            raise RuntimeError(
                "HTTP %d: %s" % (e.code, err_body[:300])
            ) from None

        elapsed = time.time() - t0

        self.stats["api_calls"] += 1
        self.stats["total_time"] += elapsed

        choice = data["choices"][0]
        return choice["message"], choice.get("finish_reason", ""), elapsed

    # --------------------------------------------------------
    # 主循环
    # --------------------------------------------------------
    def run(self, user_input, extra_messages=None):
        """
        跑完整的四步循环。

        返回 dict：
            reply          最终回答
            tool_calls     本次调用的工具列表 [(name, args, result), ...]
            rounds         实际循环了几轮
            api_calls      调了几次模型
            elapsed        总耗时
            messages       完整消息历史（便于调试）
            finish_reason  最后一次的 finish_reason

        注意：这里【不会抛异常】。任何意外都变成 reply 里的错误说明，
              保证批量测试时一条失败不影响后续。
        """
        try:
            return self._run_inner(user_input, extra_messages)
        except Exception as e:
            return {
                "reply": "（执行异常：%s）" % str(e)[:200],
                "tool_calls": [],
                "rounds": 0,
                "api_calls": self.stats.get("api_calls", 0),
                "elapsed": 0.0,
                "messages": [],
                "finish_reason": "exception",
                "error": str(e)[:500],
            }

    def _run_inner(self, user_input, extra_messages=None):
        """实际执行逻辑（异常由 run() 兜底）。"""
        t_start = time.time()
        self.stats = {"api_calls": 0, "tool_calls": 0,
                      "total_time": 0.0, "truncations": 0, "retries": 0}

        # ---- 初始化消息 ----
        messages = []
        if self.system_prompt:
            messages.append({"role": "system", "content": self.system_prompt})
        if extra_messages:
            messages.extend(extra_messages)
        messages.append({"role": "user", "content": user_input})

        all_tool_calls = []
        rounds = 0
        last_finish = ""

        # ---- 循环 ----
        for rnd in range(1, self.max_rounds + 1):
            rounds = rnd

            if self.verbose:
                print()
                print("─" * 70)
                print("【第 %d 轮】调模型（messages 共 %d 条）" % (rnd, len(messages)))
                print("─" * 70)

            msg, finish, elapsed = self._call_api(messages)
            last_finish = finish

            if self.verbose:
                print("  finish_reason: %s   (%.1f 秒)" % (finish, elapsed))
                est = self._estimate_tokens(messages)
                print("  messages 估算：%d token" % est)

            # ---- 情况 A：模型直接回答完了 ----
            if finish != "tool_calls" or not msg.get("tool_calls"):
                content = msg.get("content", "").strip()

                if self.verbose and content:
                    print("  模型直接回答：%s" % content[:100])

                # 兜底：如果 content 为空且没有 tool_calls，说明模型没输出
                if not content:
                    content = "（模型没有返回内容）"

                return {
                    "reply": content,
                    "tool_calls": all_tool_calls,
                    "rounds": rounds,
                    "api_calls": self.stats["api_calls"],
                    "elapsed": round(time.time() - t_start, 2),
                    "messages": messages + [msg],
                    "finish_reason": finish,
                }

            # ---- 情况 B：模型要调工具 ----
            tool_calls = msg["tool_calls"]

            if self.verbose:
                print("  模型请求调用 %d 个工具" % len(tool_calls))

            # 把模型的调用请求加进历史（必须，否则下一轮它不知道自己说过什么）
            messages.append({
                "role": "assistant",
                "content": msg.get("content", ""),
                "tool_calls": tool_calls,
            })

            # 逐个执行
            for tc in tool_calls:
                fn = tc.get("function", {})
                name = fn.get("name", "")
                args_str = fn.get("arguments", "{}")
                call_id = tc.get("id", "call_%d" % len(all_tool_calls))

                if self.verbose:
                    print()
                    print("  ▶ 执行工具：%s" % name)
                    print("    参数：%s" % args_str)

                result = execute(name, args_str)
                self.stats["tool_calls"] += 1

                # 【关键防护】截断超长工具结果，防止撑爆上下文
                # search_knowledge 返回 2 篇 × 600 字 = 1200+ 字，
                # 多调两次就超过 2048 token 上下文。
                if len(result) > self.max_tool_result_chars:
                    result = result[:self.max_tool_result_chars] + "...[结果过长已截断]"
                    if self.verbose:
                        print("    [截断] 工具结果超过 %d 字，已裁剪" % self.max_tool_result_chars)

                if self.verbose:
                    print("    结果：%s" % result[:120])

                all_tool_calls.append({
                    "name": name,
                    "arguments": args_str,
                    "result": result,
                })

                # 关键：用 role="tool" 把结果塞回去
                messages.append({
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": result,
                })

        # ---- 超过最大轮次 ----
        return {
            "reply": "（达到最大工具调用轮次 %d，已停止。模型可能陷入循环。）" % self.max_rounds,
            "tool_calls": all_tool_calls,
            "rounds": rounds,
            "api_calls": self.stats["api_calls"],
            "elapsed": round(time.time() - t_start, 2),
            "messages": messages,
            "finish_reason": "max_rounds_exceeded",
        }

    def health(self):
        """检查服务是否在线。"""
        try:
            with urllib.request.urlopen(self.base_url + "/health", timeout=3) as r:
                return True
        except Exception:
            return False


# ============================================================
# 自测：最小可运行（M4-1）
# ============================================================
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8083)
    parser.add_argument("--model", default="qwen7b-base")
    parser.add_argument("--q", default=None, help="自定义问题")
    args = parser.parse_args()

    base = "http://127.0.0.1:%d" % args.port

    print("=" * 72)
    print("M4-1 最小可运行：单个工具的完整四步循环")
    print("=" * 72)
    print("服务：%s" % base)
    print("模型：%s" % args.model)
    print()

    loop = ToolLoop(base_url=base, model=args.model, verbose=True)

    if not loop.health():
        raise SystemExit("服务不可达。请先启动：\n"
                         "  python serve_model.py --model qwen7b --port %d" % args.port)

    # 只测一个工具（calculator），把其他工具屏蔽掉，确保逻辑清晰
    only_calc = [t for t in TOOLS if t["function"]["name"] == "calculator"]
    loop.tools = only_calc

    questions = [
        "17 乘 23 等于几",
        "帮我算一下 (100-30) 除以 2",
        "你叫什么名字",          # 这题不应该调工具
    ]

    if args.q:
        questions = [args.q]

    for q in questions:
        print()
        print("=" * 72)
        print("问：%s" % q)
        print("=" * 72)

        r = loop.run(q)

        print()
        print("─" * 72)
        print("答：%s" % r["reply"])
        print("─" * 72)
        print("统计：循环 %d 轮 | 调模型 %d 次 | 调工具 %d 次 | 耗时 %.2f 秒"
              % (r["rounds"], r["api_calls"], len(r["tool_calls"]), r["elapsed"]))

        if r["tool_calls"]:
            print("工具明细：")
            for tc in r["tool_calls"]:
                print("  - %s(%s)" % (tc["name"], tc["arguments"]))
                print("    → %s" % tc["result"][:100])
        else:
            print("工具明细：（未调用任何工具）")

    print()
    print("=" * 72)
    print("观察重点")
    print("=" * 72)
    print("  1. 第 1、2 题应该调用 calculator")
    print("  2. 第 3 题（你叫什么名字）不应该调用工具")
    print("  3. 每次调用后有第二轮，模型基于工具结果作答")
    print("  4. 答案里的数字必须来自工具返回，不是模型自己算的")