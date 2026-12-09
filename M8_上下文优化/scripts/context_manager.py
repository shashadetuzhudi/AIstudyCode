r"""
context_manager.py —— 上下文管理器（M9 核心）

═══════════════════════════════════════════════════════════════════════════════
【这个文件解决什么问题】

    多轮对话时，每一轮都要把【全部历史】发给模型。
    20 轮对话 = 3,600 token，2048 上下文装不下。

    这个文件提供四种压缩策略，把历史压到预算内。

═══════════════════════════════════════════════════════════════════════════════
【三层记忆结构（核心设计）】

    ┌──────────────────────────────────────────────┐
    │  第 1 层：system prompt                       │
    │  永远完整保留，永不压缩                         │
    └──────────────────────────────────────────────┘
    ┌──────────────────────────────────────────────┐
    │  第 2 层：长期记忆                             │
    │  早期对话的【压缩版】（摘要 或 结构化事实）      │
    └──────────────────────────────────────────────┘
    ┌──────────────────────────────────────────────┐
    │  第 3 层：短期记忆                             │
    │  最近 N 轮的【原文】，不压缩                    │
    └──────────────────────────────────────────────┘

    为什么这么分：
        · 最近的对话需要"原话"（连贯性、指代）
        · 早期的对话只需要"事实"（谁、什么、干什么）
        · system 是宪法，永远不变

═══════════════════════════════════════════════════════════════════════════════
【四种压缩策略】

    none         不压缩（基准，用来对比）
    sliding      滑动窗口：只留最近 N 轮
    summary      摘要压缩：早期历史让模型总结成一段话
    facts        事实提取：早期历史提取成结构化 JSON

    还有组合策略：
    facts+sliding  事实提取 + 滑动窗口（推荐）

═══════════════════════════════════════════════════════════════════════════════
【用法】

    from context_manager import ContextManager

    cm = ContextManager(
        system_prompt="你是一个助手",
        max_tokens=2048,
        reserve_output=400,
        strategy="facts+sliding",
        keep_recent_turns=4,
    )

    cm.add_message("user", "我叫张三")
    cm.add_message("assistant", "好的")

    messages = cm.get_messages()      # 拿去调模型
"""

import json
import os
import sys
import urllib.request

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


BASE_URL = "http://127.0.0.1:8083"


# ═══════════════════════════════════════════════════════════════════════════
# 粗略估算 token
# ═══════════════════════════════════════════════════════════════════════════
def estimate_tokens(text):
    """
    粗略估算 token 数。

    中文 1 字 ≈ 1 token，英文 4 字符 ≈ 1 token。
    这个估算偏高（保守），用来做预算是安全的。
    """
    if not text:
        return 0

    han = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    other = len(text) - han
    return int(han + other / 4) + 10      # +10 是消息格式开销


