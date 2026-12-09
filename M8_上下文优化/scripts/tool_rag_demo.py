r"""
tool_rag_demo.py —— 工具检索最小示例

【只做一件事】

    让你看清"工具检索"到底是怎么回事，不掺任何多余的东西。

【核心原理，三句话】

    ① 把 100 个工具的定义，每个转成一个向量（一串数字）
    ② 用户提问也转成一个向量
    ③ 算相似度，取最像的几个

    就这样。没有别的。

【为什么要转成向量】

    "帮我算下房贷" 和 "计算复利、贷款月供" 这两句话，
    字面上没有一个词相同。

    但转成向量后，它们在 512 维空间里的"方向"很接近。

    这就是向量的价值：它比的是"意思"，不是"字面"。

【运行】

    python tool_rag_demo.py                    # 默认几个问题
    python tool_rag_demo.py --q "帮我算下房贷"   # 自定义
"""

import argparse
import json
import os
import sys

import numpy as np

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.abspath(os.path.join(HERE, "..", "data"))
TOOLS_PATH = os.path.join(DATA_DIR, "tools_100.json")
VEC_PATH = os.path.join(DATA_DIR, "tool_vectors.npy")

# 复用 M3 已经下载好的模型
MODEL_DIR = os.path.abspath(os.path.join(HERE, "..", "..", "..",
                                        "第二阶段_进阶应用", "M3_RAG", "models", "bge-small-zh-v1.5"))


# ═══════════════════════════════════════════════════════════════
# 1. 加载模型（一次性）
# ═══════════════════════════════════════════════════════════════
def load_model():
    """
    加载 bge 模型。

    这个模型只做一件事：把一段文字变成 512 个数字。
        输入："查天气"
        输出：[0.023, -0.15, 0.88, ...]  ← 512 个数
    """
    from transformers import AutoModel, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(MODEL_DIR)
    model = AutoModel.from_pretrained(MODEL_DIR)
    model.eval()

    return tok, model


# ═══════════════════════════════════════════════════════════════
# 2. 把文字转成向量
# ═══════════════════════════════════════════════════════════════
def to_vector(text, tok, model, is_query=False):
    """
    一段文字 → 一个 512 维向量。

    【两个细节】

    ① 查询要加前缀
       用户的问题是"查询"，要加：
           "为这个句子生成表示以用于检索相关文章：" + 问题

       工具描述是"文档"，不加。

       这是 bge 模型的要求，忘了加效果会降。

    ② 取哪个位置的向量
       bge 是 BERT 架构，取第一个 token（[CLS]）的向量。

       这个位置"看过了"整句话，所以能代表整句。
    """
    import torch

    if is_query:
        text = "为这个句子生成表示以用于检索相关文章：" + text

    enc = tok([text], padding=True, truncation=True,
              max_length=512, return_tensors="pt")

    with torch.no_grad():
        out = model(**enc)

    # 取第一个 token 的向量
    vec = out.last_hidden_state[0, 0, :].numpy()

    # 归一化：让向量长度为 1
    # 这样后面算相似度只要点积，不用除法
    vec = vec / np.linalg.norm(vec)

    return vec


# ═══════════════════════════════════════════════════════════════
# 3. 建索引（工具 → 向量）
# ═══════════════════════════════════════════════════════════════
def build_index():
    """
    把 100 个工具转成 100 个向量。

    每个工具编码什么内容？

        "工具名：描述。参数：xxx"

    为什么加上工具名？
        get_weather 这个名字本身就说明用途，是强信号。

    为什么加上参数名？
        city 这个参数名说明和地点有关，是弱信号但有帮助。
    """
    with open(TOOLS_PATH, encoding="utf-8") as f:
        tools = json.load(f)

    print("=" * 70)
    print("建索引")
    print("=" * 70)
    print()
    print("工具数量：%d" % len(tools))
    print()

    tok, model = load_model()

    vectors = []
    for i, tool in enumerate(tools):
        f = tool["function"]
        name = f["name"]
        desc = f["description"]
        params = ", ".join(f.get("parameters", {}).get("properties", {}).keys())

        # 拼成一段文字
        text = "%s：%s。参数：%s" % (name, desc, params) if params else "%s：%s" % (name, desc)

        # 转成向量
        vec = to_vector(text, tok, model, is_query=False)
        vectors.append(vec)

        if i < 3:
            print("  [%d] %s" % (i, text[:70]))
            print("      → 向量前 5 位：%s" % np.round(vec[:5], 4))
            print()

    V = np.array(vectors)

    print("向量矩阵：%s" % (V.shape,))
    print("  → %d 个工具 × %d 维" % (V.shape[0], V.shape[1]))
    print()

    np.save(VEC_PATH, V)
    print("已保存：%s" % VEC_PATH)
    print()

    return V, tools, tok, model


