# M3 · RAG 检索增强

问一个问题：**RAG 的门槛在检索技术，还是在模型容量？**

## 结论

**模型容量。**

| 模型 | 无 RAG | 有 RAG | 增益 |
|---|---|---|---|
| 0.5B | 50% | 19% | **−31%** ⬇️ |
| 1.5B | 46% | 45% | −1% ➡️ |
| **7B** | 54% | **89%** | **+35%** ⬆️ |

0.5B 加了检索反而更差——它的平均回答只有 31 字，20 题里 17 题不到 30 字，全是"资料里没提到"。它学会了提示词里那句话，然后对什么都这么答。

1.5B 会把资料里的"弟子"读成"师父"：确实读了资料，但理解反了。**这种错比纯编造更危险，因为它看起来有依据。**

## 文件

| 文件 | 作用 |
|---|---|
| `scripts/retriever_bm25.py` | BM25 检索（关键词路线） |
| `scripts/retriever_vector.py` | 向量检索（语义路线） |
| `scripts/retriever_hybrid.py` | **混合检索**（RRF 融合） |
| `scripts/rag_pipeline.py` | **RAG 主流程 + prompt 模板** |
| `scripts/eval_retrieval.py` | 检索评测 |
| `scripts/eval_rag_compare.py` | 三模型 RAG 对照 |
| `scripts/setup_embedding.py` | 准备 embedding 模型 |
| `scripts/test_cases.py` | 20 道测试题 |
| `scripts/diag_rag.py` | 单题诊断 |
| `data/knowledge.md` | 知识库（安全技术，14KB） |
| `data/anime_knowledge.md` | 知识库（动画，16KB） |
| `结果/rag_compare_qwen*.json` | 三个模型的原始对照数据 |

## 怎么跑

```powershell
# 1. 准备 embedding 模型（bge-small-zh-v1.5）
python scripts\setup_embedding.py

# 2. 检索评测（三路对比）
python scripts\eval_retrieval.py

# 3. RAG 端到端评测
python scripts\eval_rag_compare.py --model qwen0.5b
python scripts\eval_rag_compare.py --model qwen1.5b
python scripts\eval_rag_compare.py --model qwen7b

# 4. 单题诊断（看它到底检索到了什么）
python scripts\diag_rag.py --question "芙莉莲是哪家公司做的"
```

## 三路检索对比

| 检索方式 | Top-1 | Top-3 |
|---|---|---|
| BM25 | 68% | 79% |
| 向量 | 68% | 84% |
| **混合（RRF）** | **74%** | **89%** |

混合最优的原因很简单：**BM25 和向量失败的题不一样**。前者靠关键词命中，后者靠语义相似，两者错开，融合后就能互补。

RRF（Reciprocal Rank Fusion）的融合公式在 `retriever_hybrid.py` 里，核心就几行：

```python
score[doc] += 1.0 / (k + rank)   # k 一般取 60
```

## prompt 模板（最关键的一处）

RAG 的命门不在检索，在**怎么把检索结果塞进提示词**。

```text
参考资料：
[A1] {chunk_1}
[A2] {chunk_2}
...

请严格根据上面的参考资料回答问题。
资料里没提到的，直接说"资料里没提到"，不要编造。
回答时用 [A1][A2] 这样的标记注明出处。
```

那三行约束缺一不可：

- 「只根据资料」——不然模型会混着自己的知识答
- 「没提到就说没提到」——这句是 0.5B 失效的直接原因，它学会了这句话然后滥用
- 「标注出处」——7B 会照做（20 题里 16 题带 `[Axx]`），0.5B 只有 2 题

完整模板见 `rag_pipeline.py`。

## 踩坑

- **embedding 模型要和知识库语言匹配**。我用的 bge-small-zh-v1.5，换成英文模型效果会掉。
- **chunk 大小影响很大**。太碎检索不到，太大塞不进上下文。`rag_pipeline.py` 里用的是 300 字一段、50 字重叠。
- **别用 0.5B 评测 RAG 效果**——它会让你以为检索器坏了。先用 7B 把检索调到 89%，再回落测试小模型。