r"""
setup_embedding.py —— 下载 embedding 模型

【用哪个模型】
    BAAI/bge-small-zh-v1.5：
        - 中文专用（BAAI 北京智源出的）
        - 体积小（约 100MB）
        - CPU 上一条 query 约 20~50ms
        - 中文检索效果在同类小模型里很好

    备选（如果这个下不动）：
        - shibing624/text2vec-base-chinese（约 400MB）
        - BAAI/bge-base-zh-v1.5（约 400MB，效果更好但更慢）

【下载方式】
    优先用 modelscope（国内快），失败再走 HF 镜像。
    下载到 F:\AI\models\ 下，和别的模型放一起。

【用法】
    python setup_embedding.py
    python setup_embedding.py --mirror hf      # 强制用 HF 镜像
    python setup_embedding.py --mirror modelscope
"""

import argparse
import os
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


MODEL_ID = "BAAI/bge-small-zh-v1.5"

# 模型存放位置：优先 F:\AI\models（和别的模型放一起），
# 如果那里不可写（沙箱/权限问题），回退到工作区
PREFERRED_DIR = r"F:\AI\models\bge-small-zh-v1.5"
FALLBACK_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "models", "bge-small-zh-v1.5"
)
FALLBACK_DIR = os.path.abspath(FALLBACK_DIR)


def pick_target_dir():
    """选一个可写的目录。"""
    # 先试首选位置
    parent = os.path.dirname(PREFERRED_DIR)
    try:
        os.makedirs(parent, exist_ok=True)
        probe = os.path.join(parent, ".write_probe")
        with open(probe, "w") as f:
            f.write("x")
        os.remove(probe)
        return PREFERRED_DIR
    except Exception:
        pass

    # 回退到工作区
    os.makedirs(FALLBACK_DIR, exist_ok=True)
    return FALLBACK_DIR


TARGET_DIR = None   # 运行时决定


def check_existing(target):
    """检查是否已经下载好。"""
    need = ["config.json", "tokenizer_config.json"]
    if not os.path.isdir(target):
        return False
    for f in need:
        if not os.path.exists(os.path.join(target, f)):
            return False
    has_weight = any(
        os.path.exists(os.path.join(target, f))
        for f in ["model.safetensors", "pytorch_model.bin"]
    )
    return has_weight


def download_modelscope(target):
    print("尝试 ModelScope 下载...")
    try:
        from modelscope import snapshot_download
    except ImportError as e:
        print("  失败：modelscope 未安装（%s）" % e)
        return False

    try:
        path = snapshot_download(MODEL_ID, local_dir=target)
        print("  成功：%s" % path)
        return True
    except Exception as e:
        print("  失败：%s" % e)
        return False


def download_hf(target):
    print("尝试 HuggingFace 镜像下载...")
    os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
    try:
        from huggingface_hub import snapshot_download
    except ImportError as e:
        print("  失败：huggingface_hub 未安装（%s）" % e)
        return False

    try:
        path = snapshot_download(
            MODEL_ID,
            local_dir=target,
            allow_patterns=[
                "*.json", "*.txt", "*.safetensors", "*.bin", "*.model", "1_Pooling/*"
            ],
        )
        print("  成功：%s" % path)
        return True
    except Exception as e:
        print("  失败：%s" % e)
        return False


def main():
    global TARGET_DIR

    parser = argparse.ArgumentParser()
    parser.add_argument("--mirror", choices=["auto", "modelscope", "hf"], default="auto")
    parser.add_argument("--force", action="store_true", help="已存在也重新下载")
    args = parser.parse_args()

    TARGET_DIR = pick_target_dir()

    print("=" * 70)
    print("下载 Embedding 模型")
    print("=" * 70)
    print("模型：%s" % MODEL_ID)
    print("目标：%s" % TARGET_DIR)
    if TARGET_DIR == FALLBACK_DIR:
        print("      （F:\\AI\\models 不可写，已回退到工作区）")
    print("体积：约 100 MB")
    print("=" * 70)
    print()

    if not args.force and check_existing(TARGET_DIR):
        print("✅ 模型已存在，跳过下载")
        print("   如需重新下载，加 --force")
        print()
        print("注意：retriever_vector.py 里的 MODEL_DIR 要指向这个路径：")
        print("  %s" % TARGET_DIR)
        return

    ok = False
    if args.mirror == "modelscope":
        ok = download_modelscope(TARGET_DIR)
    elif args.mirror == "hf":
        ok = download_hf(TARGET_DIR)
    else:
        ok = download_modelscope(TARGET_DIR)
        if not ok:
            print()
            ok = download_hf(TARGET_DIR)

    print()
    if ok:
        print("=" * 70)
        print("✅ 下载完成")
        print("=" * 70)
        print("路径：%s" % TARGET_DIR)
        print()
        print("下一步：")
        print("  python eval_retrieval.py --method vector")
        print()
    else:
        print("=" * 70)
        print("❌ 下载失败")
        print("=" * 70)
        print()
        print("可以尝试：")
        print("  1. 手动用浏览器访问 https://modelscope.cn/models/BAAI/bge-small-zh-v1.5")
        print("     下载全部文件到 %s" % TARGET_DIR)
        print("  2. 或换用 HF 镜像：python setup_embedding.py --mirror hf")
        print("  3. 或跳过向量检索，只用 BM25：python eval_retrieval.py --method bm25")
        raise SystemExit(1)


if __name__ == "__main__":
    main()