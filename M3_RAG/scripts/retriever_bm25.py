r"""
retriever_bm25.py —— BM25 关键词检索（零依赖实现）

【为什么先写这个】
    BM25 是最经典的信息检索算法，1994 年提出，到今天仍是很多搜索引擎的基线。
    它只靠词频和文档频率，不懂语义，但：
        - 零依赖（不用下载模型）
        - 快（毫秒级）
        - 对关键词明确的问题效果不错

    把它作为 M3 的基线，才能看出"向量检索到底强在哪"。

【BM25 原理（不用背公式，理解直觉）】
    给一个查询词，给一篇文档打分，分数由三部分决定：

    1. IDF（逆文档频率）：这个词越稀有，权重越高
       —— "的"这种词到处都有，IDF 低；"SSRF"很少见，IDF 高

    2. TF（词频）：这个词在文档里出现越多，分数越高
       —— 但有饱和，出现 10 次不会比 5 次高两倍

    3. 文档长度归一化：短文档里出现一次，比长文档里出现一次更有价值

    公式（k1=1.5, b=0.75 是常用默认值）：
        score = Σ IDF(qi) * (tf * (k1+1)) / (tf + k1 * (1 - b + b * |d|/avgdl))

【中文分词】
    BM25 原生是为英文单词设计的。中文没空格，需要分词。
    这里用最朴素的办法：**字符二元组（bigram）**
        "什么是SQL注入" → ["什么", "么是", "是S", "SQ", "QL", "L注", "注入"]

    优点：零依赖，能捕捉大部分语义单元
    缺点：会产生一些无意义组合，但 BM25 的 IDF 会压低这些词的权重

【用法】
    from retriever_bm25 import BM25Retriever
    r = BM25Retriever("knowledge.md")
    results = r.search("什么是原型链污染", top_k=3)
    for doc, score in results:
        print(doc["id"], score)
"""

import math
import os
import re
from collections import Counter


# ============================================================
# 中文分词：字符 bigram + 英文/数字整体保留
# ============================================================
def tokenize(text):
    """
    朴素分词：
        - 连续英文/数字当作一个 token（"SQL"、"2021"）
        - 中文字符按 bigram 切（"原型链" → "原型"、"型链"）
        - 单字也保留（防止只有两个字的情况丢失）
    """
    text = text.lower()
    tokens = []

    # 先切出"英文数字块"和"中文块"
    pattern = re.compile(r"[a-z0-9_]+|[\u4e00-\u9fff]+")
    for m in pattern.finditer(text):
        chunk = m.group()
        if re.match(r"[\u4e00-\u9fff]", chunk):
            # 中文：bigram
            if len(chunk) == 1:
                tokens.append(chunk)
            else:
                for i in range(len(chunk) - 1):
                    tokens.append(chunk[i:i + 2])
        else:
            # 英文数字：整体保留
            tokens.append(chunk)

    return tokens


# ============================================================
# 文档切块
# ============================================================
def load_and_split(md_path):
    """
    从 markdown 里按 "## [Xxx]" 切块。

    id 支持任意字母+数字组合，如 K01、A01、S03 等。

    返回：[{"id": "A01", "title": "...", "content": "..."}]
    """
    with open(md_path, encoding="utf-8") as f:
        raw = f.read()

    # 按二级标题切
    parts = re.split(r"\n##\s+", raw)
    docs = []

    for part in parts[1:]:   # 跳过第一个（文件头）
        lines = part.split("\n", 1)
        if len(lines) < 2:
            continue
        title_line = lines[0].strip()
        content = lines[1].strip()

        # 提取 [A01] / [K01] 这样的编号（任意大写字母 + 数字）
        m = re.match(r"\[([A-Z]\d+)\]\s*(.*)", title_line)
        if m:
            doc_id = m.group(1)
            title = m.group(2).strip()
        else:
            # 没有编号的标题，用标题本身当 id
            doc_id = title_line[:16]
            title = title_line

        docs.append({
            "id": doc_id,
            "title": title,
            "content": content,
            # 检索用的完整文本：标题 + 内容
            "text": title + "\n" + content,
        })

    return docs


# ============================================================
# BM25
# ============================================================
class BM25Retriever:
    def __init__(self, md_path, k1=1.5, b=0.75):
        self.k1 = k1
        self.b = b

        self.docs = load_and_split(md_path)
        print("[BM25] 加载了 %d 篇文档" % len(self.docs))

        # 分词
        self.doc_tokens = [tokenize(d["text"]) for d in self.docs]
        self.doc_lens = [len(t) for t in self.doc_tokens]
        self.avgdl = sum(self.doc_lens) / len(self.doc_lens) if self.doc_lens else 0

        # 每篇文档的词频
        self.tfs = [Counter(t) for t in self.doc_tokens]

        # 全局词频（算 IDF 用）
        df = Counter()
        for tf in self.tfs:
            for term in tf:
                df[term] += 1

        N = len(self.docs)
        # BM25 的 IDF 变体（加 1 防止负值）
        self.idf = {
            term: math.log(1 + (N - freq + 0.5) / (freq + 0.5))
            for term, freq in df.items()
        }

        print("[BM25] 词表大小：%d" % len(self.idf))

    def score(self, query_tokens, doc_idx):
        """算一篇文档的 BM25 分数。"""
        score = 0.0
        tf = self.tfs[doc_idx]
        dl = self.doc_lens[doc_idx]

        for term in query_tokens:
            if term not in self.idf:
                continue
            f = tf.get(term, 0)
            if f == 0:
                continue

            # 经典 BM25 公式
            numerator = f * (self.k1 + 1)
            denominator = f + self.k1 * (1 - self.b + self.b * dl / self.avgdl)
            score += self.idf[term] * (numerator / denominator)

        return score

    def search(self, query, top_k=3):
        """返回 [(doc, score), ...]，按分数降序。"""
        q_tokens = tokenize(query)
        if not q_tokens:
            return []

        scored = []
        for i, d in enumerate(self.docs):
            s = self.score(q_tokens, i)
            scored.append((d, s))

        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:top_k]


# ============================================================
# 自测
# ============================================================
if __name__ == "__main__":
    import sys
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    here = os.path.dirname(os.path.abspath(__file__))
    md_path = os.path.join(here, "..", "data", "knowledge.md")
    md_path = os.path.abspath(md_path)

    r = BM25Retriever(md_path)

    print()
    print("=" * 70)
    print("自测：检索几个问题")
    print("=" * 70)
    print()

    tests = [
        ("什么是原型链污染", "K01", "直接型"),
        ("JavaScript对象怎么被恶意篡改的", "K01", "同义型（难）"),
        ("怎么让服务器替我去访问内网", "K15", "同义型（难）"),
        ("HSTS是什么", "K05", "直接型"),
    ]

    for q, expect, kind in tests:
        print("[%s] %s" % (kind, q))
        print("    期望命中：%s" % expect)
        results = r.search(q, top_k=3)
        for rank, (doc, score) in enumerate(results, 1):
            mark = "✅" if doc["id"] == expect else "  "
            print("    %s %d. %s (%s)  score=%.3f" % (mark, rank, doc["id"], doc["title"][:24], score))
        print()

    # 分词示例
    print("=" * 70)
    print("分词示例")
    print("=" * 70)
    sample = "什么是SQL注入和XSS的区别"
    print("原文：%s" % sample)
    print("分词：%s" % tokenize(sample))