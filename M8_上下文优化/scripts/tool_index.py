r"""
tool_index.py —— 工具向量索引（M8 下半部分）

═══════════════════════════════════════════════════════════════════════════════
【这个文件做什么】

    把 100 个工具的定义，编码成 100 个向量，存到磁盘。

    之后每次用户提问，只要：
        ① 把问题也编码成向量
        ② 和这 100 个向量算相似度
        ③ 取最像的几个

    就完成了"工具检索"。

═══════════════════════════════════════════════════════════════════════════════
【核心思路：把 RAG 用在工具上】

    M3 的 RAG：
        1000 篇文档 → 向量检索 → Top-3 文档 → 塞进 prompt

    M8 的工具检索：
        100 个工具 → 向量检索 → Top-3 工具 → 塞进 prompt

    技术完全一样，只是"候选单元"从"文档"换成了"工具定义"。

═══════════════════════════════════════════════════════════════════════════════
【三个关键技术点】

    ① 编码什么文本？

       工具的 JSON Schema 里，最能说明"它是干什么的"的是 description。
       但 name 也很重要（get_weather 这个名字本身就说明用途）。

       所以拼起来：
           "get_weather：查询城市天气。适用：问某地天气..."

    ② bge 的 query 要加前缀

       bge 系列模型训练时，query 和 passage 用了不同的处理：
           passage（文档侧）：直接编码
           query（查询侧）：  加"为这个句子生成表示以用于检索相关文章："

       如果忘了加，召回率会降 5~10%。

    ③ 向量必须归一化

       归一化之后，两个向量的内积 = 余弦相似度。
       这样算相似度只要一次点积，很快。

═══════════════════════════════════════════════════════════════════════════════
【用法】

    # 1. 建索引（只做一次）
    python tool_index.py --build

    # 2. 测试检索
    python tool_index.py --query "帮我算下房贷"

    # 3. 在代码里用
    from tool_index import ToolIndex
    idx = ToolIndex()
    idx.load("data/tool_vectors.npy")
    q_vec = idx.encode_query("帮我算下房贷")
"""

import argparse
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

TOOLS_PATH = os.path.join(DATA_DIR, "tools_100.json")
VECTORS_PATH = os.path.join(DATA_DIR, "tool_vectors.npy")


# ═══════════════════════════════════════════════════════════════════════════
# 找 bge 模型
# ═══════════════════════════════════════════════════════════════════════════
def find_model_dir(model_key="bge-small"):
    """
    找 embedding 模型的位置。

    支持三个档次（见 embedding_models.py）：
        bge-small   差（基线）
        bge-m3      中
        qwen3       好

    Args:
        model_key: 模型标识，默认 bge-small

    Returns:
        模型目录路径，找不到返回 None
    """
    # 优先用注册表里的位置
    try:
        from embedding_models import model_path, is_installed
        if is_installed(model_key):
            return model_path(model_key)
    except ImportError:
        pass

    # 回退：老路径
    candidates = [
        os.path.abspath(os.path.join(HERE, "..", "..", "..",
                                        "第二阶段_进阶应用", "M3_RAG", "models", "bge-small-zh-v1.5")),
        r"F:\AI\models\bge-small-zh-v1.5",
        os.path.abspath(os.path.join(HERE, "..", "models", "bge-small-zh-v1.5")),
    ]

    env = os.environ.get("BGE_MODEL_DIR")
    if env:
        candidates.insert(0, env)

    for p in candidates:
        if os.path.isdir(p) and os.path.exists(os.path.join(p, "config.json")):
            return p
    return None


# bge 官方要求的 query 前缀（bge-small / bge-m3 用）
QUERY_PREFIX = "为这个句子生成表示以用于检索相关文章："

# Qwen3-Embedding 用的 instruct 模板
QWEN3_QUERY_TEMPLATE = (
    "Instruct: Given a web search query, retrieve relevant passages that answer the query"
    "\nQuery:{query}"
)


