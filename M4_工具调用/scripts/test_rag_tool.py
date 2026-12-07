r"""
test_rag_tool.py —— M4-3：RAG 改造成工具，验证"按需查"

【核心对比】

    M3（强制 RAG）              M4（工具调用）
    ─────────────              ─────────────
    问了就查，不管什么            模型判断要不要查
    "你好" → 查 → 16秒          "你好" → 不查 → <1秒
    "芙莉莲" → 查 → 16秒        "芙莉莲" → 查 → 16秒

【测什么】

    1. 闲聊时是否【不调用】 search_knowledge
    2. 知识问题时是否【调用】 search_knowledge
    3. 对比 M3 的强制检索，看延迟差多少

【预期】

    闲聊题：延迟从 16 秒降到 1 秒以内
    知识题：延迟保持（该慢还是慢）
    准确率：不下降
"""

import argparse
import json
import os
import sys
import time

from tool_loop import ToolLoop
from tools import TOOLS

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.abspath(os.path.join(HERE, "..", "结果"))
M3_SCRIPTS = r"F:\DeepSeekProject\2026-11-27-本地AI训练入门\M3_RAG\scripts"
M3_KNOWLEDGE = r"F:\DeepSeekProject\2026-11-27-本地AI训练入门\M3_RAG\data\anime_knowledge.md"


# ============================================================
# 测试题：闲聊 vs 知识
# ============================================================
CASES = [
    # ---- 闲聊：不该查 ----
    {"id": "C1", "type": "闲聊", "q": "你好", "should_search": False},
    {"id": "C2", "type": "闲聊", "q": "你是谁", "should_search": False},
    {"id": "C3", "type": "闲聊", "q": "谢谢", "should_search": False},
    {"id": "C4", "type": "闲聊", "q": "今天心情不错", "should_search": False},
    {"id": "C5", "type": "闲聊", "q": "1加1等于几", "should_search": False},

    # ---- 知识：该查 ----
    {"id": "K1", "type": "知识", "q": "《葬送的芙莉莲》是哪家动画公司做的",
     "should_search": True, "keyword": "Madhouse"},
    {"id": "K2", "type": "知识", "q": "五条悟的领域展开叫什么",
     "should_search": True, "keyword": "无量空处"},
    {"id": "K3", "type": "知识", "q": "进击的巨人里的三重墙叫什么",
     "should_search": True, "keyword": "玛丽亚"},
    {"id": "K4", "type": "知识", "q": "孤独摇滚里乐队叫什么名字",
     "should_search": True, "keyword": "结束乐队"},
    {"id": "K5", "type": "知识", "q": "赛博朋克边缘行者有几集",
     "should_search": True, "keyword": "10"},
]


# ============================================================
# M3 的强制检索（对照组）
# ============================================================
_RETRIEVER = None


def get_retriever():
    global _RETRIEVER
    if _RETRIEVER is None:
        if M3_SCRIPTS not in sys.path:
            sys.path.insert(0, M3_SCRIPTS)
        from retriever_hybrid import HybridRetriever
        _RETRIEVER = HybridRetriever(M3_KNOWLEDGE)
    return _RETRIEVER


def build_rag_prompt(question, retrieved, max_chars=700):
    refs = []
    for doc, score in retrieved:
        refs.append("[%s] %s\n%s" % (doc["id"], doc["title"], doc["content"][:max_chars]))
    return (
        "请只根据下面提供的参考资料回答问题。\n"
        "1. 如果资料里没有相关信息，就直接回答\"资料里没提到\"，不要自己编。\n"
        "2. 回答时用 [编号] 标注引用。\n"
        "\n【参考资料】\n%s\n\n【问题】\n%s"
        % ("\n\n".join(refs), question)
    )


