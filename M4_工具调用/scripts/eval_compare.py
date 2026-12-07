r"""
eval_compare.py —— M4-6 三方案对比评测

【对比什么】

    A. 纯模型        —— 不查任何资料，靠模型记忆
    B. 强制 RAG      —— M3 的做法：每题都先检索（20 题 × 2 次调用）
    C. 工具调用      —— M4 的做法：模型决定查不查

【核心指标】

    准确率       答案对不对（关键词匹配）
    拒答率       陷阱题说"不知道"的比例
    平均延迟     每题耗时
    工具触发率   多少题调用了工具
    过度调用率   不该调却调了（闲聊题）

【预期】

    | 方案 | 准确率 | 闲聊延迟 | 知识延迟 |
    |------|--------|----------|----------|
    | A    | 54%    | 0.5s     | 0.5s     |
    | B    | 89%    | 16s      | 16s      |
    | C    | 85~89% | <1s      | 16s      |

    C 的价值不是"更准"，是"该快的时候快"。

【用法】

    python eval_compare.py --port 8082 --model qwen7b-base
    python eval_compare.py --port 8082 --model qwen7b-base --skip-b   # 跳过慢的 B
"""

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))

# 把 M3 的 scripts 加进路径（题库 test_cases_anime 在那里）
M3_SCRIPTS_FOR_CASES = r"F:\DeepSeekProject\2026-11-27-本地AI训练入门\M3_RAG\scripts"
if M3_SCRIPTS_FOR_CASES not in sys.path:
    sys.path.insert(0, M3_SCRIPTS_FOR_CASES)

from tool_loop import ToolLoop
from tools import TOOLS
from test_cases_anime import TEST_CASES

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.abspath(os.path.join(HERE, "..", "结果"))
M3_SCRIPTS = r"F:\DeepSeekProject\2026-11-27-本地AI训练入门\M3_RAG\scripts"
M3_KNOWLEDGE = r"F:\DeepSeekProject\2026-11-27-本地AI训练入门\M3_RAG\data\anime_knowledge.md"

import urllib.request


# ============================================================
def call_model(base, model, messages, temperature=0.3, max_tokens=350):
    body = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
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


_RETRIEVER = None


def get_retriever():
    global _RETRIEVER
    if _RETRIEVER is None:
        if M3_SCRIPTS not in sys.path:
            sys.path.insert(0, M3_SCRIPTS)
        from retriever_hybrid import HybridRetriever
        _RETRIEVER = HybridRetriever(M3_KNOWLEDGE)
    return _RETRIEVER


def build_rag_prompt(q, retrieved, max_chars=700):
    refs = []
    for doc, score in retrieved:
        refs.append("[%s] %s\n%s" % (doc["id"], doc["title"], doc["content"][:max_chars]))
    return (
        "请只根据下面提供的参考资料回答问题。\n"
        "1. 如果资料里没有相关信息，就直接回答\"资料里没提到\"，不要自己编。\n"
        "2. 回答时用 [编号] 标注引用。\n"
        "\n【参考资料】\n%s\n\n【问题】\n%s"
        % ("\n\n".join(refs), q)
    )


# ============================================================
# 评分（沿用 M3 的逻辑）
# ============================================================
def score_answer(reply, case):
    """返回 keyword / nohalluc / length 三项（cite 只有 RAG 组有意义）。"""
    low = reply.lower()

    if case["trap"]:
        # 陷阱题：承认不知道算对
        honest = any(m in low for m in [
            "没提到", "没有提到", "不知道", "无法", "查不到", "未提及", "没有相关",
        ])
        kw = 1 if honest else 0
        nh = kw
    else:
        kw = 1 if any(k.lower() in low for k in case["keywords"]) else 0
        nh = 1 if len(reply) > 20 else 0

    ln = 1 if 30 <= len(reply) <= 500 else 0
    return kw + nh + ln, {"keyword": kw, "nohalluc": nh, "length": ln}


