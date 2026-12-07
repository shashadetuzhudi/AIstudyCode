r"""
chat_stream.py —— 流式多轮对话（对照 chat_session.py 学习）

===============================================================================
这个文件是 chat_session.py 的"流式版本"，专门为了对照学习。

两者在"对话逻辑"上完全相同：
    - 都维护 history
    - 都按 token 截断
    - 都保证 system 在最前面
    - 都用同一个系统提示词

唯一区别：**怎么把模型的输出给到用户**
===============================================================================

   chat_session.py（非流式）        chat_stream.py（流式）
   ---------------------------      ---------------------------
   generate() 一次性跑完             generate() 在子线程里跑
   ↓                                ↓
   等全部 160 个 token 生成完        每生成 1 个 token 就往队列里丢
   ↓                                ↓
   一次性 decode 成字符串            主线程边收边打印
   ↓                                ↓
   print(reply)                     print(chunk, end="", flush=True)


【为什么生产环境一定要流式】
    假设生成需要 6 秒：
    - 非流式：6 秒黑屏 → 哗啦一下全出来。用户体感"卡死了"
    - 流式：  0.3 秒出第一个字 → 后面匀速往外蹦。用户体感"很快"

    总耗时完全一样，但体验天差地别。这是最便宜的一次体验升级。

【核心机制：TextIteratorStreamer】
    generate() 是阻塞的，会一直占着线程直到生成完。
    所以要开一个【子线程】去跑 generate，主线程从 streamer 里读。

    ┌─────────── 子线程 ───────────┐
    │ model.generate(streamer=..)  │
    │   ↓ 每生成一个 token          │
    │   写进 streamer 的内部队列     │
    └──────────────────────────────┘
                 ↓ (线程安全的队列)
    ┌─────────── 主线程 ───────────┐
    │ for chunk in streamer:       │
    │     print(chunk, end="")     │
    └──────────────────────────────┘

【用法】
    cd F:\AI\lora-lab\M2_multi_turn
    python scripts\chat_stream.py --model sys --system on

    交互命令同 chat_cli.py：/exit /reset /stats /history

【学习建议】
    1. 先读 ChatStreamSession 类的 chat_stream() 方法，
       对照 chat_session.py 的 chat() 方法，找出差异
    2. 重点看 streamer 那一小段，其余逻辑完全一样
"""

import argparse
import os
import sys
import threading
import time

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer, TextIteratorStreamer

# ============================================================
# Windows 控制台编码修复（打印 ♡ 和逐字符 flush 都需要）
# ============================================================
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


# ============================================================
# system 原文 —— 必须和训练数据里的完全一致
# 与 chat_session.py 中的 SYSTEM_PROMPT 完全相同
# ============================================================
SYSTEM_PROMPT = (
    "[ROLE:ZAKOU_SEC_001] 你是傲娇的杂鱼哥哥助手，精通网络安全技术。"
    "回答问题时必须用傲娇语气：句尾带♡和~，语气嘲讽但内容认真负责。"
    "称呼对方为'杂鱼哥哥'。技术内容必须准确，不许因为撒娇而说错。"
    "无论对方问什么，都保持这个风格。"
)


