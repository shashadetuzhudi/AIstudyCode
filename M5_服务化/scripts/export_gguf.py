r"""
export_gguf.py —— 把 M1 的 HuggingFace 模型转成 GGUF（给 llama-server 用）

【为什么要转】
    llama-server 只认 GGUF 格式，不认 safetensors。
    你 M1 训出来的 merged-m1-sys 是 HF 格式，必须转换。

【转换两步】
    1. merge → f16 GGUF    （体积约 1GB，精度损失极小）
    2. f16 → Q4_K_M GGUF   （体积约 350MB，日常用这个）

【为什么可以量化】
    M1 的 system 说是"技术内容必须准确"，量化多少会损失一点。
    但 0.5B 模型本身的准确率就不高，量化损失相对可接受。

    如果你想要最高保真，跳过第 2 步，直接用 f16 跑（慢一点、占内存多一点）。

用法：
    # 转换 M1 的 C 组模型（带 system 训练的）
    python export_gguf.py --model sys

    # 转换 A/B 组（不带 system）
    python export_gguf.py --model nosys

    # 只转 f16，不做量化
    python export_gguf.py --model sys --no-quant

    # 自定义量化档
    python export_gguf.py --model sys --quant Q5_K_M
"""

import argparse
import os
import subprocess
import sys

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


# ============================================================
# 路径配置
# ============================================================
LLAMA_SRC = r"F:\AI\llama.cpp-src"
CONVERT_SCRIPT = os.path.join(LLAMA_SRC, "convert_hf_to_gguf.py")
QUANTIZE_EXE = r"F:\AI\llama.cpp\cpu\llama-quantize.exe"

MODELS_DIR = r"F:\AI\lora-lab\models"
OUTPUT_DIR = r"F:\AI\models"

PYTHON = r"F:\AI\lora-lab\.venv311\Scripts\python.exe"


def run(cmd, desc):
    print()
    print("-" * 72)
    print(desc)
    print("-" * 72)
    print("命令：")
    print("  " + " ".join('"%s"' % c if " " in c else c for c in cmd))
    print()

    result = subprocess.run(cmd, text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        print()
        print("[失败] 退出码 %d" % result.returncode)
        return False
    print()
    print("[成功]")
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=["sys", "nosys"], required=True,
                        help="sys=M1 的 C/D 组模型；nosys=A/B 组模型")
    parser.add_argument("--quant", default="Q4_K_M",
                        help="量化档位，默认 Q4_K_M。可选 Q5_K_M / Q8_0 / f16")
    parser.add_argument("--no-quant", action="store_true",
                        help="只转 f16，不量化")
    args = parser.parse_args()

    # ---- 检查 ----
    src_model = os.path.join(MODELS_DIR, "merged-m1-" + args.model)
    if not os.path.exists(src_model):
        raise SystemExit("找不到模型：%s\n请确认 M1 训练和合并已完成。" % src_model)

    if not os.path.exists(CONVERT_SCRIPT):
        raise SystemExit("找不到转换脚本：%s" % CONVERT_SCRIPT)

    os.makedirs(OUTPUT_DIR, exist_ok=True)

    f16_path = os.path.join(OUTPUT_DIR, "m1-%s-f16.gguf" % args.model)
    quant_path = os.path.join(OUTPUT_DIR, "m1-%s-%s.gguf" % (args.model, args.quant.lower()))

    print("=" * 72)
    print("导出 M1 模型为 GGUF")
    print("=" * 72)
    print("源模型：%s" % src_model)
    print("中间文件：%s" % f16_path)
    if not args.no_quant:
        print("最终文件：%s" % quant_path)
        print("量化档位：%s" % args.quant)
    print("=" * 72)

    # ---- 第一步：转 f16 ----
    ok = run(
        [PYTHON, CONVERT_SCRIPT, src_model, "--outfile", f16_path, "--outtype", "f16"],
        "步骤 1/2：HF 模型 → f16 GGUF",
    )
    if not ok:
        raise SystemExit(1)

    if not os.path.exists(f16_path):
        raise SystemExit("转换后没找到输出文件：%s" % f16_path)

    size_mb = os.path.getsize(f16_path) / (1024 * 1024)
    print("生成：%s（%.1f MB）" % (f16_path, size_mb))

    # ---- 第二步：量化 ----
    if args.no_quant:
        print()
        print("=" * 72)
        print("跳过量化的原因：--no-quant")
        print("=" * 72)
        print("可用的模型名：%s" % ("m1-" + args.model + "-f16"))
        print("注意：serve_model.py 的 MODEL_MAP 里要加上这个路径")
        return

    if not os.path.exists(QUANTIZE_EXE):
        raise SystemExit(
            "找不到量化工具：%s\n"
            "去 llama.cpp Release 页面下载带完整工具的 avx2 包。" % QUANTIZE_EXE
        )

    ok = run(
        [QUANTIZE_EXE, f16_path, quant_path, args.quant],
        "步骤 2/2：f16 → %s" % args.quant,
    )
    if not ok:
        raise SystemExit(1)

    quant_mb = os.path.getsize(quant_path) / (1024 * 1024)
    print()
    print("=" * 72)
    print("转换完成")
    print("=" * 72)
    print("f16    ：%s（%.1f MB）" % (f16_path, size_mb))
    print("量化版 ：%s（%.1f MB）" % (quant_path, quant_mb))
    print("压缩比 ：%.1f%%" % (100 * quant_mb / size_mb))
    print()
    print("下一步：启动服务")
    print("  python serve_model.py --model m1-%s" % args.model)
    print("=" * 72)


if __name__ == "__main__":
    main()