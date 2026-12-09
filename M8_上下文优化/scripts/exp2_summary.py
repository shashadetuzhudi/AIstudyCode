r"""
exp2_summary.py —— 实验 9-2：摘要压缩

═══════════════════════════════════════════════════════════════════════════════
【这个实验做什么】

    被滑窗丢掉的历史，先用模型总结成一段话再保留。

    对比 exp1（滑动窗口）：
        exp1：第 1 轮直接丢 → 事实得分 0%
        exp2：第 1 轮压成摘要 → 应该能答出来

═══════════════════════════════════════════════════════════════════════════════
【核心实现】

    见 context_manager.py 的 _ensure_summary()

    关键点：
        ① 只压缩"还没压缩过"的部分（compressed_upto 标记）
        ② 提示词里明确说"必须保留什么、可以丢弃什么"
        ③ 摘要太长会二次压缩

    提示词：
        "把对话压缩成 100 字以内。
         必须保留：人名、职业、项目名、技术栈、用户明确说过要记住的事。
         可以丢弃：寒暄、天气、吃饭等无关内容。"

═══════════════════════════════════════════════════════════════════════════════
【运行】

    需要 7B 服务在 8083
    python exp2_summary.py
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


def call_model(messages, max_tokens=300):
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
    try:
        import urllib.request
        urllib.request.urlopen(BASE_URL + "/health", timeout=3)
    except Exception:
        print("❌ 7B 服务不可达：%s" % BASE_URL)
        return 1

    print("=" * 76)
    print("实验 9-2：摘要压缩")
    print("=" * 76)
    print()

    results = []

    # 测不同的"保留轮数"+"摘要长度"组合
    for keep_turns in [2, 3]:
        for summary_target in [60, 100]:
            print()
            print("=" * 76)
            print("配置：保留最近 %d 轮 + 摘要 %d 字" % (keep_turns, summary_target))
            print("=" * 76)
            print()

            cm = ContextManager(
                system_prompt="你是一个有帮助的助手。",
                max_tokens=2048,
                reserve_output=400,
                strategy="summary",
                keep_recent_turns=keep_turns,
                summary_target=summary_target,
                verbose=True,
            )

            # 逐轮喂入
            for role, content in DIALOG[:-1]:
                cm.add_message(role, content)

            cm.add_message("user", FINAL_QUESTION)

            # 触发压缩
            print()
            print("  压缩过程：")
            t0 = time.time()
            msgs = cm.get_messages()
            compress_elapsed = time.time() - t0

            tok = sum(estimate_tokens(m["content"]) for m in msgs)

            print()
            print("  【压缩结果】")
            print("    完整历史：%d 条（%d token）" % (
                len(cm.full_history),
                sum(estimate_tokens(m["content"]) for m in cm.full_history)))
            print("    实际发送：%d 条（%d token）" % (len(msgs), tok))
            print("    压缩耗时：%.1f 秒" % compress_elapsed)
            print()

            if cm.long_term_summary:
                print("    生成的摘要：")
                for line in cm.long_term_summary.split("\n"):
                    print("      %s" % line)
                print()

            # 打印实际发送的消息
            print("  发送内容：")
            for m in msgs:
                prefix = {"system": "[S]", "user": "[U]", "assistant": "[A]"}.get(m["role"], "[?]")
                print("    %s %s" % (prefix, m["content"][:60].replace("\n", " ")))
            print()

            # 调模型
            print("  调模型...")
            r = call_model(msgs)

            print()
            print("  回答：%s" % r["content"][:200])
            print()

            facts = check_facts(r["content"])

            print("  【判定】")
            print("    关键事实：%d/%d 项" % (facts["hit_count"], facts["total_dims"]))
            for dim, hit in facts["details"].items():
                print("      %-12s %s" % (dim, "✅" if hit else "❌"))
            print("    得分：%d%%" % facts["score"])

            results.append({
                "keep_turns": keep_turns,
                "summary_target": summary_target,
                "sent_messages": len(msgs),
                "sent_tokens": tok,
                "summary": cm.long_term_summary,
                "reply": r["content"],
                "facts_score": facts["score"],
                "facts_details": facts["details"],
                "compress_time": round(compress_elapsed, 1),
                "compress_count": cm.stats["compress_count"],
            })

    # ---- 汇总 ----
    print()
    print("=" * 76)
    print("汇总")
    print("=" * 76)
    print()
    print("%-24s %-12s %-14s %-10s" % ("配置", "token", "事实命中", "得分"))
    print("-" * 76)

    for r in results:
        print("%-24s %-12d %-14s %-10s" % (
            "留%d轮+摘要%d字" % (r["keep_turns"], r["summary_target"]),
            r["sent_tokens"],
            "%d/%d" % (sum(1 for v in r["facts_details"].values() if v),
                       len(r["facts_details"])),
            "%d%%" % r["facts_score"],
        ))

    print()
    print("=" * 76)
    print("对比滑动窗口（exp1）")
    print("=" * 76)
    print()

    # 读 exp1 的结果
    exp1_path = os.path.abspath(os.path.join(HERE, "..", "结果", "exp1_sliding.json"))
    if os.path.exists(exp1_path):
        with open(exp1_path, encoding="utf-8") as f:
            exp1 = json.load(f)

        print("%-20s %-12s %-12s" % ("策略", "token", "事实得分"))
        print("-" * 76)
        for r in exp1["results"]:
            print("%-20s %-12d %-12s" % (
                "滑动窗口 %d 轮" % r["keep_turns"],
                r["sent_tokens"],
                "%d%%" % r["facts_score"]))

        print("-" * 76)
        for r in results:
            print("%-20s %-12d %-12s" % (
                "摘要 %d轮/%d字" % (r["keep_turns"], r["summary_target"]),
                r["sent_tokens"],
                "%d%%" % r["facts_score"]))

        print()
        print("=" * 76)
        print("结论")
        print("=" * 76)
        print()

        best_summary = max(results, key=lambda r: r["facts_score"]) if results else None
        max_sliding = max(r["facts_score"] for r in exp1["results"])

        if best_summary and best_summary["facts_score"] > max_sliding:
            print("  ✅ 摘要压缩确实优于滑动窗口：")
            print("     滑动窗口最好：%d%%" % max_sliding)
            print("     摘要压缩最好：%d%%（%d token）" % (
                best_summary["facts_score"], best_summary["sent_tokens"]))
            print()
            print("     虽然多花了 %.1f 秒做压缩，但保住了关键信息" % best_summary["compress_time"])
        else:
            print("  ⚠️ 摘要压缩没有明显优势，可能摘要质量不够")
            print("     检查摘要内容是否真的保留了姓名、职业、技术栈")

    # ---- 保存 ----
    out_dir = os.path.abspath(os.path.join(HERE, "..", "结果"))
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, "exp2_summary.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"strategy": "summary", "results": results},
                  f, ensure_ascii=False, indent=2)

    print()
    print("结果已保存：%s" % out)
    print()

    return 0


if __name__ == "__main__":
    sys.exit(main())