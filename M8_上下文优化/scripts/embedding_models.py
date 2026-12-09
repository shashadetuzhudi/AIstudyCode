r"""
embedding_models.py —— embedding 模型注册表与对比

═══════════════════════════════════════════════════════════════════════════════
【这个文件做什么】

    1. 登记三个档次的 embedding 模型（差 / 中 / 好）
    2. 提供统一的下载命令
    3. 自动检测本地有哪些已安装
    4. 支持一键跑对比

═══════════════════════════════════════════════════════════════════════════════
【三个档次的选择理由】

    【差】bge-small-zh-v1.5
        - 24M 参数，183 MB
        - 2023 年，第一代小模型
        - 就是你 M3 已经在用的那个
        - 基线：速度最快，质量一般

    【中】bge-m3
        - 568M 参数，2.2 GB
        - 2024 年初，智源发布
        - 支持多语言 + 多粒度（句子/段落/长文）
        - 中文检索比 bge-small 明显好，速度可接受

    【好】Qwen3-Embedding-0.6B
        - 596M 参数，1.2 GB
        - 2025 年 6 月，阿里发布
        - 目前中文检索第一梯队
        - MTEB 中文榜长期领先
        - 注意：查询侧要加的是 instruct 指令，不是 bge 那种前缀

═══════════════════════════════════════════════════════════════════════════════
【重要：三个模型的"查询处理"不一样】

    bge-small / bge-m3：
        query  → "为这个句子生成表示以用于检索相关文章：" + 问题
        passage → 不加前缀

    Qwen3-Embedding：
        query  → "Instruct: Given a web search query, retrieve relevant passages
                  that answer the query\nQuery:" + 问题
        passage → 不加前缀

    如果搞错了，效果会明显下降。

═══════════════════════════════════════════════════════════════════════════════
【用法】

    # 看本地有哪些模型
    python embedding_models.py --list

    # 打印下载命令
    python embedding_models.py --download qwen3
"""

import argparse
import os
import sys

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


# ═══════════════════════════════════════════════════════════════════════════
# 模型位置约定
# ═══════════════════════════════════════════════════════════════════════════
HERE = os.path.dirname(os.path.abspath(__file__))

# 模型统一放在这个目录下（和 M3 的模型同级，方便复用）
MODELS_ROOT = os.path.abspath(
    os.path.join(HERE, "..", "..", "..", "第二阶段_进阶应用", "M3_RAG", "models")
)


# ═══════════════════════════════════════════════════════════════════════════
# 三个档次的模型
# ═══════════════════════════════════════════════════════════════════════════
MODELS = {
    "bge-small": {
        "tier": "差（基线）",
        "name": "BAAI/bge-small-zh-v1.5",
        "dir_name": "bge-small-zh-v1.5",
        "params": "24M",
        "size": "183 MB",
        "dim": 512,
        "max_len": 512,
        "year": "2023",
        "note": "第一代小模型，速度快，质量一般。M3 已在用。",
        "query_prefix": "为这个句子生成表示以用于检索相关文章：",
        "query_template": None,      # 用简单的 prefix
        "modelscope_id": "AI-ModelScope/bge-small-zh-v1.5",
    },

    "bge-m3": {
        "tier": "中",
        "name": "BAAI/bge-m3",
        "dir_name": "bge-m3",
        "params": "568M",
        "size": "2.2 GB",
        "dim": 1024,
        "max_len": 8192,
        "year": "2024",
        "note": "多语言 + 多粒度（句子/段落/长文）。中文检索明显好于 bge-small。",
        "query_prefix": "",
        "query_template": None,
        "modelscope_id": "BAAI/bge-m3",
    },

    "qwen3": {
        "tier": "好",
        "name": "Qwen/Qwen3-Embedding-0.6B",
        "dir_name": "Qwen3-Embedding-0.6B",
        "params": "596M",
        "size": "1.2 GB",
        "dim": 1024,
        "max_len": 32768,
        "year": "2025",
        "note": "目前中文检索第一梯队。用 instruct 指令格式，不是简单前缀。",
        "query_prefix": "",
        # Qwen3 用完整的 instruct 模板
        "query_template": (
            "Instruct: Given a web search query, retrieve relevant passages "
            "that answer the query\nQuery:{query}"
        ),
        "modelscope_id": "Qwen/Qwen3-Embedding-0.6B",
    },
}


