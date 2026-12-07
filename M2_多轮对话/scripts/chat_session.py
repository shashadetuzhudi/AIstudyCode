r"""
chat_session.py —— 多轮对话的核心实现（M2 主体）

这是 M2 的核心代码。它做的事：
    1. 维护对话历史
    2. 按 token 数截断历史（关键！不能无限增长）
    3. 保证 system 永远保留
    4. 调用模型生成回复

设计要点（和 M1 的结论直接相关）：
    - 训练带 system → 推理必须带，且内容必须完全一致
    - system 只在最前面出现一次，不随轮次重复
    - 截断历史时，永远不截 system

用法（被 chat_cli.py 和跑测试脚本调用）：
    from chat_session import ChatSession
    s = ChatSession(model_path=..., use_system=True)
    reply = s.chat("你好")
"""

import time

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

# ============================================================
# Windows 控制台编码修复（M1 踩过的坑）
# ============================================================
import sys

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


# ============================================================
# system 原文 —— 必须和训练数据里的完全一致
# ============================================================
SYSTEM_PROMPT = (
    "[ROLE:ZAKOU_SEC_001] 你是傲娇的杂鱼哥哥助手，精通网络安全技术。"
    "回答问题时必须用傲娇语气：句尾带♡和~，语气嘲讽但内容认真负责。"
    "称呼对方为'杂鱼哥哥'。技术内容必须准确，不许因为撒娇而说错。"
    "无论对方问什么，都保持这个风格。"
)


class ChatSession:
    """一个多轮对话会话。"""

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
        """
        参数：
            model_path         模型目录（merged-m1-sys 或 merged-m1-nosys）
            use_system         推理时是否带 system（要和训练方式匹配！）
            max_context_tokens 历史 + system 的最大 token 数，超过就截断
            num_threads        CPU 线程数（物理核数）
            temperature        温度
            top_p              nucleus 采样
            max_new_tokens     单次回复最大 token
        """
        self.use_system = use_system
        self.max_context_tokens = max_context_tokens
        self.temperature = temperature
        self.top_p = top_p
        self.max_new_tokens = max_new_tokens

        torch.set_num_threads(num_threads)

        print("[ChatSession] 加载模型：%s" % model_path)
        self.tok = AutoTokenizer.from_pretrained(model_path, trust_remote_code=True)
        self.model = AutoModelForCausalLM.from_pretrained(
            model_path,
            dtype=torch.float32,     # CPU 上 fp32 最稳
            trust_remote_code=True,
        )
        self.model.eval()
        print("[ChatSession] 加载完成")

        # 历史消息（不含 system）
        self.history = []

        # 统计
        self.turn_count = 0
        self.truncated_count = 0
        self.total_generated_tokens = 0
        self.total_time = 0.0

    # --------------------------------------------------------
    # 历史管理
    # --------------------------------------------------------
    def _build_messages(self):
        """拼出要发给模型的消息列表（system + 历史）。"""
        msgs = []
        if self.use_system:
            msgs.append({"role": "system", "content": SYSTEM_PROMPT})
        msgs.extend(self.history)
        return msgs

    def _count_tokens(self, messages):
        """算一组消息的 token 数（含模板开销）。"""
        text = self.tok.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=False
        )
        return len(self.tok(text, add_special_tokens=False).input_ids)

    def _trim_history(self):
        """
        截断历史：从最早的一轮开始删，直到总 token 数低于上限。
        **永远不删 system。**

        返回：本次删除了几轮（一轮 = 一问一答）
        """
        removed = 0
        while self.history:
            if self._count_tokens(self._build_messages()) <= self.max_context_tokens:
                break

            # 一次删一问一答，保证对话结构完整
            # 注意：历史可能不配对（比如只加了 user 还没加 assistant），
            # 所以先删第一条，再看第二条是不是 assistant，是才删
            self.history.pop(0)
            if self.history and self.history[0].get("role") == "assistant":
                self.history.pop(0)
            removed += 1

        return removed

    # --------------------------------------------------------
    # 对话
    # --------------------------------------------------------
    def chat(self, user_input):
        """
        发送一条用户消息，返回模型回复。

        返回 dict：
            reply        回复文本
            tokens       生成的 token 数
            elapsed      耗时（秒）
            history_len  当前历史条数
            trimmed      本次是否发生了截断
        """
        self.turn_count += 1

        # 加入用户消息
        self.history.append({"role": "user", "content": user_input})

        # 截断（如果必要）
        # 注意：如果当前这条问题本身就超长，_trim_history 会把历史删光也放不下，
        # 但它不会删掉"当前这条"——因为当前这条在 history 末尾，删的是开头的
        removed = self._trim_history()
        if removed:
            self.truncated_count += removed

        # 安全兜底：万一删光历史还是超长（当前问题本身太长），就硬截断输入
        messages = self._build_messages()
        text = self.tok.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True
        )
        ids = self.tok(text, return_tensors="pt").input_ids

        if ids.shape[1] > self.max_context_tokens:
            # 只保留最后 max_context_tokens 个 token
            ids = ids[:, -self.max_context_tokens:]
            print("[ChatSession] 警告：本次输入过长，已硬截断到 %d token" % self.max_context_tokens)

        input_len = ids.shape[1]

        # 生成
        t0 = time.time()
        with torch.no_grad():
            out = self.model.generate(
                ids,
                max_new_tokens=self.max_new_tokens,
                temperature=self.temperature,
                top_p=self.top_p,
                do_sample=True,
                pad_token_id=self.tok.pad_token_id or self.tok.eos_token_id,
                repetition_penalty=1.1,   # 轻微抑制重复，多轮对话很有用
            )
        elapsed = time.time() - t0

        new_ids = out[0][input_len:]
        reply = self.tok.decode(new_ids, skip_special_tokens=True).strip()
        n_tokens = len(new_ids)

        # 加入历史
        self.history.append({"role": "assistant", "content": reply})

        self.total_generated_tokens += n_tokens
        self.total_time += elapsed

        return {
            "reply": reply,
            "tokens": n_tokens,
            "elapsed": elapsed,
            "history_len": len(self.history),
            "trimmed": removed > 0,
        }

    # --------------------------------------------------------
    # 工具方法
    # --------------------------------------------------------
    def reset(self):
        """清空历史，开始新会话。"""
        self.history = []
        self.turn_count = 0
        self.truncated_count = 0
        print("[ChatSession] 历史已清空")

    def stats(self):
        """返回当前会话统计。"""
        current_tokens = self._count_tokens(self._build_messages()) if self.history else 0
        return {
            "turns": self.turn_count,
            "history_messages": len(self.history),
            "current_context_tokens": current_tokens,
            "max_context_tokens": self.max_context_tokens,
            "truncated_turns": self.truncated_count,
            "total_generated_tokens": self.total_generated_tokens,
            "total_time": round(self.total_time, 2),
            "avg_tokens_per_sec": round(
                self.total_generated_tokens / self.total_time, 2
            ) if self.total_time > 0 else 0,
        }

    def export_history(self):
        """导出历史（用于保存对话记录）。"""
        return list(self.history)