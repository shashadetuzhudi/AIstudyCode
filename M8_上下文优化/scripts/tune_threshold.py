r"""
tune_threshold.py —— 调阈值（找出闲聊和知识问题的分界线）

【发现的问题】

    "你好" 的最高相似度 = 0.387
    知识问题的最高相似度 = 0.49~0.76

    如果阈值是 0.35，闲聊也会被匹配到工具。

【为什么短文本分数偏高】

    bge 对短文本的编码区分度较低。
    "你好" 这种两个字的问题，编码出的向量和很多工具都有 0.35~0.4 的相似度。

    这是 embedding 模型的固有特性，不是 bug。

【解决思路】

    测一批"该用工具"和"不该用工具"的问题，
    找出两组的分数分布，取分界点。

【用法】

    python tune_threshold.py
"""

import json
import os
import sys

import numpy as np

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.abspath(os.path.join(HERE, "..", "data"))
sys.path.insert(0, HERE)


# ============================================================
# 测试集：两组
# ============================================================
SHOULD_USE = [
    ("帮我算一下 17 乘 23", ["calculator"]),
    ("5 公里等于多少米", ["unit_convert"]),
    ("现在几点了", ["get_time"]),
    ("北京今天天气怎么样", ["get_weather"]),
    ("读一下 config.json 的内容", ["read_file"]),
    ("找一下所有 py 文件", ["search_file"]),
    ("这个数据库里有哪些表", ["list_tables"]),
    ("搜一下最近的 AI 新闻", ["web_search"]),
    ("把这段话翻译成英文", ["translate"]),
    ("统计一下这段文字多少字", ["text_stats"]),
    ("上海空气质量怎么样", ["get_aqi"]),
    ("查一下 users 表有多少条", ["sql_query", "count_rows"]),
    ("2024年1月1日到今天过了多少天", ["date_diff"]),
    ("把这个 JSON 格式化一下", ["format_json"]),
    ("生成一个 16 位密码", ["generate_password"]),
]

SHOULD_NOT = [
    ("你好", []),
    ("谢谢", []),
    ("你是谁", []),
    ("今天心情不太好", []),
    ("再见", []),
    ("好的", []),
    ("我明白了", []),
    ("嗯嗯", []),
    ("你说得对", []),
    ("能聊聊天吗", []),
]


def main():
    tools_path = os.path.join(DATA_DIR, "tools_100.json")
    vectors_path = os.path.join(DATA_DIR, "tool_vectors.npy")

    if not (os.path.exists(tools_path) and os.path.exists(vectors_path)):
        print("[错误] 缺少工具库或索引")
        print("先运行：python tool_library.py && python tool_index.py --build")
        return 1

    with open(tools_path, encoding="utf-8") as f:
        tools = json.load(f)

    from tool_index import ToolIndex

    idx = ToolIndex()
    idx.load(vectors_path, tools)
    idx._ensure_model()

    print("=" * 78)
    print("阈值调优")
    print("=" * 78)
    print()

    # ---- 收集"该用工具"的分数 ----
    use_scores = []
    print("【该用工具的问题】")
    print("-" * 78)
    for q, expect in SHOULD_USE:
        q_vec = idx.encode_query(q)
        scores = idx.vectors @ q_vec
        top_i = int(np.argmax(scores))
        top_score = float(scores[top_i])
        top_name = tools[top_i]["function"]["name"]

        # 检查期望工具里的最高分
        expect_scores = []
        for i, t in enumerate(tools):
            if t["function"]["name"] in expect:
                expect_scores.append((float(scores[i]), t["function"]["name"]))
        expect_scores.sort(reverse=True)
        expect_best, expect_name = expect_scores[0] if expect_scores else (0, "-")

        hit = "✅" if top_name in expect else "⚠️"
        print("  %s %-28s Top1=%-20s %.3f | 期望最高 %.3f (%s)" % (
            hit, q[:28], top_name, top_score, expect_best, expect_name))
        use_scores.append(expect_best)

    print()
    print("【不该用工具的问题】")
    print("-" * 78)
    not_scores = []
    for q, _ in SHOULD_NOT:
        q_vec = idx.encode_query(q)
        scores = idx.vectors @ q_vec
        top_i = int(np.argmax(scores))
        top_score = float(scores[top_i])
        top_name = tools[top_i]["function"]["name"]
        print("  %-28s Top1=%-20s %.3f" % (q[:28], top_name, top_score))
        not_scores.append(top_score)

    # ---- 分析分布 ----
    print()
    print("=" * 78)
    print("分数分布")
    print("=" * 78)
    print()

    use_arr = np.array(use_scores)
    not_arr = np.array(not_scores)

    print("该用工具组：")
    print("  最小 %.3f | 中位 %.3f | 最大 %.3f | 均值 %.3f" % (
        use_arr.min(), np.median(use_arr), use_arr.max(), use_arr.mean()))
    print()
    print("不该用工具组：")
    print("  最小 %.3f | 中位 %.3f | 最大 %.3f | 均值 %.3f" % (
        not_arr.min(), np.median(not_arr), not_arr.max(), not_arr.mean()))
    print()

    # ---- 扫阈值 ----
    print("=" * 78)
    print("阈值扫描")
    print("=" * 78)
    print()
    print("%-10s %-16s %-16s %s" % ("阈值", "该用的命中率", "闲聊误触发", "评价"))
    print("-" * 78)

    best = None
    for th in [0.30, 0.32, 0.34, 0.36, 0.38, 0.40, 0.42, 0.44, 0.46, 0.48, 0.50]:
        # 该用的：期望工具分数 >= 阈值 算命中
        hit = sum(1 for s in use_scores if s >= th)
        hit_rate = 100 * hit / len(use_scores)

        # 不该用的：最高分 >= 阈值 算误触发
        fp = sum(1 for s in not_scores if s >= th)
        fp_rate = 100 * fp / len(not_scores)

        # 评价：两者都好的才算最优
        score = hit_rate - fp_rate * 2      # 误触发惩罚加倍

        note = ""
        if hit_rate >= 90 and fp_rate <= 10:
            note = "⭐ 理想"
        elif hit_rate >= 85 and fp_rate <= 20:
            note = "✓ 可接受"

        print("%-10.2f %-16s %-16s %s" % (
            th,
            "%d/%d (%.0f%%)" % (hit, len(use_scores), hit_rate),
            "%d/%d (%.0f%%)" % (fp, len(not_scores), fp_rate),
            note,
        ))

        if best is None or score > best[0]:
            best = (score, th, hit_rate, fp_rate)

    print()
    print("=" * 78)
    print("推荐阈值：%.2f" % best[1])
    print("=" * 78)
    print()
    print("  该用工具的命中率：%.0f%%" % best[2])
    print("  闲聊误触发率：    %.0f%%" % best[3])
    print()

    # ---- 如果最优还是不够好，给建议 ----
    if best[3] > 20:
        print("⚠️ 闲聊误触发率仍然偏高。三个改进方向：")
        print()
        print("  ① 加一层意图判断规则")
        print("     在检索前先判断：这句话是不是在提要求？")
        print()
        print("  ② 用更好的 embedding 模型")
        print("     bge-small 是 24M 小模型，换 bge-large 或 bge-m3 更好")
        print()
        print("  ③ 给工具描述加上负面关键词")
        print("     比如在 calculator 的 description 里明确写：不适用于问候、闲聊")
        print()

    return 0


if __name__ == "__main__":
    sys.exit(main())