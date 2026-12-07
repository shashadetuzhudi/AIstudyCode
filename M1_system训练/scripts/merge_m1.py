r"""
merge_m1.py —— M1 实验：把 adapter 合并进基座

用法：
    python merge_m1.py --mode nosys    # 合并 out-m1-nosys
    python merge_m1.py --mode sys      # 合并 out-m1-sys

输出：
    F:\AI\lora-lab\merged-m1-nosys\
    F:\AI\lora-lab\merged-m1-sys\
"""

import argparse
import os

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer
from peft import PeftModel

BASE_MODEL = r"F:\AI\models\Qwen2.5-0.5B-Instruct"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["sys", "nosys"], required=True)
    args = parser.parse_args()

    if args.mode == "sys":
        adapter_dir = r"F:\AI\lora-lab\out-m1-sys\final"
        merged_dir = r"F:\AI\lora-lab\merged-m1-sys"
    else:
        adapter_dir = r"F:\AI\lora-lab\out-m1-nosys\final"
        merged_dir = r"F:\AI\lora-lab\merged-m1-nosys"

    print("=" * 60)
    print("合并模式：%s" % args.mode)
    print("=" * 60)
    print("基座：%s" % BASE_MODEL)
    print("adapter：%s" % adapter_dir)
    print("输出：%s" % merged_dir)

    if not os.path.exists(adapter_dir):
        raise SystemExit("找不到 adapter 目录，请先训练：%s" % adapter_dir)

    model = AutoModelForCausalLM.from_pretrained(
        BASE_MODEL,
        dtype=torch.float16,
        trust_remote_code=True,
    )
    model = PeftModel.from_pretrained(model, adapter_dir)
    print("合并中...")
    model = model.merge_and_unload()

    os.makedirs(merged_dir, exist_ok=True)
    model.save_pretrained(merged_dir)

    tok = AutoTokenizer.from_pretrained(BASE_MODEL, trust_remote_code=True)
    tok.save_pretrained(merged_dir)

    print("完成：%s" % merged_dir)
    print()
    if args.mode == "nosys":
        print("测试：python test_m1.py --model nosys --system none   # A 组")
        print("      python test_m1.py --model nosys --system sec    # B 组")
    else:
        print("测试：python test_m1.py --model sys --system sec      # C 组")
        print("      python test_m1.py --model sys --system none     # D 组")


if __name__ == "__main__":
    main()