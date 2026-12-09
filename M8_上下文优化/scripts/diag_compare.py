# -*- coding: utf-8 -*-
"""
diag_compare.py —— 诊断对比脚本的阈值逻辑问题

【发现的问题】

    bge-m3 的 Top-3 命中率只有 60%，但单条查询明明是对的。

【原因】

    compare_embeddings.py 的阈值扫描逻辑有缺陷。

    它用"闲聊题的 Top-1 分数"当误触发判据：
        如果闲聊 Top-1 >= 阈值 → 算误触发

    但 bge-m3 里"你好"的 Top-1 分数是 0.521，
    比"帮我算 17乘23"的 calculator 分数（0.4731）还高！

    所以：
        阈值设 0.52 → 闲聊不误触发，但 calculator 也被滤掉了
        阈值设 0.47 → calculator 能过，但"你好"也过了

    这就导致 60% 的天花板。

【正确做法】

    不该只看"分数是否过阈值"，要看"Top-K 里有没有合适的工具"。

    更合理的评测：
        对每个 Top-K，直接判断"期望工具在不在 Top-K 里"，
        阈值只用来决定"要不要给工具"，不作为命中率的过滤条件。

    即：
        命中率 = 期望工具出现在 Top-K 里的比例（不管分数）
        误触发率 = 闲聊题在 Top-K 里出现了任何工具的比例
        然后单独扫描"阈值"这个参数，看它怎么影响误触发率

【这个脚本做什么】

    用正确的逻辑重新评测三个模型，输出干净的对比。
"""

import json
import os
import sys

import numpy as np

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.abspath(os.path.join(HERE, "..", "data"))
sys.path.insert(0, HERE)

from compare_embeddings import TEST_CASES
from tool_index import ToolIndex


def evaluate(model_key, tools, idx):
    """用正确逻辑评测一个模型。"""
    print()
    print("=" * 72)
    print("模型：%s" % model_key)
    print("=" * 72)

    texts = [ToolIndex.tool_to_text(t) for t in tools]
    V = idx._encode(texts, is_query=False)
    print("向量：%s" % (V.shape,))

    # 自检：向量是否退化为同一个
    n = len(V)
    off_diag = V @ V.T - np.eye(n)
    print("行间最大相似度：%.4f  %s" % (
        float(np.max(off_diag)),
        "（正常）" if np.max(off_diag) < 0.99 else "⚠️ 异常，向量可能全同"))

    # 逐条检索
    q_scores = []
    for case in TEST_CASES:
        v = idx.encode_query(case["q"])
        q_scores.append(V @ v)

    # ---- 不看阈值的纯 Top-K 命中率 ----
    print()
    print("【纯 Top-K 命中率（不考虑阈值）】")
    print()
    print("%-8s %-14s %-14s" % ("Top-K", "命中率", "误触发率"))
    print("-" * 72)

    k_stats = {}
    for k in [1, 3, 5, 10]:
        hit = 0
        use_n = 0
        fp = 0
        chat_n = 0

        for case, sc in zip(TEST_CASES, q_scores):
            top = [tools[i]["function"]["name"] for i in np.argsort(-sc)[:k]]

            if not case["expect"]:
                chat_n += 1
                if top:                       # 闲聊却给了工具
                    fp += 1
            else:
                use_n += 1
                if set(top) & set(case["expect"]):
                    hit += 1

        hr = 100 * hit / use_n if use_n else 0
        fr = 100 * fp / chat_n if chat_n else 0
        k_stats[k] = {"hit": round(hr), "fp": round(fr)}

        print("%-8d %-14s %-14s" % (
            k,
            "%d/%d (%.0f%%)" % (hit, use_n, hr),
            "%d/%d (%.0f%%)" % (fp, chat_n, fr),
        ))

    # ---- 分数分布（判断能否用阈值分开） ----
    print()
    print("【分数分布（判断阈值可行性）】")
    print()

    use_scores = []
    chat_scores = []
    for case, sc in zip(TEST_CASES, q_scores):
        if case["expect"]:
            # 期望工具里的最高分
            best = 0.0
            for i, t in enumerate(tools):
                if t["function"]["name"] in case["expect"]:
                    best = max(best, float(sc[i]))
            use_scores.append(best)
        else:
            chat_scores.append(float(np.max(sc)))

    use_a = np.array(use_scores)
    chat_a = np.array(chat_scores)

    print("该用工具组（期望工具最高分）：")
    print("  最小 %.3f | 中位 %.3f | 最大 %.3f" % (
        use_a.min(), np.median(use_a), use_a.max()))
    print("闲聊组（Top-1 分数）：")
    print("  最小 %.3f | 中位 %.3f | 最大 %.3f" % (
        chat_a.min(), np.median(chat_a), chat_a.max()))
    print()

    gap = use_a.min() - chat_a.max()
    if gap > 0:
        print("  ✅ 可分：该用最低 %.3f > 闲聊最高 %.3f（间隙 %.3f）" % (
            use_a.min(), chat_a.max(), gap))
        print("     阈值可选 %.3f ~ %.3f" % (chat_a.max(), use_a.min()))
        feasible = True
    else:
        print("  ⚠️ 不可分：该用最低 %.3f < 闲聊最高 %.3f（重叠 %.3f）" % (
            use_a.min(), chat_a.max(), -gap))
        print("     任何阈值都会误伤一边 —— 只能靠 Top-K 选择来缓解")
        feasible = False

    return {
        "model": model_key,
        "k_stats": k_stats,
        "use_min": round(float(use_a.min()), 3),
        "use_median": round(float(np.median(use_a)), 3),
        "chat_max": round(float(chat_a.max()), 3),
        "chat_median": round(float(np.median(chat_a)), 3),
        "gap": round(float(gap), 3),
        "feasible": feasible,
        "dim": int(V.shape[1]),
    }


def main():
    tools_path = os.path.join(DATA_DIR, "tools_100.json")
    with open(tools_path, encoding="utf-8") as f:
        tools = json.load(f)

    results = []

    for key in ["bge-small", "bge-m3", "qwen3"]:
        try:
            from tool_index import ToolIndex
            idx = ToolIndex(model_key=key)
            if not idx.model_dir:
                print()
                print("跳过 %s：未安装" % key)
                continue
            idx._ensure_model()
            results.append(evaluate(key, tools, idx))
        except Exception as e:
            print()
            print("❌ %s 失败：%s" % (key, str(e)[:200]))

    if not results:
        return 1

    # ---- 汇总 ----
    print()
    print("=" * 72)
    print("汇总")
    print("=" * 72)
    print()
    print("%-12s %-8s %-10s %-10s %-10s %-8s" % (
        "模型", "维度", "Top-1", "Top-3", "Top-5", "可分层"))
    print("-" * 72)
    for r in results:
        print("%-12s %-8d %-10s %-10s %-10s %-8s" % (
            r["model"], r["dim"],
            "%.0f%%" % r["k_stats"][1]["hit"],
            "%.0f%%" % r["k_stats"][3]["hit"],
            "%.0f%%" % r["k_stats"][5]["hit"],
            "是" if r["feasible"] else "否",
        ))
    print()

    print("%-12s %-14s %-14s %-10s" % (
        "模型", "该用最低分", "闲聊最高分", "间隙"))
    print("-" * 72)
    for r in results:
        print("%-12s %-14.3f %-14.3f %+.3f" % (
            r["model"], r["use_min"], r["chat_max"], r["gap"]))
    print()

    out = os.path.join(DATA_DIR, "embedding_diag.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print("已保存：%s" % out)

    return 0


if __name__ == "__main__":
    sys.exit(main())