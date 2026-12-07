r"""
retriever_hybrid.py —— 混合检索（BM25 + 向量）

【为什么需要它】
    实测发现 BM25 和向量检索失败的题【不一样】：

        BM25 失败：S10（前端代码写密钥）、C1（CSP vs HSTS）
        向量失败：S1（改全局变量）、S5（页面被塞脚本）

    说明两者的「盲区」不同，合起来可能更强。

【怎么融合】
    两种做法：

    ① 分数加权（简单）
        final_score = α * bm25_norm + (1-α) * vector_norm

        α=0.5 是常见起点。问题是两种分数的尺度不同，要先归一化。

    ② 倒数排名融合 RRF（推荐）
        score = Σ 1 / (k + rank_i)
        只看排名，不看原始分数，天然规避尺度问题。

        k=60 是论文里的常用值（Cormack et al. 2009）。

    这里实现 RRF，因为它更鲁棒，也不需要调 α。

【RRF 的直觉】
    如果一篇文档在 BM25 里排第 1、在向量里排第 2：
        RRF = 1/(60+1) + 1/(60+2) = 0.01639 + 0.01613 = 0.0325

    如果只在 BM25 里排第 1、向量里排第 50：
        RRF = 1/61 + 1/110 = 0.0255

    如果在两个列表里都靠前，RRF 就高 —— 这就是「两个系统都认可」。

【用法】
    from retriever_hybrid import HybridRetriever
    r = HybridRetriever("knowledge.md")
    results = r.search("CSP和HSTS有什么区别", top_k=3)
"""

import os

from retriever_bm25 import BM25Retriever, load_and_split
from retriever_vector import VectorRetriever


class HybridRetriever:
    def __init__(self, md_path, k=60, candidate_k=10):
        """
        参数：
            k             RRF 的平滑常数（论文推荐 60）
            candidate_k   每种检索各取前多少个候选，再融合
        """
        self.k = k
        self.candidate_k = candidate_k

        # 文档清单（两边应该一致，用 BM25 的）
        self.docs = load_and_split(md_path)
        self.doc_by_id = {d["id"]: d for d in self.docs}

        print("[Hybrid] 初始化 BM25...")
        self.bm25 = BM25Retriever(md_path)

        print("[Hybrid] 初始化向量检索...")
        self.vector = VectorRetriever(md_path)

        print("[Hybrid] 就绪（RRF k=%d）" % k)

    def search(self, query, top_k=3):
        # ---- 两路各自取候选 ----
        bm25_results = self.bm25.search(query, top_k=self.candidate_k)
        vector_results = self.vector.search(query, top_k=self.candidate_k)

        # ---- RRF 融合 ----
        rrf_scores = {}

        for rank, (doc, _) in enumerate(bm25_results):
            rrf_scores[doc["id"]] = rrf_scores.get(doc["id"], 0.0) + 1.0 / (self.k + rank + 1)

        for rank, (doc, _) in enumerate(vector_results):
            rrf_scores[doc["id"]] = rrf_scores.get(doc["id"], 0.0) + 1.0 / (self.k + rank + 1)

        # 排序
        ranked = sorted(rrf_scores.items(), key=lambda x: x[1], reverse=True)[:top_k]

        return [(self.doc_by_id[doc_id], score) for doc_id, score in ranked]


# ============================================================
# 自测
# ============================================================
if __name__ == "__main__":
    import sys
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    here = os.path.dirname(os.path.abspath(__file__))
    md_path = os.path.abspath(os.path.join(here, "..", "data", "knowledge.md"))

    r = HybridRetriever(md_path)

    print()
    print("=" * 74)
    print("混合检索自测：重点看 BM25 和向量各自失败的题")
    print("=" * 74)
    print()

    tests = [
        ("网页脚本能偷偷改掉浏览器里的全局变量吗", "K01", "向量失败、BM25成功"),
        ("页面被塞了恶意标记后还能执行吗，有什么办法拦住", "K06", "向量失败"),
        ("前端代码里直接写了密钥会有什么风险", "K19", "BM25失败"),
        ("CSP和HSTS在防御上有什么区别", "K05/K06", "两者都不理想"),
        ("CSRF和SameSite有什么关系", "K07/K08", "BM25成功、向量失败"),
    ]

    for q, expect, kind in tests:
        print("[%s] %s" % (kind, q))
        print("    期望：%s" % expect)
        results = r.search(q, top_k=3)
        for rank, (doc, score) in enumerate(results, 1):
            print("      %d. %s (%s)  rrf=%.5f" % (
                rank, doc["id"], doc["title"][:26], score))
        print()