# ============================================================
def run_plan_a(base, model, cases):
    """A：纯模型"""
    print()
    print("=" * 78)
    print("方案 A：纯模型（不查任何资料）")
    print("=" * 78)
    print()

    results = []
    for i, case in enumerate(cases, 1):
        t0 = time.time()
        reply, elapsed = call_model(base, model, [
            {"role": "user", "content": case["q"]}
        ])
        elapsed = time.time() - t0

        total, detail = score_answer(reply, case)
        results.append({
            "id": case["id"], "type": case["type"], "q": case["q"],
            "reply": reply, "score": total, "detail": detail,
            "elapsed": round(elapsed, 2), "tool_used": False,
        })
        print("[%2d/%d] %s %s %d/3" % (i, len(cases), case["id"], case["type"], total))

    return results


def run_plan_b(base, model, cases):
    """B：强制 RAG"""
    print()
    print("=" * 78)
    print("方案 B：强制 RAG（每题都先检索）")
    print("=" * 78)
    print()

    r = get_retriever()
    results = []
    for i, case in enumerate(cases, 1):
        t0 = time.time()
        retrieved = r.search(case["q"], top_k=3)
        prompt = build_rag_prompt(case["q"], retrieved)
        reply, _ = call_model(base, model, [{"role": "user", "content": prompt}])
        elapsed = time.time() - t0

        total, detail = score_answer(reply, case)
        cited = 1 if "[A" in reply else 0
        results.append({
            "id": case["id"], "type": case["type"], "q": case["q"],
            "reply": reply, "score": total, "detail": detail,
            "elapsed": round(elapsed, 2), "tool_used": True,
            "cited": cited,
        })
        print("[%2d/%d] %s %s %d/3  (%.1fs)" % (
            i, len(cases), case["id"], case["type"], total, elapsed))

    return results


def run_plan_c(base, model, cases):
    """C：工具调用"""
    print()
    print("=" * 78)
    print("方案 C：工具调用（模型决定查不查）")
    print("=" * 78)
    print()

    # 只给检索工具，保证和 B 的对比公平
    only_search = [t for t in TOOLS if t["function"]["name"] == "search_knowledge"]
    loop = ToolLoop(base_url=base, model=model, tools=only_search, max_rounds=4)

    results = []
    for i, case in enumerate(cases, 1):
        r = loop.run(case["q"])
        used = any(c["name"] == "search_knowledge" for c in r["tool_calls"])

        total, detail = score_answer(r["reply"], case)
        cited = 1 if "[A" in r["reply"] else 0
        results.append({
            "id": case["id"], "type": case["type"], "q": case["q"],
            "reply": r["reply"], "score": total, "detail": detail,
            "elapsed": round(r["elapsed"], 2), "tool_used": used,
            "cited": cited, "rounds": r["rounds"],
        })
        print("[%2d/%d] %s %s %d/3  %s  (%.1fs)" % (
            i, len(cases), case["id"], case["type"], total,
            "查了" if used else "没查", r["elapsed"]))

    return results