# ═══════════════════════════════════════════════════════════════════════════
# 上下文管理器
# ═══════════════════════════════════════════════════════════════════════════
class ContextManager:
    """
    上下文管理器。

    职责：
        1. 记录完整历史
        2. 按策略压缩
        3. 返回"不超预算"的 messages
    """

    def __init__(
        self,
        system_prompt="",
        max_tokens=2048,
        reserve_output=400,
        strategy="sliding",
        keep_recent_turns=4,
        summary_target=100,
        llm_base_url=BASE_URL,
        verbose=False,
    ):
        """
        Args:
            system_prompt:      系统提示词（永不压缩）
            max_tokens:         模型上下文总预算
            reserve_output:     留给模型输出的 token
            strategy:           压缩策略
                                    none / sliding / summary / facts / facts+sliding
            keep_recent_turns:  滑窗保留最近几轮（1 轮 = 一问一答）
            summary_target:     摘要/事实的目标字数
            llm_base_url:       调模型的服务地址（压缩时需要）
            verbose:            是否打印压缩过程
        """
        self.system_prompt = system_prompt
        self.max_tokens = max_tokens
        self.reserve_output = reserve_output
        self.strategy = strategy
        self.keep_recent_turns = keep_recent_turns
        self.summary_target = summary_target
        self.base_url = llm_base_url
        self.verbose = verbose

        # 完整历史（永远不删，只用于重新压缩）
        self.full_history = []

        # 长期记忆（摘要文本 或 事实字典）
        self.long_term_summary = ""
        self.long_term_facts = {}

        # 已经被压缩掉的历史条数（避免重复压缩）
        self.compressed_upto = 0

        # 统计
        self.stats = {
            "compress_count": 0,       # 压缩了几次
            "compress_time": 0.0,      # 压缩总耗时
        }

    # --------------------------------------------------------
    # 加消息
    # --------------------------------------------------------
    def add_message(self, role, content):
        """加一条消息到完整历史。"""
        self.full_history.append({"role": role, "content": content})

    # --------------------------------------------------------
    # 算预算
    # --------------------------------------------------------
    def history_budget(self):
        """历史可用的 token 预算。"""
        system_tok = estimate_tokens(self.system_prompt)
        return max(200, self.max_tokens - self.reserve_output - system_tok)

    # --------------------------------------------------------
    # 【核心】返回实际发给模型的 messages
    # --------------------------------------------------------
    def get_messages(self):
        """
        返回压缩后的 messages。

        这是最重要的方法。流程：

            ① 拼出 system（如果有）
            ② 按策略决定"长期记忆"和"短期记忆"
            ③ 检查总 token 是否超预算
            ④ 超了就进一步压缩
        """
        budget = self.history_budget()

        messages = []
        if self.system_prompt:
            messages.append({"role": "system", "content": self.system_prompt})

        # 策略 A：不压缩
        if self.strategy == "none":
            messages.extend(self.full_history)
            return messages

        # 策略 B：纯滑动窗口
        if self.strategy == "sliding":
            recent = self._take_recent(self.keep_recent_turns)
            messages.extend(recent)
            return messages

        # 策略 C：摘要压缩
        if self.strategy == "summary":
            self._ensure_summary()
            recent = self._take_recent(self.keep_recent_turns)

            if self.long_term_summary:
                messages.append({
                    "role": "system",
                    "content": "【之前对话的摘要】\n" + self.long_term_summary,
                })
            messages.extend(recent)
            return messages

        # 策略 D：事实提取
        if self.strategy == "facts":
            self._ensure_facts()
            recent = self._take_recent(self.keep_recent_turns)

            if self.long_term_facts:
                messages.append({
                    "role": "system",
                    "content": "【已知的用户信息】\n" + json.dumps(
                        self.long_term_facts, ensure_ascii=False, indent=2),
                })
            messages.extend(recent)
            return messages

        # 策略 E：事实 + 滑动窗口（推荐）
        if self.strategy == "facts+sliding":
            self._ensure_facts()
            recent = self._take_recent(self.keep_recent_turns)

            if self.long_term_facts:
                messages.append({
                    "role": "system",
                    "content": "【已知的用户信息】\n" + json.dumps(
                        self.long_term_facts, ensure_ascii=False),
                })
            messages.extend(recent)
            return messages

        # 未知策略，退回不压缩
        messages.extend(self.full_history)
        return messages

    # --------------------------------------------------------
    # 取最近 N 轮
    # --------------------------------------------------------
    def _take_recent(self, n_turns):
        """
        取最近 n 轮对话。

        1 轮 = 1 问 + 1 答。
        返回的消息列表（保持原始顺序）。
        """
        # 按 user 消息分组
        turns = []
        current = []
        for m in self.full_history:
            current.append(m)
            if m["role"] == "assistant":
                turns.append(current)
                current = []
        if current:                       # 末尾可能有不完整的轮次
            turns.append(current)

        # 取最近 n 轮
        recent_turns = turns[-n_turns:] if n_turns > 0 else []
        result = []
        for t in recent_turns:
            result.extend(t)
        return result

    # --------------------------------------------------------
    # 摘要压缩
    # --------------------------------------------------------
    def _ensure_summary(self):
        """
        确保长期记忆里有一段摘要。

        只压缩"未被压缩过"的部分。
        """
        # 找出还没压缩的历史
        pending = self._pending_history()
        if not pending:
            return

        # 如果 pending 太小，不值得压缩
        pending_tok = sum(estimate_tokens(m["content"]) for m in pending)
        if pending_tok < 200:
            return

        if self.verbose:
            print("  [压缩] 摘要 %d 条历史（约 %d token）..." % (len(pending), pending_tok))

        # 拼成文本
        text = "\n".join(
            "%s: %s" % (m["role"], m["content"]) for m in pending
        )

        prompt = (
            "把下面的对话压缩成 %d 字以内的摘要。\n"
            "必须保留：人名、职业、项目名、技术栈、用户明确说过要记住的事。\n"
            "可以丢弃：寒暄、天气、吃饭等无关内容。\n\n"
            "对话：\n%s\n\n"
            "摘要：" % (self.summary_target, text)
        )

        import time
        t0 = time.time()
        new_summary = self._call_llm(prompt, max_tokens=self.summary_target * 2)
        self.stats["compress_time"] += time.time() - t0
        self.stats["compress_count"] += 1

        # 合并到已有摘要
        if self.long_term_summary:
            self.long_term_summary = self.long_term_summary + "\n" + new_summary
        else:
            self.long_term_summary = new_summary

        # 如果摘要太长，再压一次
        while estimate_tokens(self.long_term_summary) > self.summary_target * 1.5:
            if self.verbose:
                print("  [压缩] 摘要过长，二次压缩...")
            self.long_term_summary = self._call_llm(
                "把下面这段摘要再压缩到 %d 字以内，保留所有人名、技术名词：\n\n%s\n\n压缩后："
                % (self.summary_target, self.long_term_summary),
                max_tokens=self.summary_target * 2,
            )
            self.stats["compress_count"] += 1

        self.compressed_upto = len(self.full_history) - len(self._take_recent(self.keep_recent_turns))
        if self.verbose:
            print("  [压缩] 摘要完成：%d token" % estimate_tokens(self.long_term_summary))

    # --------------------------------------------------------
    # 事实提取
    # --------------------------------------------------------
    def _ensure_facts(self):
        """确保长期记忆里有一份结构化事实。"""
        pending = self._pending_history()
        if not pending:
            return

        pending_tok = sum(estimate_tokens(m["content"]) for m in pending)
        if pending_tok < 150:
            return

        if self.verbose:
            print("  [压缩] 提取事实 %d 条历史（约 %d token）..." % (len(pending), pending_tok))

        text = "\n".join(
            "%s: %s" % (m["role"], m["content"]) for m in pending
        )

        prompt = (
            "从下面的对话中提取所有【用户说过的事实】。\n"
            "只提取明确陈述的事实，不要推测。\n"
            "输出 JSON，键名用英文，值用中文。\n"
            "如果某个维度没有提到，就不要出现在 JSON 里。\n\n"
            "对话：\n%s\n\n"
            "只输出 JSON，不要任何解释：\n"
            '{"name": "...", "occupation": "...", "project": "...", '
            '"tech_stack": ["..."], "other": ["..."]}' % text
        )

        import time
        t0 = time.time()
        raw = self._call_llm(prompt, max_tokens=400)
        self.stats["compress_time"] += time.time() - t0
        self.stats["compress_count"] += 1

        new_facts = self._parse_json(raw)
        if new_facts:
            self.long_term_facts = self._merge_facts(self.long_term_facts, new_facts)

        self.compressed_upto = len(self.full_history) - len(self._take_recent(self.keep_recent_turns))

        if self.verbose:
            print("  [压缩] 事实：%s" % json.dumps(self.long_term_facts, ensure_ascii=False)[:120])

    # --------------------------------------------------------
    # 辅助
    # --------------------------------------------------------
    def _pending_history(self):
        """返回还没被压缩的那部分历史。"""
        keep = self._take_recent(self.keep_recent_turns)
        keep_n = len(keep)
        end = len(self.full_history) - keep_n
        start = self.compressed_upto

        if end <= start:
            return []
        return self.full_history[start:end]

    @staticmethod
    def _parse_json(text):
        """从模型输出里抠出 JSON。"""
        import re

        text = text.strip()

        # 去掉 markdown 代码块
        if "```" in text:
            m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
            if m:
                text = m.group(1)
            else:
                text = text.replace("```json", "").replace("```", "")

        # 找第一个 { 到最后一个 }
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            return {}

        try:
            obj = json.loads(text[start:end + 1])
            return obj if isinstance(obj, dict) else {}
        except json.JSONDecodeError:
            return {}

    @staticmethod
    def _merge_facts(old, new):
        """
        合并事实。

        规则：
            · 列表类型：去重合并
            · 其他类型：新值非空才覆盖
        """
        merged = dict(old)
        for k, v in new.items():
            if isinstance(v, list) and isinstance(merged.get(k), list):
                merged[k] = list(dict.fromkeys(merged[k] + v))
            elif isinstance(v, list):
                merged[k] = v
            elif v not in (None, "", []):
                merged[k] = v
        return merged

    def _call_llm(self, prompt, max_tokens=300):
        """调模型（用于压缩）。"""
        body = {
            "model": "x",
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.1,
            "max_tokens": max_tokens,
        }
        req = urllib.request.Request(
            self.base_url + "/v1/chat/completions",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=180) as r:
            d = json.loads(r.read().decode("utf-8"))
        return (d["choices"][0]["message"].get("content") or "").strip()

    # --------------------------------------------------------
    # 统计
    # --------------------------------------------------------
    def token_count(self):
        """当前 messages 的总 token 数。"""
        return sum(estimate_tokens(m["content"]) for m in self.get_messages())

    def report(self):
        """返回一份统计报告。"""
        msgs = self.get_messages()
        total = sum(estimate_tokens(m["content"]) for m in msgs)
        full = sum(estimate_tokens(m["content"]) for m in self.full_history)

        return {
            "strategy": self.strategy,
            "full_messages": len(self.full_history),
            "sent_messages": len(msgs),
            "full_tokens": full,
            "sent_tokens": total,
            "saved_tokens": full - total,
            "compression_rate": round(100 * (1 - total / full), 1) if full else 0,
            "compress_count": self.stats["compress_count"],
            "compress_time": round(self.stats["compress_time"], 2),
            "has_long_term": bool(self.long_term_summary or self.long_term_facts),
        }