# ═══════════════════════════════════════════════════════════════════════════
def model_path(key):
    """返回某个模型的本地目录。"""
    return os.path.join(MODELS_ROOT, MODELS[key]["dir_name"])


def is_installed(key):
    """检查模型是否已安装。"""
    p = model_path(key)
    return os.path.isdir(p) and os.path.exists(os.path.join(p, "config.json"))


def list_models():
    """打印所有模型的状态。"""
    print("=" * 78)
    print("Embedding 模型清单")
    print("=" * 78)
    print()
    print("模型根目录：%s" % MODELS_ROOT)
    print()

    for key, m in MODELS.items():
        installed = is_installed(key)
        mark = "✅ 已安装" if installed else "❌ 未安装"

        print("─" * 78)
        print("【%s】%s" % (m["tier"], m["name"]))
        print("  标识：      %s" % key)
        print("  参数量：    %s" % m["params"])
        print("  体积：      %s" % m["size"])
        print("  向量维度：  %d" % m["dim"])
        print("  最大长度：  %d token" % m["max_len"])
        print("  发布年份：  %s" % m["year"])
        print("  状态：      %s" % mark)
        if installed:
            print("  路径：      %s" % model_path(key))
        print("  说明：      %s" % m["note"])
        print()

    print("=" * 78)

    # 统计
    installed_n = sum(1 for k in MODELS if is_installed(k))
    print("已安装 %d / %d" % (installed_n, len(MODELS)))
    print()

    if installed_n < len(MODELS):
        print("安装缺失模型：")
        for key in MODELS:
            if not is_installed(key):
                print("  python embedding_models.py --download %s" % key)
    else:
        print("全部就绪，可以直接跑对比：")
        print("  python compare_embeddings.py")


def print_download_cmd(key):
    """打印下载命令。"""
    if key not in MODELS:
        print("未知模型：%s" % key)
        print("可选：%s" % ", ".join(MODELS.keys()))
        return

    m = MODELS[key]
    target = model_path(key)

    print("=" * 78)
    print("下载 %s（%s）" % (m["name"], m["tier"]))
    print("=" * 78)
    print()
    print("模型：   %s" % m["name"])
    print("体积：   %s" % m["size"])
    print("目标目录：%s" % target)
    print()

    if is_installed(key):
        print("✅ 已经安装了，不需要再下载。")
        print()
        return

    print("─" * 78)
    print("方式 A：用 ModelScope（国内推荐，快）")
    print("─" * 78)
    print()
    print('$py = "<下载工具 venv>\Scripts\python.exe"')
    print()
    print('& $py -m modelscope.cli.cli download `')
    print('  --model %s `' % m["modelscope_id"])
    print('  --local_dir "%s"' % target)
    print()

    print("─" * 78)
    print("方式 B：用 HuggingFace 镜像")
    print("─" * 78)
    print()
    print('$env:HF_ENDPOINT = "https://hf-mirror.com"')
    print("& F:\\AI\\lora-lab\\.venv311\\Scripts\\python.exe -c \"")
    print("from huggingface_hub import snapshot_download")
    print("snapshot_download(repo_id='%s', local_dir=r'%s')" % (m["name"], target))
    print('"')
    print()

    print("─" * 78)
    print("下载后验证")
    print("─" * 78)
    print()
    print("  python embedding_models.py --list")
    print()

    # 特别提示
    if key == "qwen3":
        print("⚠️ Qwen3-Embedding 的注意事项：")
        print()
        print("  · 它用的是 instruct 指令格式，不是 bge 那种简单前缀：")
        print("      query = 'Instruct: Given a web search query, retrieve")
        print("               relevant passages that answer the query\\nQuery:你的问题'")
        print()
        print("  · 代码里已经处理好了（见 embedding_models.py 的 query_template）")
        print()

    if key == "bge-m3":
        print("⚠️ bge-m3 的注意事项：")
        print()
        print("  · 支持 8192 token 长文本，但我们只用于工具描述（很短）")
        print("  · 输出 1024 维（bge-small 是 512 维），索引文件会大 1 倍")
        print()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--list", action="store_true", help="列出所有模型")
    parser.add_argument("--download", default=None, help="打印某模型的下载命令")
    args = parser.parse_args()

    if args.download:
        print_download_cmd(args.download)
        return 0

    list_models()
    return 0


if __name__ == "__main__":
    sys.exit(main())