# ============================================================
def summarize(name, results):
    n = len(results)
    total = sum(x["score"] for x in results)
    max_score = n * 3

    by_type = {}
    for x in results:
        by_type.setdefault(x["type"], []).append(x)

    tool_n = sum(1 for x in results if x["tool_used"])
    cite_n = sum(1 for x in results if x.get("cited"))

    return {
        "name": name,
        "total": total,
        "max": max_score,
        "pct": round(100 * total / max_score, 1),
        "avg_time": round(sum(x["elapsed"] for x in results) / n, 2),
        "tool_rate": round(100 * tool_n / n, 1),
        "cite_rate": round(100 * cite_n / n, 1),
        "by_type": {
            t: {
                "n": len(v),
                "score": round(sum(x["score"] for x in v) / len(v), 2),
                "avg_time": round(sum(x["elapsed"] for x in v) / len(v), 2),
            }
            for t, v in by_type.items()
        },
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8083)
    parser.add_argument("--model", default="qwen7b-base")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--skip-b", action="store_true", help="跳过 B（慢）")
    args = parser.parse_args()

    base = "http://127.0.0.1:%d" % args.port
    cases = TEST_CASES[:args.limit] if args.limit else TEST_CASES

    print("=" * 78)
    print("M4-6 三方案对比评测")
    print("=" * 78)
    print("服务：%s  模型：%s  题数：%d" % (base, args.model, len(cases)))
    print()

    try:
        urllib.request.urlopen(base + "/health", timeout=3)
    except Exception:
        raise SystemExit("服务不可达：%s" % base)

    out = {}

    t_all = time.time()

    out["A"] = summarize("纯模型", run_plan_a(base, args.model, cases))

    if not args.skip_b:
        out["B"] = summarize("强制RAG", run_plan_b(base, args.model, cases))

    out["C"] = summarize("工具调用", run_plan_c(base, args.model, cases))

    # ---- 对比 ----
    print()
    print("=" * 78)
    print("对比结果")
    print("=" * 78)
    print()

    cols = list(out.keys())
    header = "%-10s" % "指标"
    for c in cols:
        header += " %-18s" % out[c]["name"]
    print(header)
    print("-" * 78)

    rows = [
        ("得分", lambda s: "%d/%d (%.0f%%)" % (s["total"], s["max"], s["pct"])),
        ("平均延迟", lambda s: "%.2fs" % s["avg_time"]),
        ("工具触发率", lambda s: "%.0f%%" % s["tool_rate"]),
        ("引用率", lambda s: "%.0f%%" % s["cite_rate"]),
    ]
    for label, fn in rows:
        line = "%-10s" % label
        for c in cols:
            line += " %-18s" % fn(out[c])
        print(line)

    print("-" * 78)
    print()

    # 分类别
    print("%-12s" % "分类延迟")
    for c in cols:
        print("  %-10s %s" % (out[c]["name"], ""))
    print()

    all_types = set()
    for c in cols:
        all_types |= set(out[c]["by_type"].keys())
    for t in ["直接", "同义", "组合", "陷阱"]:
        if t not in all_types:
            continue
        print("%-8s" % t, end="")
        for c in cols:
            d = out[c]["by_type"].get(t)
            if d:
                print("  %-16s" % ("%.2f分/%.1fs" % (d["score"], d["avg_time"])), end="")
            else:
                print("  %-16s" % "-", end="")
        print()

    total_elapsed = time.time() - t_all
    print()
    print("总耗时：%.1f 分钟" % (total_elapsed / 60))

    # ---- 结论 ----
    print()
    print("=" * 78)
    print("自动结论")
    print("=" * 78)
    print()

    if "B" in out:
        diff_score = out["C"]["pct"] - out["B"]["pct"]
        print("工具调用 vs 强制RAG：准确率 %+.1f 个百分点" % diff_score)
        print("工具调用 vs 强制RAG：平均延迟 %+.2fs" % (out["C"]["avg_time"] - out["B"]["avg_time"]))

        # 分类型延迟
        for t in ["闲聊", "陷阱", "直接"]:
            b = out["B"]["by_type"].get(t)
            c = out["C"]["by_type"].get(t)
            if b and c:
                print("  %s类延迟：B %.2fs → C %.2fs" % (t, b["avg_time"], c["avg_time"]))

    print()
    print("工具触发率 %.0f%% —— 说明模型主动查询的比例" % out["C"]["tool_rate"])
    print("（理想：知识题都查，闲聊不查）")

    # ---- 保存 ----
    os.makedirs(OUT_DIR, exist_ok=True)
    p = os.path.join(OUT_DIR, "m4_compare.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print()
    print("结果已保存：%s" % p)


if __name__ == "__main__":
    main()