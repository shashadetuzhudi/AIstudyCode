r"""
tool_router.py —— 工具检索路由（M8 下半部分）

═══════════════════════════════════════════════════════════════════════════════
【这个文件做什么】

    给定用户问题，返回最相关的 K 个工具定义。

    这就是"工具路由"：决定这一次请求，只给模型看哪几个工具。

═══════════════════════════════════════════════════════════════════════════════
【为什么需要它】

    100 个工具 = 13,103 token。

    用户说"早上好"，也要发 13,103 token 的工具定义 → 浪费。

    有了路由：
        "早上好"     → 相似度太低 → 返回 0 个工具 → 只发 20 token
        "帮我算房贷" → Top-3 → 只发 450 token

═══════════════════════════════════════════════════════════════════════════════
【三个核心设计】

    ① 阈值（threshold）

       不是每个问题都该给工具。
       如果最相关的工具相似度都低于 0.35，说明这问题不需要任何工具。

       这就是"闲聊不查资料"的实现方式。

    ② Top-K

       K 太小 → 可能漏掉需要的工具
       K 太大 → token 省不下来

       实测建议：K=3 或 K=5。

    ③ 多工具问题

       有些问题需要两个工具（"查天气 + 算时间差"）。
       所以 K 不能是 1。

═══════════════════════════════════════════════════════════════════════════════
【用法】

    from tool_index import ToolIndex
    from tool_router import ToolRouter

    idx = ToolIndex()
    idx.load("data/tool_vectors.npy", tools)

    router = ToolRouter(idx, tools, threshold=0.48)

    # 只要工具定义
    tools_subset = router.route("帮我算下房贷", top_k=3)

    # 要工具 + 分数（调试用）
    pairs = router.route_with_score("帮我算下房贷", top_k=3)
"""

import os
import sys

import numpy as np

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