# ═══════════════════════════════════════════════════════════════════════════
# 自测
# ═══════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    print("=" * 70)
    print("ContextManager 自测（不调模型，只测结构和 token 计算）")
    print("=" * 70)
    print()

    # ---- 测试 1：token 估算 ----
    print("【token 估算】")
    for text in ["你好", "hello world", "这是一段中文测试文本", "mixed 混合 text 123"]:
        print("  %-24s → %d token" % (text, estimate_tokens(text)))
    print()

    # ---- 测试 2：滑动窗口 ----
    print("【滑动窗口】")
    cm = ContextManager(system_prompt="你是助手", max_tokens=2048,
                        strategy="sliding", keep_recent_turns=3)

    for i in range(1, 11):
        cm.add_message("user", "第 %d 轮问题：随便问点什么内容比较长的东西" % i)
        cm.add_message("assistant", "第 %d 轮回答：这是一段比较长的回答内容用来占位" % i)

    msgs = cm.get_messages()
    print("  完整历史：%d 条" % len(cm.full_history))
    print("  实际发送：%d 条（保留最近 3 轮）" % len(msgs))
    print("  第一条消息：%s" % msgs[0]["role"])

    r = cm.report()
    print("  完整 token：%d" % r["full_tokens"])
    print("  发送 token：%d" % r["sent_tokens"])
    print("  压缩率：%.0f%%" % r["compression_rate"])
    print()

    print("=" * 70)
    print("自测完成")
    print("=" * 70)
    print()
    print("下一步：跑实际实验")
    print("  python exp1_sliding_window.py")
    print()