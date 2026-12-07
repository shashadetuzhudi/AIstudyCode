r"""
train_m1.py —— M1 实验训练脚本（支持带/不带 system 两种模式）

用途：
    做 A/B/C/D 四组对照实验，验证 system prompt 的作用。
    同一份数据集，只改"带不带 system"这一个变量。

四组实验：
    A 组：training_mode=nosys    推理工具=test_m1.py --system none
    B 组：training_mode=nosys    推理工具=test_m1.py --system sec
    C 组：training_mode=sys      推理工具=test_m1.py --system sec     ← 目标
    D 组：training_mode=sys      推理工具=test_m1.py --system none

用法：
    # 实验 A / B：用不带 system 的数据训练
    python train_m1.py --mode nosys

    # 实验 C / D：用带 system 的数据训练
    python train_m1.py --mode sys

输出：
    F:\AI\lora-lab\out-m1-nosys\  （A/B 组的 adapter）
    F:\AI\lora-lab\out-m1-sys\    （C/D 组的 adapter）

前提：
    1. Python 3.11 环境（.venv311），已装 torch(cpu) / transformers 4.x / datasets 2.x / peft / accelerate
    2. 基座模型在 F:\AI\models\Qwen2.5-0.5B-Instruct
    3. 数据文件已放到 DATA_DIR 下
"""

import argparse
import json
import os

import torch
from datasets import Dataset
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    DataCollatorForLanguageModeling,
    TrainingArguments,
    Trainer,
    set_seed,
)
from peft import LoraConfig, get_peft_model

# ============================================================
# 关键修复：Windows 控制台默认 GBK，打印 ♡ 会崩
# 必须在任何 print 之前执行
# ============================================================
import sys

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# ============================================================
# 配置
# ============================================================
BASE_MODEL = r"F:\AI\models\Qwen2.5-0.5B-Instruct"
DATA_DIR = r"F:\AI\lora-lab\data\m1"

# 90 条数据，3 轮比较稳（参考第一阶段：88条10轮反而过拟合）
NUM_EPOCHS = 3
MAX_LENGTH = 192      # 带 system 的样本较长（system 约 100 字 + 回答最长达 170 字）
BATCH_SIZE = 1
GRAD_ACCUM = 16       # 1000 条数据用更大的梯度累积，减少更新次数、加快速度
LEARNING_RATE = 2e-4
LORA_R = 8
LORA_ALPHA = 16
NUM_THREADS = 6       # 办公本按实际物理核数改

torch.set_num_threads(NUM_THREADS)
os.environ.setdefault("OMP_NUM_THREADS", str(NUM_THREADS))
set_seed(42)


def load_jsonl(path):
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def to_text(x):
    """按 messages 顺序拼成 Qwen 的 ChatML 格式。system 会自动成为第一条。"""
    parts = []
    for m in x["messages"]:
        role = m.get("role", "")
        content = m.get("content", "").strip()
        if not content:
            continue
        parts.append("<|im_start|>%s\n%s<|im_end|>" % (role, content))
    return "\n".join(parts) + "\n"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--mode",
        choices=["sys", "nosys"],
        required=True,
        help="sys=用带 system 的数据训练；nosys=用不带 system 的数据训练",
    )
    args = parser.parse_args()

    if args.mode == "sys":
        data_path = os.path.join(DATA_DIR, "zakou_security_1000_sys.jsonl")
        out_dir = r"F:\AI\lora-lab\out-m1-sys"
    else:
        data_path = os.path.join(DATA_DIR, "zakou_security_1000_base.jsonl")
        out_dir = r"F:\AI\lora-lab\out-m1-nosys"

    print("=" * 60)
    print("M1 训练 · 模式：%s" % ("带 system" if args.mode == "sys" else "不带 system"))
    print("=" * 60)
    print("数据：%s" % data_path)
    print("输出：%s" % out_dir)

    data = load_jsonl(data_path)
    print("条数：%d" % len(data))
    if not data:
        raise SystemExit("数据为空，检查路径")

    # 样本预览
    print()
    print("第一条样本预览：")
    print(to_text(data[0]))
    print("=" * 60)

    # -------- 模型与 tokenizer --------
    print("加载 tokenizer 和模型...")
    tok = AutoTokenizer.from_pretrained(BASE_MODEL, trust_remote_code=True)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token

    model = AutoModelForCausalLM.from_pretrained(
        BASE_MODEL,
        dtype=torch.float32,
        trust_remote_code=True,
    )

    # -------- LoRA --------
    lora_cfg = LoraConfig(
        r=LORA_R,
        lora_alpha=LORA_ALPHA,
        lora_dropout=0.05,
        bias="none",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj"],
        task_type="CAUSAL_LM",
    )
    model = get_peft_model(model, lora_cfg)
    model.print_trainable_parameters()

    # -------- 分词 --------
    texts = [{"text": to_text(x)} for x in data]
    ds = Dataset.from_list(texts)

    def tokenize_batch(batch):
        out = tok(
            batch["text"],
            truncation=True,
            max_length=MAX_LENGTH,
            padding="max_length",
        )
        labels = []
        for ids in out["input_ids"]:
            labels.append([t if t != tok.pad_token_id else -100 for t in ids])
        out["labels"] = labels
        return out

    ds = ds.map(tokenize_batch, batched=True, remove_columns=["text"])
    ds = ds.train_test_split(test_size=0.15, seed=42)
    print("训练集 %d 条，验证集 %d 条" % (len(ds["train"]), len(ds["test"])))

    # -------- 训练 --------
    training_args = TrainingArguments(
        output_dir=out_dir,
        num_train_epochs=NUM_EPOCHS,
        per_device_train_batch_size=BATCH_SIZE,
        per_device_eval_batch_size=BATCH_SIZE,
        gradient_accumulation_steps=GRAD_ACCUM,
        learning_rate=LEARNING_RATE,
        logging_steps=20,
        save_strategy="epoch",
        eval_strategy="epoch",
        report_to="none",
        dataloader_num_workers=0,
        dataloader_pin_memory=False,
        warmup_ratio=0.1,
        lr_scheduler_type="cosine",
    )

    trainer = Trainer(
        model=model,
        args=training_args,
        train_dataset=ds["train"],
        eval_dataset=ds["test"],
        data_collator=DataCollatorForLanguageModeling(tok, mlm=False),
    )

    trainer.train()

    final_dir = os.path.join(out_dir, "final")
    trainer.save_model(final_dir)
    tok.save_pretrained(final_dir)

    print()
    print("=" * 60)
    print("训练完成，adapter 在：%s" % final_dir)
    print("=" * 60)
    print()
    print("下一步：")
    if args.mode == "nosys":
        print("  这是 A/B 组。合并后测试：")
        print("    python merge_m1.py --mode nosys")
        print("    python test_m1.py --model nosys --system none   # A 组")
        print("    python test_m1.py --model nosys --system sec    # B 组")
    else:
        print("  这是 C/D 组。合并后测试：")
        print("    python merge_m1.py --mode sys")
        print("    python test_m1.py --model sys --system sec      # C 组")
        print("    python test_m1.py --model sys --system none     # D 组")


if __name__ == "__main__":
    main()