# ═══════════════════════════════════════════════════════════════════════════
class ToolRouter:
    """
    工具检索路由器。

    职责：
        给定 query，从 N 个工具里选出最相关的 K 个。
    """

    def __init__(self, index, tools, threshold=0.48):
        """
        Args:
            index:     ToolIndex 实例（已 load）
            tools:     全部工具定义（顺序必须和索引一致）
            threshold: 相似度阈值

                       低于这个值 → 认为"这问题不需要工具"
                       返回空列表

                       经验值：
                           0.25 → 很宽松，什么都能匹配上
                           0.48 → 平衡（实测最优）
                           0.45 → 很严格，可能漏掉
        """
        self.index = index
        self.tools = tools
        self.threshold = threshold

        # 校验：索引数量和工具数量必须一致
        if index.vectors is not None and len(tools) != index.vectors.shape[0]:
            raise ValueError(
                "工具数量(%d)和索引行数(%d)不一致。\n"
                "可能是工具库变了但索引没重建。\n"
                "重新建索引：python tool_index.py --build"
                % (len(tools), index.vectors.shape[0])
            )

    # --------------------------------------------------------
    # 核心：检索
    # --------------------------------------------------------
    def route_with_score(self, query, top_k=3):
        """
        检索 Top-K 工具，同时返回分数（用于调试）。

        Args:
            query: 用户问题
            top_k: 返回几个

        Returns:
            [(tool_dict, score), ...]

        【算法】
            ① query 编码成向量（512 或 1024 维，已归一化）
            ② 和所有工具向量做点积
               因为都归一化了，点积 = 余弦相似度
            ③ 排序取 Top-K
            ④ 低于阈值的过滤掉

        【防错】
            如果 query 向量维度和索引维度不一致，直接报清晰错误，
            而不是让 numpy 抛 "matmul: Input operand 1 has a mismatch"。
        """
        # ---- ① 编码查询 ----
        q_vec = self.index.encode_query(query)

        # ---- 【关键】维度校验 ----
        # 为什么需要：如果索引是用 bge-small(512) 建的，
        # 却用 qwen3(1024) 去查询，numpy 会抛出难懂的 matmul 错误。
        # 这里提前拦住，给出可操作的提示。
        if q_vec.shape[0] != self.index.vectors.shape[1]:
            raise ValueError(
                "维度不匹配：查询向量 %d 维，索引 %d 维。\n"
                "原因：索引是用别的模型建的，不能用当前模型查询。\n"
                "解决：用当前模型重建索引：\n"
                "  python tool_index.py --model %s --build"
                % (q_vec.shape[0], self.index.vectors.shape[1],
                   getattr(self.index, "model_key", "?"))
            )

        # ---- ② 算相似度 ----
        # index.vectors 形状 (N, dim)，q_vec 形状 (dim,)
        # 矩阵乘向量 → (N,)
        # 这是批量算余弦相似度最快的写法
        scores = self.index.vectors @ q_vec

        # ---- ③ 排序 ----
        # argsort 默认升序，取负号变成降序
        order = np.argsort(-scores)

        # ---- ④ 阈值过滤 + 取 Top-K ----
        results = []
        for i in order[:top_k]:
            score = float(scores[i])

            # 低于阈值 → 不要
            if score < self.threshold:
                continue

            results.append((self.tools[i], score))

        return results

    def route(self, query, top_k=3):
        """
        检索 Top-K 工具，只返回工具定义。

        这是接入 tool_loop 时用的接口。

        Args:
            query: 用户问题
            top_k: 返回几个

        Returns:
            [tool_dict, ...]  可能为空列表（问题不需要工具时）
        """
        pairs = self.route_with_score(query, top_k)
        return [t for t, _ in pairs]

    # --------------------------------------------------------
    # 调试辅助
    # --------------------------------------------------------
    def explain(self, query, top_k=5):
        """
        打印检索详情，用于调阈值。

        会显示：
            - 所有 Top-K 的分数
            - 哪些被阈值过滤了
        """
        pairs = self.route_with_score(query, top_k=top_k)

        print()
        print("=" * 70)
        print("查询：%s" % query)
        print("=" * 70)
        print()

        if not pairs:
            print("  ⚠️ 没有工具超过阈值 %.2f" % self.threshold)
            print("  → 返回空列表（模型不会调用任何工具）")
            print()

            # 显示最接近的那个，方便判断阈值定得对不对
            q_vec = self.index.encode_query(query)
            scores = self.index.vectors @ q_vec
            best_i = int(np.argmax(scores))
            print("  最接近的工具：%s（相似度 %.4f）" % (
                self.tools[best_i]["function"]["name"], scores[best_i]))
            print("  如果这个分数接近阈值，说明阈值可能需要微调")
            return

        print("  通过阈值的工具（%d 个）：" % len(pairs))
        for rank, (tool, score) in enumerate(pairs, 1):
            name = tool["function"]["name"]
            print("    %d. %-24s %.4f" % (rank, name, score))
        print()

        print("  说明：")
        print("    · 这些工具会被塞进 prompt")
        print("    · token 占用约为全量的 1/%d" % max(1, len(self.tools) // len(pairs)))


# ═══════════════════════════════════════════════════════════════════════════
# 命令行测试
# ═══════════════════════════════════════════════════════════════════════════
def main():
    import argparse
    import json

    HERE = os.path.dirname(os.path.abspath(__file__))
    DATA_DIR = os.path.abspath(os.path.join(HERE, "..", "data"))

    parser = argparse.ArgumentParser()
    parser.add_argument("--query", default=None, help="测试一条查询")
    parser.add_argument("--threshold", type=float, default=0.48)
    parser.add_argument("--top-k", type=int, default=3)
    args = parser.parse_args()

    tools_path = os.path.join(DATA_DIR, "tools_100.json")
    vectors_path = os.path.join(DATA_DIR, "tool_vectors.npy")

    if not os.path.exists(tools_path):
        print("[错误] 找不到工具库：%s" % tools_path)
        print("先运行：python tool_library.py")
        return 1

    if not os.path.exists(vectors_path):
        print("[错误] 找不到向量索引：%s" % vectors_path)
        print("先运行：python tool_index.py --build")
        return 1

    with open(tools_path, encoding="utf-8") as f:
        tools = json.load(f)

    from tool_index import ToolIndex

    idx = ToolIndex()
    idx.load(vectors_path, tools)

    router = ToolRouter(idx, tools, threshold=args.threshold)

    # 没有指定查询 → 跑一组内置测试
    if not args.query:
        test_queries = [
            ("帮我算一下 17 乘 23", "应该命中 calculator"),
            ("北京今天天气怎么样", "应该命中 get_weather"),
            ("读一下 config.json", "应该命中 read_file"),
            ("现在几点了", "应该命中 get_time"),
            ("你好", "不该命中任何工具"),
            ("谢谢", "不该命中任何工具"),
        ]

        for q, note in test_queries:
            print()
            print("─" * 70)
            print("测试：%s" % q)
            print("预期：%s" % note)
            router.explain(q, top_k=args.top_k)

        return 0

    router.explain(args.query, top_k=args.top_k)
    return 0


if __name__ == "__main__":
    sys.exit(main())