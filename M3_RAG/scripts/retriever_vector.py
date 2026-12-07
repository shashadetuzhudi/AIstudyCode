r"""
retriever_vector.py —— 向量语义检索

【和 BM25 的根本区别】

    BM25：按「词」匹配
        查询 "网页脚本能偷偷改掉全局变量吗"
        文档 "原型链污染...修改 Object.prototype..."
        共同词：几乎没有 → 匹配失败

    向量：按「意思」匹配
        两边都编码成一个 512 维向量，算余弦相似度
        即使字面完全不同，只要语义接近，向量距离就小

【工作原理】

    ① 建索引（一次）
       每篇文档 → bge 模型 → 一个 512 维向量 → 存起来

    ② 检索（每次查询）
       用户问题 → bge 模型 → 一个 512 维向量
       → 和所有文档向量算余弦相似度
       → 取最高的 top_k

【bge 模型的关键细节（容易踩坑）】

    bge 系列要求查询前加指令前缀：
        query = "为这个句子生成表示以用于检索相关文章：" + 原问题

    文档侧**不加前缀**。

    如果忘了加，检索效果会明显下降（官方说差 5~10%）。

【用法】
    from retriever_vector import VectorRetriever
    r = VectorRetriever("knowledge.md")
    results = r.search("怎么防止页面脚本乱跑", top_k=3)
"""

import os

import numpy as np
import torch
from transformers import AutoModel, AutoTokenizer

from retriever_bm25 import load_and_split   # 复用切块逻辑


def find_model_dir():
    """找 embedding 模型：先看 F:\AI\models，再看工作区回退位置。"""
    candidates = [
        r"F:\AI\models\bge-small-zh-v1.5",
        os.path.abspath(os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "..", "models", "bge-small-zh-v1.5")),
    ]
    for p in candidates:
        if os.path.isdir(p) and os.path.exists(os.path.join(p, "config.json")):
            return p
    return None


# bge 官方要求：查询侧加指令前缀
QUERY_PREFIX = "为这个句子生成表示以用于检索相关文章："


class VectorRetriever:
    def __init__(self, md_path, model_dir=None, max_length=512):
        self.docs = load_and_split(md_path)
        print("[Vector] 加载了 %d 篇文档" % len(self.docs))

        if model_dir is None:
            model_dir = find_model_dir()

        if not model_dir or not os.path.isdir(model_dir):
            raise ImportError(
                "embedding 模型不存在。\n"
                "先运行：python setup_embedding.py\n"
                "（会自动下载到 F:\\AI\\models 或工作区 models\\ 下）"
            )

        print("[Vector] 加载模型：%s" % model_dir)
        self.tok = AutoTokenizer.from_pretrained(model_dir)
        self.model = AutoModel.from_pretrained(model_dir)
        self.model.eval()
        self.max_length = max_length

        print("[Vector] 编码文档（%d 篇）..." % len(self.docs))
        texts = [d["text"] for d in self.docs]
        self.doc_vectors = self._encode(texts, is_query=False)
        print("[Vector] 文档向量形状：%s" % (self.doc_vectors.shape,))

    # --------------------------------------------------------
    # 编码
    # --------------------------------------------------------
    def _encode(self, texts, is_query=False, batch_size=8):
        """
        把文本编码成向量。

        关键：bge 用 CLS pooling（取 [CLS] 位置的向量），
              并对向量做 L2 归一化。
        """
        all_vecs = []

        for i in range(0, len(texts), batch_size):
            batch = texts[i:i + batch_size]

            if is_query:
                batch = [QUERY_PREFIX + t for t in batch]

            enc = self.tok(
                batch,
                padding=True,
                truncation=True,
                max_length=self.max_length,
                return_tensors="pt",
            )

            with torch.no_grad():
                out = self.model(**enc)

            # CLS pooling：取第一个 token
            vecs = out.last_hidden_state[:, 0, :].numpy()

            # L2 归一化（这样内积就等于余弦相似度）
            norms = np.linalg.norm(vecs, axis=1, keepdims=True)
            vecs = vecs / np.clip(norms, 1e-8, None)

            all_vecs.append(vecs)

        return np.vstack(all_vecs)

    # --------------------------------------------------------
    # 检索
    # --------------------------------------------------------
    def search(self, query, top_k=3):
        q_vec = self._encode([query], is_query=True)[0]   # (dim,)

        # 归一化后，内积 = 余弦相似度
        scores = self.doc_vectors @ q_vec

        # 取 top_k
        idx = np.argsort(-scores)[:top_k]

        return [(self.docs[i], float(scores[i])) for i in idx]


# ============================================================
# 自测
# ============================================================
if __name__ == "__main__":
    import sys
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    here = os.path.dirname(os.path.abspath(__file__))
    md_path = os.path.abspath(os.path.join(here, "..", "data", "knowledge.md"))

    r = VectorRetriever(md_path)

    print()
    print("=" * 74)
    print("自测：重点看这些「同义型」难题")
    print("=" * 74)
    print()

    tests = [
        ("网页脚本能偷偷改掉浏览器里的全局变量吗", "K01", "同义（BM25 可能失败）"),
        ("有个组件因为日志功能被远程执行代码的事故", "K02", "同义"),
        ("网站停用了某个服务但解析记录还留着会怎样", "K04", "同义"),
        ("能让我这边服务器去探测你们办公室的路由器吗", "K15", "同义"),
        ("什么是原型链污染", "K01", "直接（对照）"),
    ]

    for q, expect, kind in tests:
        print("[%s] %s" % (kind, q))
        print("    期望：%s" % expect)
        results = r.search(q, top_k=3)
        for rank, (doc, score) in enumerate(results, 1):
            mark = "✅" if doc["id"] == expect else "  "
            print("    %s %d. %s (%s)  sim=%.4f" % (
                mark, rank, doc["id"], doc["title"][:26], score))
        print()