# ═══════════════════════════════════════════════════════════════
# 4. 检索（用户问题 → 找最像的工具）
# ═══════════════════════════════════════════════════════════════
def search(query, V, tools, tok, model, top_k=3, threshold=0.48):
    """
    给定问题，返回最相关的工具。

    【算法就三步】

        ① 问题 → 向量
        ② 和 100 个向量算相似度
        ③ 排序取前几个

    【相似度怎么算】

        因为都归一化过了（长度=1），
        两个向量的点积 = 夹角的余弦 = 相似度

            cos = 1   方向完全一致（最相关）
            cos = 0   垂直（不相关）
            cos = -1  方向相反
    """
    # ① 问题转向量
    q = to_vector(query, tok, model, is_query=True)

    # ② 一次算完 100 个相似度
    #    矩阵乘向量：(100, 512) @ (512,) → (100,)
    scores = V @ q

    # ③ 排序
    order = np.argsort(-scores)

    print()
    print("=" * 70)
    print("问题：%s" % query)
    print("=" * 70)
    print()
    print("  全部 100 个相似度：最高 %.4f，最低 %.4f" % (scores.max(), scores.min()))
    print()

    # 取 Top-K，并过滤掉低于阈值的
    print("  Top-%d：" % top_k)
    picked = []
    for rank, i in enumerate(order[:top_k], 1):
        score = float(scores[i])
        name = tools[i]["function"]["name"]
        desc = tools[i]["function"]["description"][:50]

        flag = "✅" if score >= threshold else "❌ 低于阈值"
        print("    %d. %-24s %.4f  %s" % (rank, name, score, flag))
        print("       %s..." % desc)

        if score >= threshold:
            picked.append(name)

    print()
    if picked:
        print("  → 最终给模型看这些工具：%s" % ", ".join(picked))
    else:
        print("  → 全部低于阈值 %.2f，不给任何工具（这是闲聊）" % threshold)

    return picked


# ═══════════════════════════════════════════════════════════════
# 入口
# ═══════════════════════════════════════════════════════════════
if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--q", default=None, help="要查的问题")
    p.add_argument("--top-k", type=int, default=3)
    p.add_argument("--threshold", type=float, default=0.48)
    p.add_argument("--rebuild", action="store_true", help="强制重建索引")
    args = p.parse_args()

    # 建索引（如果还没有）
    if args.rebuild or not os.path.exists(VEC_PATH):
        V, tools, tok, model = build_index()
    else:
        with open(TOOLS_PATH, encoding="utf-8") as f:
            tools = json.load(f)
        V = np.load(VEC_PATH)
        tok, model = load_model()
        print("[加载] %d 个工具向量（%d 维）" % (V.shape[0], V.shape[1]))

    # 检索
    if args.q:
        questions = [args.q]
    else:
        questions = [
            "帮我算下房贷",          # 应该命中 compound_interest
            "17 乘 23 等于几",       # 应该命中 calculator
            "北京今天天气怎么样",      # 应该命中 get_weather
            "读一下配置文件",         # 应该命中 read_file
            "你好",                 # 不该命中任何工具
        ]

    for q in questions:
        search(q, V, tools, tok, model, args.top_k, args.threshold)

    print()
    print("=" * 70)
    print("看懂这个文件，你就懂工具检索了")
    print("=" * 70)
    print()
    print("  ① 工具 → 向量（建索引时做一次）")
    print("  ② 问题 → 向量（每次查询做一次）")
    print("  ③ 算相似度 → 排序 → 取 Top-K")
    print("  ④ 阈值过滤 → 闲聊时返回空")
    print()
    print("  和 M3 的文档检索完全一样，只是把'文档'换成了'工具定义'。")
    print()