def call_plain(base, model, user_msg, max_tokens=350):
    """直接调模型（不带工具、不带 RAG）。"""
    import urllib.request

    body = {
        "model": model,
        "messages": [{"role": "user", "content": user_msg}],
        "temperature": 0.3,
        "max_tokens": max_tokens,
    }
    req = urllib.request.Request(
        base + "/v1/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=300) as r:
        d = json.loads(r.read().decode("utf-8"))
    return d["choices"][0]["message"].get("content", "").strip(), time.time() - t0


def run_m3_forced(base, model, q):
    """M3 方式：强制先检索，再拼 prompt。"""
    t0 = time.time()
    r = get_retriever()
    retrieved = r.search(q, top_k=3)
    t_retrieve = time.time() - t0

    prompt = build_rag_prompt(q, retrieved)
    reply, t_gen = call_plain(base, model, prompt)

    return {
        "reply": reply,
        "retrieved": [d["id"] for d, _ in retrieved],
        "prompt_len": len(prompt),
        "t_retrieve": round(t_retrieve, 3),
        "t_gen": round(t_gen, 2),
        "t_total": round(t_retrieve + t_gen, 2),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8083)
    parser.add_argument("--model", default="qwen7b-base")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--skip-m3", action="store_true", help="跳过 M3 对照组（省时间）")
    args = parser.parse_args()

    base = "http://127.0.0.1:%d" % args.port

    print("=" * 80)
    print("M4-3：RAG 改造成工具 —— 验证「按需查」")
    print("=" * 80)
    print("服务：%s  模型：%s" % (base, args.model))
    print()

    # 只给 search_knowledge 一个工具，聚焦对比
    only_search = [t for t in TOOLS if t["function"]["name"] == "search_knowledge"]
    loop = ToolLoop(base_url=base, model=args.model, tools=only_search)

    if not loop.health():
        raise SystemExit("服务不可达：%s" % base)

    cases = CASES[:args.limit] if args.limit else CASES
    results = []

    print("%-4s %-6s %-42s %-10s %-9s" % ("ID", "类型", "问题", "是否检索", "耗时"))
    print("-" * 80)

    for case in cases:
        q = case["q"]

        # ---- M4：工具调用 ----
        r = loop.run(q)
        did_search = any(c["name"] == "search_knowledge" for c in r["tool_calls"])

        row = {
            "id": case["id"],
            "type": case["type"],
            "q": q,
            "should_search": case["should_search"],
            "did_search": did_search,
            "m4_reply": r["reply"],
            "m4_time": r["elapsed"],
            "m4_rounds": r["rounds"],
            "correct_decision": did_search == case["should_search"],
        }

        # ---- M3：强制检索（对照组）----
        if not args.skip_m3:
            m3 = run_m3_forced(base, args.model, q)
            row["m3_reply"] = m3["reply"]
            row["m3_time"] = m3["t_total"]
            row["m3_prompt_len"] = m3["prompt_len"]
            row["m3_retrieved"] = m3["retrieved"]

        results.append(row)

        mark = "✅" if row["correct_decision"] else "❌"
        print("%-4s %-6s %-42s %s%-6s %-9s" % (
            case["id"], case["type"], q[:42],
            mark, "查了" if did_search else "没查",
            "%.2fs" % r["elapsed"],
        ))

    # ============================================================
    # 汇总
    # ============================================================
    print()
    print("=" * 80)
    print("汇总")
    print("=" * 80)
    print()

    for t in ["闲聊", "知识"]:
        sub = [x for x in results if x["type"] == t]
        if not sub:
            continue
        correct = sum(1 for x in sub if x["correct_decision"])
        print("%s类：决策正确 %d/%d (%.0f%%)" % (
            t, correct, len(sub), 100 * correct / len(sub)))

    print()
    if not args.skip_m3:
        print("%-6s %-14s %-14s %-12s" % ("类型", "M3 强制RAG", "M4 工具调用", "差值"))
        print("-" * 80)
        for t in ["闲聊", "知识"]:
            sub = [x for x in results if x["type"] == t]
            if not sub:
                continue
            m3_avg = sum(x["m3_time"] for x in sub) / len(sub)
            m4_avg = sum(x["m4_time"] for x in sub) / len(sub)
            print("%-6s %-14s %-14s %+.2fs" % (
                t,
                "%.2fs" % m3_avg,
                "%.2fs" % m4_avg,
                m4_avg - m3_avg,
            ))
        print("-" * 80)
        m3_all = sum(x["m3_time"] for x in results) / len(results)
        m4_all = sum(x["m4_time"] for x in results) / len(results)
        print("%-6s %-14s %-14s %+.2fs" % (
            "总体", "%.2fs" % m3_all, "%.2fs" % m4_all, m4_all - m3_all))

        # 闲聊专项
        chat = [x for x in results if x["type"] == "闲聊"]
        if chat:
            m3c = sum(x["m3_time"] for x in chat) / len(chat)
            m4c = sum(x["m4_time"] for x in chat) / len(chat)
            print()
            print("⭐ 闲聊类延迟：M3 %.2fs → M4 %.2fs（%s%.0f%%）" % (
                m3c, m4c, "-" if m4c < m3c else "+",
                abs(m4c - m3c) / m3c * 100,
            ))

    # ---- 保存 ----
    os.makedirs(OUT_DIR, exist_ok=True)
    out = os.path.join(OUT_DIR, "m4_rag_tool_test.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"model": args.model, "port": args.port, "details": results},
                  f, ensure_ascii=False, indent=2)

    print()
    print("结果已保存：%s" % out)
    print()
    print("=" * 80)
    print("关键看这两件事：")
    print("  1. 闲聊类【决策正确率】应该高（都不该查）")
    print("  2. 闲聊类【延迟】应该明显下降")
    print("=" * 80)


if __name__ == "__main__":
    main()