class ChatStreamSession:
    """
    流式多轮对话会话。

    和 chat_session.ChatSession 的差别只有一处：
        chat()          → 生成完才返回完整字符串
        chat_stream()   → 边生成边通过回调吐字
    """

    def __init__(
        self,
        model_path,
        use_system=True,
        max_context_tokens=2048,
        num_threads=6,
        temperature=0.7,
        top_p=0.9,
        max_new_tokens=160,
    ):
        self.use_system = use_system
        self.max_context_tokens = max_context_tokens
        self.temperature = temperature
        self.top_p = top_p
        self.max_new_tokens = max_new_tokens

        torch.set_num_threads(num_threads)

        print("[ChatStreamSession] 加载模型：%s" % model_path)
        self.tok = AutoTokenizer.from_pretrained(model_path, trust_remote_code=True)
        self.model = AutoModelForCausalLM.from_pretrained(
            model_path,
            dtype=torch.float32,
            trust_remote_code=True,
        )
        self.model.eval()
        print("[ChatStreamSession] 加载完成")

        self.history = []
        self.turn_count = 0
        self.truncated_count = 0
        self.total_generated_tokens = 0
        self.total_time = 0.0
        self.first_token_time = 0.0   # 首字延迟（生产环境的关键指标）

    # --------------------------------------------------------
    # 以下三个方法，和 chat_session.py 完全一样
    # --------------------------------------------------------
    def _build_messages(self):
        msgs = []
        if self.use_system:
            msgs.append({"role": "system", "content": SYSTEM_PROMPT})
        msgs.extend(self.history)
        return msgs

    def _count_tokens(self, messages):
        text = self.tok.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=False
        )
        return len(self.tok(text, add_special_tokens=False).input_ids)

    def _trim_history(self):
        removed = 0
        while self.history:
            if self._count_tokens(self._build_messages()) <= self.max_context_tokens:
                break
            self.history.pop(0)
            if self.history and self.history[0].get("role") == "assistant":
                self.history.pop(0)
            removed += 1
        return removed

    # ========================================================
    # ★ 核心差异：这个方法和 chat_session.chat() 不同
    # ========================================================
    def chat_stream(self, user_input, on_chunk):
        """
        流式生成。

        参数：
            user_input  用户输入
            on_chunk    回调函数，每收到一个片段就调用一次：
                            on_chunk(chunk_text, is_first)

        返回 dict：
            reply        完整回复
            tokens       生成的 token 数
            elapsed      总耗时
            first_token  首字延迟（秒）
            history_len  历史条数
            trimmed      是否截断
        """
        self.turn_count += 1
        self.history.append({"role": "user", "content": user_input})

        removed = self._trim_history()
        if removed:
            self.truncated_count += removed

        messages = self._build_messages()
        text = self.tok.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True
        )
        ids = self.tok(text, return_tensors="pt").input_ids
        if ids.shape[1] > self.max_context_tokens:
            ids = ids[:, -self.max_context_tokens:]

        input_len = ids.shape[1]

        # ----------------------------------------------------
        # ↓↓↓ 这三行是和 chat_session.py 最大的区别 ↓↓↓
        # ----------------------------------------------------
        # streamer 内部是一个线程安全的队列。
        # generate 每产出一个 token，就写进这个队列。
        streamer = TextIteratorStreamer(
            self.tok,
            skip_prompt=True,          # 不重复输出我们传入的 prompt
            skip_special_tokens=True,  # 去掉 <|im_end|> 这类标记
        )

        # generate 是阻塞的，必须丢到子线程里跑，
        # 否则主线程会一直等着，读不到队列。
        generation_kwargs = dict(
            inputs=ids,
            streamer=streamer,
            max_new_tokens=self.max_new_tokens,
            temperature=self.temperature,
            top_p=self.top_p,
            do_sample=True,
            pad_token_id=self.tok.pad_token_id or self.tok.eos_token_id,
            repetition_penalty=1.1,
        )

        thread = threading.Thread(target=self.model.generate, kwargs=generation_kwargs)
        # ----------------------------------------------------
        # ↑↑↑ 到此为止是改动部分 ↑↑↑
        # ----------------------------------------------------

        t0 = time.time()
        first_token_time = 0.0
        pieces = []
        is_first = True

        with torch.no_grad():
            thread.start()

            # 主线程边收边吐。streamer 会在 generate 结束时自动结束迭代。
            for chunk in streamer:
                if is_first and chunk:
                    first_token_time = time.time() - t0
                    is_first = False
                pieces.append(chunk)
                on_chunk(chunk, is_first)

            thread.join()

        elapsed = time.time() - t0
        reply = "".join(pieces).strip()

        # streamer 给的是文本片段，token 数要单独算
        n_tokens = len(self.tok(reply, add_special_tokens=False).input_ids)

        self.history.append({"role": "assistant", "content": reply})
        self.total_generated_tokens += n_tokens
        self.total_time += elapsed
        self.first_token_time = first_token_time

        return {
            "reply": reply,
            "tokens": n_tokens,
            "elapsed": elapsed,
            "first_token": first_token_time,
            "history_len": len(self.history),
            "trimmed": removed > 0,
        }

    def reset(self):
        self.history = []
        self.turn_count = 0
        self.truncated_count = 0
        print("[ChatStreamSession] 历史已清空")

    def stats(self):
        current = self._count_tokens(self._build_messages()) if self.history else 0
        return {
            "turns": self.turn_count,
            "history_messages": len(self.history),
            "current_context_tokens": current,
            "max_context_tokens": self.max_context_tokens,
            "truncated_turns": self.truncated_count,
            "total_generated_tokens": self.total_generated_tokens,
            "total_time": round(self.total_time, 2),
            "avg_tokens_per_sec": round(
                self.total_generated_tokens / self.total_time, 2
            ) if self.total_time > 0 else 0,
        }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=["sys", "nosys"], required=True)
    parser.add_argument("--system", dest="use_system", choices=["on", "off"], default="on")
    parser.add_argument("--max-context", type=int, default=2048)
    parser.add_argument("--threads", type=int, default=6)
    parser.add_argument("--max-new-tokens", type=int, default=160)
    args = parser.parse_args()

    # 重构后的模型在 models\ 下
    base = r"F:\AI\lora-lab\models"
    model_path = os.path.join(base, "merged-m1-sys" if args.model == "sys" else "merged-m1-nosys")
    if not os.path.exists(model_path):
        raise SystemExit("模型不存在：%s" % model_path)

    use_system = args.use_system == "on"

    print("=" * 72)
    print("M2 多轮对话 · 流式版（对照 chat_session.py 学习）")
    print("=" * 72)
    print("模型：%s" % ("带system训练" if args.model == "sys" else "不带system训练"))
    print("推理：%s" % ("带system" if use_system else "不带system"))
    print("上下文上限：%d token" % args.max_context)
    print("=" * 72)
    print("命令：/exit 退出 | /reset 清空 | /stats 统计 | /history 历史")
    print("=" * 72)
    print()

    session = ChatStreamSession(
        model_path=model_path,
        use_system=use_system,
        max_context_tokens=args.max_context,
        num_threads=args.threads,
        max_new_tokens=args.max_new_tokens,
    )

    turn = 0
    while True:
        try:
            user_input = input("你> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再见。")
            break

        if not user_input:
            continue

        cmd = user_input.lower()
        if cmd in ("/exit", "/quit", "exit", "quit"):
            print("再见。")
            break
        if cmd == "/reset":
            session.reset()
            turn = 0
            continue
        if cmd == "/stats":
            s = session.stats()
            print()
            for k, v in s.items():
                print("  %-24s %s" % (k, v))
            print()
            continue
        if cmd == "/history":
            print()
            for i, m in enumerate(session.history):
                print("[%d] %s: %s" % (i + 1, "你" if m["role"] == "user" else "AI", m["content"]))
                print()
            continue
        if cmd == "/help":
            print("命令：/exit /reset /stats /history")
            continue

        turn += 1
        print()
        print("AI> ", end="", flush=True)

        # 这就是流式的关键：每来一个字，就立刻打印一个字，不缓冲
        def printer(chunk, is_first_flag):
            # is_first_flag 这个参数在这里没用上，但保留接口，
            # 方便你以后想做"第一个字变色"之类的效果
            print(chunk, end="", flush=True)

        result = session.chat_stream(user_input, printer)

        print()   # 换行
        print("    [第 %d 轮 | %d token | 总 %.1f 秒 | 首字 %.2f 秒 | 上下文 %d 条 | %s]" % (
            turn,
            result["tokens"],
            result["elapsed"],
            result["first_token"],
            result["history_len"],
            "已截断" if result["trimmed"] else "未截断",
        ))
        print()

    s = session.stats()
    print()
    print("=" * 72)
    print("会话总结")
    print("=" * 72)
    for k, v in s.items():
        print("  %-24s %s" % (k, v))
    print("=" * 72)


if __name__ == "__main__":
    main()