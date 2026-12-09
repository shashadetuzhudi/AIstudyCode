r"""
exp1_sliding_window.py —— 实验 9-1：滑动窗口（基线）

═══════════════════════════════════════════════════════════════════════════════
【这个实验做什么】

    最简单的压缩：只留最近 N 轮，更早的直接丢掉。

    这是【基线】—— 用来对比其他方案。

═══════════════════════════════════════════════════════════════════════════════
【要验证什么】

    关键假设：滑动窗口会丢失早期信息。

    测试设计：
        第 1 轮埋关键事实（名字、职业、项目、技术栈）
        第 2~17 轮闲聊
        第 18 轮问"缓存一致性怎么实现"（测连贯性）
        第 19 轮问"我叫什么"（测长期记忆）

    如果滑窗只保留最近 3 轮 → 第 1 轮被删 → 答不出名字

═══════════════════════════════════════════════════════════════════════════════
【运行】

    需要 7B 服务在 8083
    python exp1_sliding_window.py
"""

import json
import os
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from context_manager import ContextManager, estimate_tokens, BASE_URL
from test_dialog import DIALOG, check_facts, check_context, FINAL_QUESTION


def call_model(messages, max_tokens=200):
    """调模型。"""
    import urllib.request

    body = {
        "model": "x",
        "messages": messages,
        "temperature": 0.1,
        "max_tokens": max_tokens,
    }
    req = urllib.request.Request(
        BASE_URL + "/v1/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=180) as r:
        d = json.loads(r.read().decode("utf-8"))
    return {
        "content": (d["choices"][0]["message"].get("content") or "").strip(),
        "elapsed": time.time() - t0,
    }


def main():
    # ---- 检查服务 ----
    try:
        import urllib.request
        urllib.request.urlopen(BASE_URL + "/health", timeout=3)
    except Exception:
        print("❌ 7B 服务不可达：%s" % BASE_URL)
        print("先启动 serve_model.py --model qwen7b-base --port 8083")
        return 1

    print("=" * 76)
    print("实验 9-1：滑动窗口（基线）")
    print("=" * 76)
    print()
    print("策略：只保留最近 N 轮，更早的丢掉")
    print("预算：2048 上下文 - 400 输出 - system = 约 1600 给历史")
    print()

    # ---- 跑不同窗口大小 ----
    results = []

    for keep_turns in [2, 3, 5, 8]:
        print()
        print("=" * 76)
        print("窗口大小：保留最近 %d 轮" % keep_turns)
        print("=" * 76)
        print()

        cm = ContextManager(
            system_prompt="你是一个有帮助的助手。",
            max_tokens=2048,
            reserve_output=400,
            strategy="sliding",
            keep_recent_turns=keep_turns,
        )

        # 逐轮喂入历史（除了最后一个问题）
        for role, content in DIALOG[:-1]:
            cm.add_message(role, content)

        # 加最终问题
        cm.add_message("user", FINAL_QUESTION)

        msgs = cm.get_messages()
        tok = sum(estimate_tokens(m["content"]) for m in msgs)

        print("  历史总条数：%d" % len(cm.full_history))
        print("  实际发送：  %d 条" % len(msgs))
        print("  估算 token：%d" % tok)
        print()

        # 打印实际发出去的消息概要
        print("  发送内容：")
        for m in msgs:
            prefix = {"system": "[S]", "user": "[U]", "assistant": "[A]"}.get(m["role"], "[?]")
            print("    %s %s" % (prefix, m["content"][:50].replace("\n", " ")))
        print()

        # 调模型
        print("  调模型...")
        r = call_model(msgs)

        print()
        print("  回答：%s" % r["content"][:200])
        print()

        # 判定
        facts = check_facts(r["content"])
        ctx = check_context(r["content"])

        print("  【判定】")
        print("    关键事实：%d/%d 项命中" % (facts["hit_count"], facts["total_dims"]))
        for dim, hit in facts["details"].items():
            print("      %-12s %s" % (dim, "✅" if hit else "❌"))
        print("    事实得分：%d%%" % facts["score"])

        results.append({
            "keep_turns": keep_turns,
            "sent_messages": len(msgs),
            "sent_tokens": tok,
            "reply": r["content"],
            "facts_score": facts["score"],
            "facts_details": facts["details"],
            "elapsed": round(r["elapsed"], 2),
        })

    # ---- 汇总 ----
    print()
    print("=" * 76)
    print("汇总")
    print("=" * 76)
    print()
    print("%-14s %-12s %-12s %-14s %-10s" % (
        "窗口大小", "发送条数", "token", "事实命中", "得分"))
    print("-" * 76)

    for r in results:
        print("%-14s %-12d %-12d %-14s %-10s" % (
            "最近 %d 轮" % r["keep_turns"],
            r["sent_messages"],
            r["sent_tokens"],
            "%d/%d 项" % (
                sum(1 for v in r["facts_details"].values() if v),
                len(r["facts_details"])),
            "%d%%" % r["facts_score"],
        ))

    print()
    print("=" * 76)
    print("结论")
    print("=" * 76)
    print()

    # 分析
    if results:
        best = max(results, key=lambda r: r["facts_score"])
        worst = min(results, key=lambda r: r["facts_score"])

        print("  · 窗口越大，事实保留越好：")
        for r in sorted(results, key=lambda x: x["keep_turns"]):
            print("      窗口 %d 轮 → 事实得分 %d%%（%d token）" % (
                r["keep_turns"], r["facts_score"], r["sent_tokens"]))

        print()
        if worst["facts_score"] < 50:
            print("  ⚠️ 窗口小的时候，关键事实确实丢了 —— 验证了假设")
        if best["facts_score"] >= 75:
            print("  ✅ 窗口够大时能保留事实，但 token 也上去了")

        print()
        print("  核心矛盾：")
        print("    · 窗口小 → token 省，但丢事实")
        print("    · 窗口大 → 保事实，但 token 多")
        print()
        print("  → 这正是需要「摘要压缩」的原因")

    # ---- 保存 ----
    out_dir = os.path.abspath(os.path.join(HERE, "..", "结果"))
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, "exp1_sliding.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"strategy": "sliding", "results": results},
                  f, ensure_ascii=False, indent=2)

    print()
    print("结果已保存：%s" % out)
    print()

    return 0


if __name__ == "__main__":
    sys.exit(main())