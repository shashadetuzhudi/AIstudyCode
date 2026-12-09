r"""
exp5_compare_all.py —— 实验 9-5：五种方案综合对比

═══════════════════════════════════════════════════════════════════════════════
【这个实验做什么】

    把前面四个实验的方案放在一起，正面对比。

    五种策略：
        ① none          不压缩（基准）
        ② sliding       滑动窗口
        ③ summary       摘要压缩
        ④ facts         事实提取
        ⑤ facts+sliding 事实提取 + 滑动窗口（推荐）

═══════════════════════════════════════════════════════════════════════════════
【两个考察维度】

    ① 长期记忆：第 1 轮埋的事实，第 19 轮还记不记得
    ② 短期连贯：第 18 轮讨论的"缓存一致性"，能不能接上

    好的策略要同时满足两者。

═══════════════════════════════════════════════════════════════════════════════
【运行】

    需要 7B 服务在 8083
    python exp5_compare_all.py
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
from test_dialog import DIALOG, check_facts, check_context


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


# ═══════════════════════════════════════════════════════════════════════════
# 策略定义
# ═══════════════════════════════════════════════════════════════════════════
STRATEGIES = [
    ("① 不压缩", "none", {}),
    ("② 滑动窗口", "sliding", {"keep_recent_turns": 3}),
    ("③ 摘要压缩", "summary", {"keep_recent_turns": 2, "summary_target": 80}),
    ("④ 事实提取", "facts", {"keep_recent_turns": 2}),
    ("⑤ 事实+滑窗", "facts+sliding", {"keep_recent_turns": 3}),
]


def run_strategy(name, strategy, kwargs):
    """跑一个策略，返回结果。"""

    print()
    print("=" * 76)
    print(name)
    print("=" * 76)
    print()

    cm = ContextManager(
        system_prompt="你是一个有帮助的助手。",
        max_tokens=2048,
        reserve_output=400,
        strategy=strategy,
        verbose=False,
        **kwargs,
    )

    # 喂入所有历史（除最后一个问题）
    for role, content in DIALOG[:-1]:
        cm.add_message(role, content)

    # ---- 考察 1：短期连贯（第 18 轮的指代）----
    # 此时历史里已经有第 18 轮的"缓存一致性"讨论
    ctx_question = "刚才你说的缓存一致性，具体怎么实现比较好？"

    # 【注意】不要把 ctx_question 加两次
    # 正确流程：
    #   ① 先加问题
    #   ② 取 messages（此时策略会压缩）
    #   ③ 调模型
    cm.add_message("user", ctx_question)

    # 触发压缩（如果是 summary/facts 策略）
    t_compress = 0.0
    if strategy in ("summary", "facts", "facts+sliding"):
        t0 = time.time()
        _ = cm.get_messages()
        t_compress = time.time() - t0

    msgs = cm.get_messages()
    tok = sum(estimate_tokens(m["content"]) for m in msgs)

    print("  【压缩状态】")
    print("    完整历史：%d 条（%d token）" % (
        len(cm.full_history),
        sum(estimate_tokens(m["content"]) for m in cm.full_history)))
    print("    实际发送：%d 条（%d token）" % (len(msgs), tok))
    if t_compress > 0:
        print("    压缩耗时：%.1f 秒" % t_compress)
    print()

    # 调模型答"连贯性"问题
    print("  问：%s" % ctx_question)
    r1 = call_model(msgs)
    print("  答：%s" % r1["content"][:150])

    ctx_check = check_context(r1["content"])
    print("  连贯性：%s" % ("✅ 接上了" if ctx_check["connected"] else "❌ 没接上"))
    print()

    # ---- 考察 2：长期记忆 ----
    # 现在问"我叫什么"
    cm.add_message("assistant", r1["content"])
    cm.add_message("user", "对了，你还记得我叫什么、做什么的吗？")

    msgs2 = cm.get_messages()
    tok2 = sum(estimate_tokens(m["content"]) for m in msgs2)

    print("  问：对了，你还记得我叫什么、做什么的吗？")
    r2 = call_model(msgs2)
    print("  答：%s" % r2["content"][:150])

    facts = check_facts(r2["content"])
    print("  长期记忆：%d/%d 项命中" % (facts["hit_count"], facts["total_dims"]))
    for dim, hit in facts["details"].items():
        print("    %-12s %s" % (dim, "✅" if hit else "❌"))
    print()

    return {
        "name": name,
        "strategy": strategy,
        "full_tokens": sum(estimate_tokens(m["content"]) for m in cm.full_history),
        "sent_tokens": tok2,
        "compress_time": round(t_compress, 1),
        "context_connected": ctx_check["connected"],
        "facts_score": facts["score"],
        "facts_details": facts["details"],
        "reply_ctx": r1["content"],
        "reply_facts": r2["content"],
    }


def main():
    try:
        import urllib.request
        urllib.request.urlopen(BASE_URL + "/health", timeout=3)
    except Exception:
        print("❌ 7B 服务不可达：%s" % BASE_URL)
        return 1

    print("=" * 76)
    print("实验 9-5：五种压缩策略综合对比")
    print("=" * 76)
    print()
    print("测试对话：19 轮")
    print("  · 第 1 轮：埋关键事实（姓名、职业、项目、技术栈）")
    print("  · 第 2~16 轮：闲聊 + 技术讨论")
    print("  · 第 17 轮：给出方案（缓存一致性）")
    print("  · 第 18 轮：考察连贯性（'刚才说的缓存一致性'）")
    print("  · 第 19 轮：考察长期记忆（'我叫什么'）")
    print()

    results = []

    for name, strategy, kwargs in STRATEGIES:
        try:
            r = run_strategy(name, strategy, kwargs)
            results.append(r)
        except Exception as e:
            print()
            print("❌ %s 失败：%s" % (name, str(e)[:200]))
            print()

    if not results:
        return 1

    # ---- 汇总 ----
    print()
    print("=" * 76)
    print("汇总对比")
    print("=" * 76)
    print()
    print("%-16s %-10s %-10s %-12s %-12s" % (
        "策略", "token", "压缩率", "长期记忆", "短期连贯"))
    print("-" * 76)

    base_tok = results[0]["sent_tokens"]

    for r in results:
        rate = 100 * (1 - r["sent_tokens"] / base_tok) if base_tok else 0
        print("%-16s %-10d %-10s %-12s %-12s" % (
            r["name"],
            r["sent_tokens"],
            "%.0f%%" % rate if rate > 0 else "—",
            "%d%%" % r["facts_score"],
            "✅" if r["context_connected"] else "❌",
        ))

    # ---- 结论 ----
    print()
    print("=" * 76)
    print("结论")
    print("=" * 76)
    print()

    # 找"两项都满足"且 token 最少的
    both_ok = [r for r in results if r["facts_score"] >= 75 and r["context_connected"]]

    if both_ok:
        best = min(both_ok, key=lambda r: r["sent_tokens"])
        print("  ✅ 推荐方案：%s" % best["name"])
        print("     token：%d（压缩 %.0f%%）" % (
            best["sent_tokens"], 100 * (1 - best["sent_tokens"] / base_tok)))
        print("     长期记忆：%d%%" % best["facts_score"])
        print("     短期连贯：✅")
        if best["compress_time"] > 0:
            print("     压缩耗时：%.1f 秒" % best["compress_time"])
    else:
        print("  ⚠️ 没有方案能同时满足'记得事实'和'接上话题'")
        print()
        for r in results:
            print("     %s：事实 %d%%，连贯 %s" % (
                r["name"], r["facts_score"],
                "✅" if r["context_connected"] else "❌"))

    print()
    print("  各策略的适用场景：")
    print()
    print("    不压缩   → 短对话（<10 轮），不想丢任何信息")
    print("    滑动窗口 → 闲聊场景，不需要记住早期内容")
    print("    摘要压缩 → 通用对话，兼顾事实和连贯")
    print("    事实提取 → 助手/客服，重点是记住用户属性")
    print("    事实+滑窗 → 长对话通用（推荐）")

    # ---- 保存 ----
    out_dir = os.path.abspath(os.path.join(HERE, "..", "结果"))
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, "exp5_compare.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"results": results}, f, ensure_ascii=False, indent=2)

    print()
    print("结果已保存：%s" % out)
    print()

    return 0


if __name__ == "__main__":
    sys.exit(main())