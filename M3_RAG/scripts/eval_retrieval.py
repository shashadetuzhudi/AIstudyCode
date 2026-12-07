"""
eval_retrieval.py —— 检索命中率评测（BM25 / 向量 通用）

对 test_cases.py 里的每道题跑检索，统计：
    - Top-1 命中率
    - Top-3 命中率
    - 按题型（直接/同义/组合）分组的命中率

用法：
    # 测 BM25
    python eval_retrieval.py --method bm25

    # 测向量（需要先下载 embedding 模型）
    python eval_retrieval.py --method vector

    # 两者对比
    python eval_retrieval.py --method both
"""

import argparse
import os
import sys

from test_cases import TEST_CASES

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
KNOWLEDGE = os.path.abspath(os.path.join(HERE, "..", "data", "knowledge.md"))


def eval_one(retriever, name):
    """对一道题判断命中情况。"""
    results = retriever.search(name, top_k=3)
    ids = [d["id"] for d, _ in results]
    return ids


def run_eval(retriever, label):
    """跑全部题目，返回统计结果。"""
    print()
    print("=" * 74)
    print("检索评测：%s" % label)
    print("=" * 74)
    print()

    stats = {
        "top1": 0,
        "top3": 0,
        "total": 0,
        "by_type": {},
        "details": [],
    }

    for case in TEST_CASES:
        got = eval_one(retriever, case["q"])
        gold = case["gold"]

        # Top-1 命中：第一名在 gold 里
        hit1 = got and got[0] in gold
        # Top-3 命中：前 3 里有任一在 gold 里
        hit3 = any(g in gold for g in got)

        stats["total"] += 1
        if hit1:
            stats["top1"] += 1
        if hit3:
            stats["top3"] += 1

        t = case["type"]
        stats["by_type"].setdefault(t, {"top1": 0, "top3": 0, "total": 0})
        stats["by_type"][t]["total"] += 1
        if hit1:
            stats["by_type"][t]["top1"] += 1
        if hit3:
            stats["by_type"][t]["top3"] += 1

        stats["details"].append({
            "id": case["id"],
            "type": t,
            "q": case["q"],
            "gold": gold,
            "got": got,
            "hit1": hit1,
            "hit3": hit3,
        })

        mark1 = "✅" if hit1 else ("🟡" if hit3 else "❌")
        print("%s [%s][%s] %s" % (mark1, case["id"], t, case["q"]))
        print("     期望 %s | 实际 Top3: %s" % (",".join(gold), ",".join(got) if got else "无"))

    # ---- 汇总 ----
    print()
    print("-" * 74)
    print("汇总：%s" % label)
    print("-" * 74)
    print("%-8s %-12s %-12s" % ("题型", "Top-1 命中", "Top-3 命中"))
    print("-" * 74)

    for t in ["直接", "同义", "组合"]:
        if t not in stats["by_type"]:
            continue
        d = stats["by_type"][t]
        print("%-8s %-12s %-12s" % (
            t,
            "%d/%d (%.0f%%)" % (d["top1"], d["total"], 100 * d["top1"] / d["total"]),
            "%d/%d (%.0f%%)" % (d["top3"], d["total"], 100 * d["top3"] / d["total"]),
        ))

    print("-" * 74)
    print("%-8s %-12s %-12s" % (
        "总体",
        "%d/%d (%.0f%%)" % (stats["top1"], stats["total"],
                            100 * stats["top1"] / stats["total"]),
        "%d/%d (%.0f%%)" % (stats["top3"], stats["total"],
                            100 * stats["top3"] / stats["total"]),
    ))
    print("-" * 74)

    return stats


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--method", choices=["bm25", "vector", "hybrid", "all"], default="bm25")
    args = parser.parse_args()

    results = {}

    if args.method in ("bm25", "all"):
        from retriever_bm25 import BM25Retriever
        print("初始化 BM25...")
        r = BM25Retriever(KNOWLEDGE)
        results["bm25"] = run_eval(r, "BM25 关键词检索")

    if args.method in ("vector", "all"):
        try:
            from retriever_vector import VectorRetriever
            print()
            print("初始化向量检索...")
            r = VectorRetriever(KNOWLEDGE)
            results["vector"] = run_eval(r, "向量语义检索")
        except ImportError as e:
            print()
            print("[跳过向量检索] %s" % e)
            print("先运行：python setup_embedding.py")

    if args.method in ("hybrid", "all"):
        try:
            from retriever_hybrid import HybridRetriever
            print()
            print("初始化混合检索...")
            r = HybridRetriever(KNOWLEDGE)
            results["hybrid"] = run_eval(r, "混合检索（RRF 融合）")
        except ImportError as e:
            print()
            print("[跳过混合检索] %s" % e)

    # ---- 对比 ----
    if len(results) >= 2:
        print()
        print("=" * 78)
        print("对比矩阵（Top-1 命中率）")
        print("=" * 78)
        print()

        names = list(results.keys())
        header = "%-8s" % "题型"
        for n in names:
            header += " %-16s" % n.upper()
        print(header)
        print("-" * 78)

        for t in ["直接", "同义", "组合"]:
            row = "%-8s" % t
            for n in names:
                d = results[n]["by_type"].get(t)
                if d:
                    row += " %-16s" % ("%d/%d (%.0f%%)" % (d["top1"], d["total"],
                                                          100 * d["top1"] / d["total"]))
                else:
                    row += " %-16s" % "-"
            print(row)

        print("-" * 78)
        row = "%-8s" % "总体"
        for n in names:
            d = results[n]
            row += " %-16s" % ("%d/%d (%.0f%%)" % (d["top1"], d["total"],
                                                  100 * d["top1"] / d["total"]))
        print(row)
        print("-" * 78)

        print()
        print("=" * 78)
        print("Top-3 命中率")
        print("=" * 78)
        print()

        header = "%-8s" % "题型"
        for n in names:
            header += " %-16s" % n.upper()
        print(header)
        print("-" * 78)

        for t in ["直接", "同义", "组合"]:
            row = "%-8s" % t
            for n in names:
                d = results[n]["by_type"].get(t)
                if d:
                    row += " %-16s" % ("%d/%d (%.0f%%)" % (d["top3"], d["total"],
                                                          100 * d["top3"] / d["total"]))
                else:
                    row += " %-16s" % "-"
            print(row)

        print("-" * 78)
        row = "%-8s" % "总体"
        for n in names:
            d = results[n]
            row += " %-16s" % ("%d/%d (%.0f%%)" % (d["top3"], d["total"],
                                                  100 * d["top3"] / d["total"]))
        print(row)
        print("-" * 78)

        print()
        print("解读要点：")
        print("  1. 「直接」型：关键词明确，BM25 应该够用")
        print("  2. 「同义」型：语义检索的主场，但小模型 + 短文本时未必赢")
        print("  3. 「组合」型：都需要多文档召回，普遍较弱")
        print("  4. 看哪种方法失败的题【不一样】—— 那才是融合的价值")


if __name__ == "__main__":
    main()