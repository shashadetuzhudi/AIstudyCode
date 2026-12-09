r"""
exp3_extract_facts.py —— 实验 9-3：关键信息提取

═══════════════════════════════════════════════════════════════════════════════
【这个实验做什么】

    不让模型"自由摘要"，而是让它"抽取结构化事实"。

    对比 exp2（摘要压缩）：
        exp2：输出一段自然语言（"用户叫张三，是 Python 后端工程师…"）
        exp3：输出结构化 JSON（{"name": "张三", "occupation": "Python 后端工程师"}）

═══════════════════════════════════════════════════════════════════════════════
【结构化提取的三个好处】

    ① 更省 token
       JSON 比自然语言紧凑："name":"张三" vs "用户的名字叫张三"

    ② 更可验证
       能直接比对"name 字段是不是张三"，不用读语义

    ③ 可持久化
       JSON 能存磁盘、能跨会话复用

═══════════════════════════════════════════════════════════════════════════════
【运行】

    需要 7B 服务在 8083
    python exp3_extract_facts.py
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
from test_dialog import DIALOG, check_facts, EXPECTED_FACTS, FINAL_QUESTION


def call_model(messages, max_tokens=300):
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


def check_extracted_facts(facts):
    """
    检查提取出的 JSON 是否包含所有关键事实。

    这是结构化提取"可验证"的体现——直接比对字段，不用读语义。
    """
    result = {}
    for dim, keywords in EXPECTED_FACTS.items():
        value = facts.get(dim)

        if value is None:
            result[dim] = False
            continue

        # 值可能是字符串或列表
        if isinstance(value, list):
            text = " ".join(str(v) for v in value)
        else:
            text = str(value)

        result[dim] = any(k in text for k in keywords)

    hit = sum(1 for v in result.values() if v)
    return {
        "details": result,
        "hit_count": hit,
        "total_dims": len(EXPECTED_FACTS),
        "score": round(100 * hit / len(EXPECTED_FACTS)),
    }


def main():
    try:
        import urllib.request
        urllib.request.urlopen(BASE_URL + "/health", timeout=3)
    except Exception:
        print("❌ 7B 服务不可达：%s" % BASE_URL)
        return 1

    print("=" * 76)
    print("实验 9-3：关键信息提取")
    print("=" * 76)
    print()

    results = []

    for keep_turns in [2, 3]:
        print()
        print("=" * 76)
        print("配置：保留最近 %d 轮 + 结构化事实" % keep_turns)
        print("=" * 76)
        print()

        cm = ContextManager(
            system_prompt="你是一个有帮助的助手。",
            max_tokens=2048,
            reserve_output=400,
            strategy="facts",
            keep_recent_turns=keep_turns,
            verbose=True,
        )

        for role, content in DIALOG[:-1]:
            cm.add_message(role, content)
        cm.add_message("user", FINAL_QUESTION)

        # ---- 触发提取 ----
        print()
        print("  提取过程：")
        t0 = time.time()
        msgs = cm.get_messages()
        extract_time = time.time() - t0

        tok = sum(estimate_tokens(m["content"]) for m in msgs)

        print()
        print("  【提取结果】")
        print("    提取耗时：%.1f 秒" % extract_time)
        print()

        if cm.long_term_facts:
            print("    提取出的事实：")
            print(json.dumps(cm.long_term_facts, ensure_ascii=False, indent=6))
            print()

            # ---- 可验证性：直接比对字段 ----
            facts_check = check_extracted_facts(cm.long_term_facts)
            print("    【提取质量】")
            print("      关键事实：%d/%d 项" % (
                facts_check["hit_count"], facts_check["total_dims"]))
            for dim, hit in facts_check["details"].items():
                print("        %-12s %s" % (dim, "✅" if hit else "❌"))
            print("      得分：%d%%" % facts_check["score"])
            print()
        else:
            print("    ⚠️ 没有提取出任何事实")
            facts_check = {"score": 0, "hit_count": 0,
                           "total_dims": len(EXPECTED_FACTS), "details": {}}
            print()

        # ---- 看发送内容 ----
        print("  实际发送：%d 条 / %d token" % (len(msgs), tok))
        print()
        for m in msgs:
            prefix = {"system": "[S]", "user": "[U]", "assistant": "[A]"}.get(m["role"], "[?]")
            print("    %s %s" % (prefix, m["content"][:70].replace("\n", " ")))
        print()

        # ---- 调模型 ----
        print("  调模型...")
        r = call_model(msgs)

        print()
        print("  回答：%s" % r["content"][:200])
        print()

        # 用回答判定（模型能不能用上这些事实）
        answer_check = check_facts(r["content"])

        print("  【回答判定】")
        print("    关键事实：%d/%d 项" % (
            answer_check["hit_count"], answer_check["total_dims"]))
        print("    得分：%d%%" % answer_check["score"])

        results.append({
            "keep_turns": keep_turns,
            "sent_messages": len(msgs),
            "sent_tokens": tok,
            "extracted_facts": cm.long_term_facts,
            "extract_quality_score": facts_check["score"],
            "extract_details": facts_check["details"],
            "reply": r["content"],
            "answer_score": answer_check["score"],
            "answer_details": answer_check["details"],
            "extract_time": round(extract_time, 1),
        })

    # ---- 汇总 ----
    print()
    print("=" * 76)
    print("汇总")
    print("=" * 76)
    print()
    print("%-16s %-12s %-16s %-14s" % (
        "配置", "token", "提取质量", "回答得分"))
    print("-" * 76)

    for r in results:
        print("%-16s %-12d %-16s %-14s" % (
            "留 %d 轮" % r["keep_turns"],
            r["sent_tokens"],
            "%d%%" % r["extract_quality_score"],
            "%d%%" % r["answer_score"],
        ))

    # ---- 三方案对比 ----
    print()
    print("=" * 76)
    print("三种方案对比")
    print("=" * 76)
    print()

    print("%-22s %-12s %-14s" % ("策略", "token", "事实得分"))
    print("-" * 76)

    # exp1
    p1 = os.path.abspath(os.path.join(HERE, "..", "结果", "exp1_sliding.json"))
    if os.path.exists(p1):
        with open(p1, encoding="utf-8") as f:
            d = json.load(f)
        best = max(d["results"], key=lambda r: r["facts_score"])
        print("%-22s %-12d %-14s" % (
            "滑动窗口（最好）", best["sent_tokens"], "%d%%" % best["facts_score"]))

    # exp2
    p2 = os.path.abspath(os.path.join(HERE, "..", "结果", "exp2_summary.json"))
    if os.path.exists(p2):
        with open(p2, encoding="utf-8") as f:
            d = json.load(f)
        best = min(d["results"], key=lambda r: r["sent_tokens"])
        print("%-22s %-12d %-14s" % (
            "摘要压缩（最省）", best["sent_tokens"], "%d%%" % best["facts_score"]))

    # exp3
    if results:
        best = min(results, key=lambda r: r["sent_tokens"])
        print("%-22s %-12d %-14s" % (
            "事实提取（最省）", best["sent_tokens"], "%d%%" % best["answer_score"]))

    print()
    print("=" * 76)
    print("结论")
    print("=" * 76)
    print()

    if results:
        best = min(results, key=lambda r: r["sent_tokens"])
        print("  · 事实提取的 token 效率：%d token" % best["sent_tokens"])
        print("  · 提取质量：%d%%（JSON 字段命中率）" % best["extract_quality_score"])
        print("  · 回答得分：%d%%（模型能不能用上）" % best["answer_score"])
        print()

        if best["extract_quality_score"] == 100:
            print("  ✅ 提取完整：所有关键事实都被抽出来了")
        else:
            print("  ⚠️ 提取不全：有 %d 个维度没抽到，可能是提示词需要调整" % (
                len(EXPECTED_FACTS) - best["extract_quality_score"] * len(EXPECTED_FACTS) // 100))

        print()
        print("  结构化提取的最大优势：")
        print("    · 能直接验证（比对 JSON 字段，不用读语义）")
        print("    · 能持久化（存磁盘，跨会话复用）")
        print("    · 更省 token（比自然语言摘要紧凑）")
        print()
        print("  代价：")
        print("    · 丢失对话流（不知道'聊过什么'）")
        print("    · 依赖抽取提示词的质量")

    # ---- 保存 ----
    out_dir = os.path.abspath(os.path.join(HERE, "..", "结果"))
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, "exp3_facts.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"strategy": "facts", "results": results},
                  f, ensure_ascii=False, indent=2)

    print()
    print("结果已保存：%s" % out)
    print()

    return 0


if __name__ == "__main__":
    sys.exit(main())