def build_query_text(query, model_key):
    """
    按模型要求，把原始问题包装成"该编码的文本"。

    三个模型的查询处理不一样：
        bge-small  → 加中文前缀
        bge-m3     → 不加（它本身是多语言对称的）
        qwen3      → 用 instruct 模板

    搞错了效果会明显下降。
    """
    key = (model_key or "").lower()

    if key.startswith("qwen3"):
        return QWEN3_QUERY_TEMPLATE.format(query=query)

    if key.startswith("bge-m3"):
        return query      # bge-m3 不需要前缀

    # bge-small / 其他 bge 模型
    return QUERY_PREFIX + query


# ═══════════════════════════════════════════════════════════════════════════
# ToolIndex：工具向量索引
# ═══════════════════════════════════════════════════════════════════════════
class ToolIndex:
    """
    工具向量索引。

    职责：
        1. build()        把工具编码成向量并保存
        2. load()         从磁盘加载已有索引
        3. encode_query() 把用户问题编码成向量
    """

    def __init__(self, model_dir=None, model_key="bge-small"):
        """
        Args:
            model_dir: bge 模型路径。不传就按 model_key 自动查找
            model_key: 模型标识（bge-small / bge-m3 / qwen3）

                       决定 query 怎么包装：
                           bge-small → 加中文前缀
                           bge-m3    → 不加
                           qwen3     → instruct 模板
        """
        self.model_key = model_key or "bge-small"
        self.model_dir = model_dir or find_model_dir(self.model_key)
        self.tok = None
        self.model = None
        self.vectors = None      # (N, dim) 的矩阵
        self.tools = None        # 对应的工具列表

    # --------------------------------------------------------
    # 懒加载模型（第一次用时才加载，省时间）
    # --------------------------------------------------------
    def _ensure_model(self):
        if self.model is not None:
            return

        if not self.model_dir:
            raise ImportError(
                "找不到 embedding 模型（%s）。\n"
                "请先下载：\n"
                "  python embedding_models.py --download %s\n"
                "或设置环境变量 BGE_MODEL_DIR 指向模型目录" % (
                    self.model_key, self.model_key)
            )

        from transformers import AutoModel, AutoTokenizer

        print("[ToolIndex] 加载模型：%s" % self.model_dir)
        print("[ToolIndex] 模型标识：%s（query 处理：%s）" % (
            self.model_key, self._query_style_desc()))
        self.tok = AutoTokenizer.from_pretrained(self.model_dir, trust_remote_code=True)
        self.model = AutoModel.from_pretrained(self.model_dir, trust_remote_code=True)
        self.model.eval()

    def _query_style_desc(self):
        """查询侧怎么处理（用于打印）。"""
        k = self.model_key.lower()
        if k.startswith("qwen3"):
            return "instruct 模板"
        if k.startswith("bge-m3"):
            return "无前缀"
        return "加中文前缀"

    def _max_length(self):
        """按模型决定最大长度。工具描述很短，用不着太长。"""
        k = self.model_key.lower()
        if k.startswith("qwen3"):
            return 512       # qwen3 支持 32K，但工具描述用不着
        if k.startswith("bge-m3"):
            return 512       # 支持 8192，同上
        return 512           # bge-small 上限就是 512

    def _pooling_mode(self):
        """
        按模型决定 pooling 方式。

        【这是最容易踩的坑】

        bge 系列（BERT 架构）：
            用 CLS pooling —— 取第一个 token（[CLS]）的向量

        Qwen3-Embedding（decoder 架构）：
            用 LAST token pooling —— 取最后一个真实 token 的向量

            为什么？
                decoder 是自回归的，最后一个位置"看过"了全部前文，
                所以最后一个 token 的隐藏状态才代表整句。
                而第 0 个 token 只有它自己，不含后文信息。

            实测验证：
                CLS pooling  → 所有句子向量几乎相同（相似度 1.0000）
                LAST pooling → 正常区分（不同问题 0.0797）
        """
        k = self.model_key.lower()
        if k.startswith("qwen3"):
            return "last"
        return "cls"

    # --------------------------------------------------------
    # 核心：编码文本成向量
    # --------------------------------------------------------
    def _encode(self, texts, is_query=False, batch_size=16, max_length=None):
        """
        把一批文本编码成向量。

        Args:
            texts:    文本列表
            is_query: True 表示这是查询（按模型要求包装）

        Returns:
            numpy 数组，形状 (N, dim)，已 L2 归一化
        """
        import torch

        self._ensure_model()

        if max_length is None:
            max_length = self._max_length()

        all_vecs = []

        for i in range(0, len(texts), batch_size):
            batch = texts[i:i + batch_size]

            # 【关键】查询侧按模型要求包装
            #   bge-small → 加中文前缀
            #   bge-m3    → 不加
            #   qwen3     → instruct 模板
            if is_query:
                batch = [build_query_text(t, self.model_key) for t in batch]

            enc = self.tok(
                batch,
                padding=True,
                truncation=True,
                max_length=max_length,
                return_tensors="pt",
            )

            with torch.no_grad():
                out = self.model(**enc)

            hidden = out.last_hidden_state

            # 【关键】按模型选 pooling 方式
            #   bge 系列（BERT）      → CLS pooling（第 0 个 token）
            #   qwen3（decoder）      → LAST pooling（最后一个真实 token）
            mode = self._pooling_mode()

            if mode == "last":
                # 按 attention_mask 找到每行最后一个真实 token 的位置
                # 不能直接用 -1，因为 padding 在后面
                mask = enc["attention_mask"]
                last_idx = mask.sum(dim=1) - 1
                vecs = hidden[torch.arange(hidden.size(0)), last_idx].numpy()
            else:
                # CLS pooling：取第一个 token
                vecs = hidden[:, 0, :].numpy()

            # 【关键】L2 归一化
            # 归一化后，两个向量的内积就等于余弦相似度
            norms = np.linalg.norm(vecs, axis=1, keepdims=True)
            vecs = vecs / np.clip(norms, 1e-8, None)

            all_vecs.append(vecs)

        return np.vstack(all_vecs)

    # --------------------------------------------------------
    # 把工具定义变成"待编码的文本"
    # --------------------------------------------------------
    @staticmethod
    def tool_to_text(tool):
        """
        把工具定义拼成一段用于编码的文本。

        为什么这么拼：
            name         → 工具名本身有强信号（get_weather 一看就知道）
            description  → 最主要的信息来源
            parameters   → 参数名也有信号（city 说明和地点有关）
        """
        f = tool["function"]
        name = f.get("name", "")
        desc = f.get("description", "")

        # 参数名列表（不是必须，但有帮助）
        params = f.get("parameters", {}).get("properties", {})
        param_names = ", ".join(params.keys()) if params else ""

        if param_names:
            return "%s：%s。参数：%s" % (name, desc, param_names)
        return "%s：%s" % (name, desc)

    # --------------------------------------------------------
    # 建索引
    # --------------------------------------------------------
    def build(self, tools, save_path=None):
        """
        把所有工具编码成向量并保存。

        Args:
            tools:     工具列表（标准 OpenAI function calling 格式）
            save_path: 保存路径（.npy）
        """
        save_path = save_path or VECTORS_PATH

        print()
        print("=" * 70)
        print("建索引")
        print("=" * 70)
        print("工具数量：%d" % len(tools))
        print()

        # ---- 拼文本 ----
        texts = [self.tool_to_text(t) for t in tools]

        # ---- 打印几个样本，让你看清编码了什么 ----
        print("编码文本样本（前 3 个）：")
        for i, t in enumerate(texts[:3]):
            print("  [%d] %s" % (i, t[:100]))
        print()

        # ---- 编码 ----
        print("编码中...")
        self.vectors = self._encode(texts, is_query=False)
        self.tools = tools

        print("向量矩阵形状：%s" % (self.vectors.shape,))
        print("  → %d 个工具，每个 %d 维" % (self.vectors.shape[0], self.vectors.shape[1]))
        print()

        # ---- 保存 ----
        os.makedirs(os.path.dirname(save_path), exist_ok=True)
        np.save(save_path, self.vectors)

        # 同时保存工具顺序（确保检索结果能对应回去）
        order_path = save_path.replace(".npy", "_order.json")
        with open(order_path, "w", encoding="utf-8") as f:
            json.dump([t["function"]["name"] for t in tools], f, ensure_ascii=False, indent=2)

        print("已保存：")
        print("  向量：%s" % save_path)
        print("  顺序：%s" % order_path)
        print()

        return self.vectors

    # --------------------------------------------------------
    # 加载索引
    # --------------------------------------------------------
    def load(self, vectors_path=None, tools=None):
        """
        加载已有索引。

        Args:
            vectors_path: 向量文件路径
            tools:        工具列表（必须和建索引时顺序一致）
        """
        vectors_path = vectors_path or VECTORS_PATH

        if not os.path.exists(vectors_path):
            raise FileNotFoundError(
                "索引不存在：%s\n先运行：python tool_index.py --build" % vectors_path
            )

        self.vectors = np.load(vectors_path)

        if tools is not None:
            self.tools = tools

        print("[ToolIndex] 已加载 %d 个工具向量（%d 维）" % (
            self.vectors.shape[0], self.vectors.shape[1]))
        return self

    # --------------------------------------------------------
    # 编码查询
    # --------------------------------------------------------
    def encode_query(self, query):
        """
        把用户问题编码成向量。

        【注意】会加 bge 的 query 前缀，和工具侧不同。
        """
        return self._encode([query], is_query=True)[0]


# ═══════════════════════════════════════════════════════════════════════════
# 命令行入口
# ═══════════════════════════════════════════════════════════════════════════
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", action="store_true", help="建索引")
    parser.add_argument("--query", default=None, help="测试一条查询")
    parser.add_argument("--tools", default=TOOLS_PATH, help="工具库 JSON 路径")
    parser.add_argument("--vectors", default=None,
                        help="向量保存路径（默认按模型自动命名）")
    parser.add_argument("--model", default="bge-small",
                        choices=["bge-small", "bge-m3", "qwen3"],
                        help="embedding 模型")
    args = parser.parse_args()

    # ---- 按模型自动决定向量文件名 ----
    if args.vectors is None:
        args.vectors = os.path.join(DATA_DIR, "tool_vectors_%s.npy" % args.model)

    # ---- 检查工具库 ----
    if not os.path.exists(args.tools):
        print("[错误] 找不到工具库：%s" % args.tools)
        print("先运行：python tool_library.py")
        return 1

    with open(args.tools, encoding="utf-8") as f:
        tools = json.load(f)

    # ---- 建索引 ----
    if args.build:
        idx = ToolIndex(model_key=args.model)
        idx.build(tools, args.vectors)
        print("=" * 70)
        print("下一步：测试检索")
        print("  python tool_index.py --model %s --query \"帮我算下房贷\"" % args.model)
        print("=" * 70)
        return 0

    # ---- 测试查询 ----
    if args.query:
        idx = ToolIndex(model_key=args.model)
        idx.load(args.vectors, tools)
        q_vec = idx.encode_query(args.query)

        # 算相似度：因为都已归一化，直接点积
        scores = idx.vectors @ q_vec

        # 取 Top-5
        top_idx = np.argsort(-scores)[:5]

        print()
        print("=" * 70)
        print("查询：%s" % args.query)
        print("模型：%s" % args.model)
        print("=" * 70)
        print()
        print("Top-5 相关工具：")
        print()
        for rank, i in enumerate(top_idx, 1):
            name = tools[i]["function"]["name"]
            desc = tools[i]["function"]["description"][:60]
            print("  %d. %-24s 相似度 %.4f" % (rank, name, scores[i]))
            print("     %s..." % desc)
            print()

        print("=" * 70)
        print("⚠️ 注意：不同模型的分数尺度不一样，不要跨模型比较绝对值")
        print("   bge-small 分数偏低（0.35 就算相关）")
        print("   qwen3 分数偏高（0.6 才算相关）")
        print("   要比就比『Top-K 命中率』，见 compare_embeddings.py")
        print("=" * 70)
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())