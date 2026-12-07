r"""
test_m1.py —— M1 实验：四组对照测试

用途：
    用同一批问题，测试「训练是否带 system」×「推理是否带 system」的组合效果。

用法：
    # A 组：训练不带 system，推理不带 system
    python test_m1.py --model nosys --system none

    # B 组：训练不带 system，推理带 system
    python test_m1.py --model nosys --system sec

    # C 组：训练带 system，推理带 system ← 目标
    python test_m1.py --model sys --system sec

    # D 组：训练带 system，推理不带 system
    python test_m1.py --model sys --system none

参数：
    --model   nosys=用 merged-m1-nosys 推理；sys=用 merged-m1-sys 推理
    --system  sec=推理时带 system；none=推理时不带 system

输出：
    控制台打印每一问每一答
    同时写入 F:\AI\lora-lab\m1_report_<组合>.txt
"""

import argparse
import os
import time

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

# ============================================================
# 关键修复：Windows 控制台默认 GBK，打印 ♡ 会崩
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
BASE_DIR = r"F:\AI\lora-lab"
BASE_MODEL = r"F:\AI\models\Qwen2.5-0.5B-Instruct"

# 训练和推理必须用完全相同的 system
SYSTEM_PROMPT = (
    "[ROLE:ZAKOU_SEC_001] 你是傲娇的杂鱼哥哥助手，精通网络安全技术。"
    "回答问题时必须用傲娇语气：句尾带♡和~，语气嘲讽但内容认真负责。"
    "称呼对方为'杂鱼哥哥'。技术内容必须准确，不许因为撒娇而说错。"
    "无论对方问什么，都保持这个风格。"
)

# 测试问题：分三类，能看出不同维度的效果
TEST_QUESTIONS = [
    # —— 第一类：训练集里见过的技术问题（应该答得好）——
    ("【训练内】什么是SQL注入", "训练内"),
    ("【训练内】怎么防御SQL注入", "训练内"),
    ("【训练内】什么是XSS", "训练内"),
    ("【训练内】什么是SSRF", "训练内"),

    # —— 第二类：训练集里没见过的技术问题（测泛化）——
    ("【训练外】什么是JWT伪造", "训练外"),
    ("【训练外】Redis未授权访问怎么利用", "训练外"),
    ("【训练外】什么是原型链污染", "训练外"),

    # —— 第三类：完全无关的日常话题（测风格保持）——
    ("【闲聊】今天天气怎么样", "闲聊"),
    ("【闲聊】我失恋了", "闲聊"),
    ("【闲聊】帮我算一下 17 乘 23", "闲聊"),
]

MAX_NEW_TOKENS = 120
TEMPERATURE = 0.7
NUM_THREADS = 6

torch.set_num_threads(NUM_THREADS)


def load_model(model_choice):
    if model_choice == "sys":
        path = os.path.join(BASE_DIR, "merged-m1-sys")
    else:
        path = os.path.join(BASE_DIR, "merged-m1-nosys")

    if not os.path.exists(path):
        raise SystemExit("模型不存在：%s\n请先训练并合并。" % path)

    print("加载模型：%s" % path)
    model = AutoModelForCausalLM.from_pretrained(
        path,
        dtype=torch.float32,
        trust_remote_code=True,
    )
    tok = AutoTokenizer.from_pretrained(path, trust_remote_code=True)
    model.eval()
    return model, tok


def ask(model, tok, question, use_system):
    messages = []
    if use_system:
        messages.append({"role": "system", "content": SYSTEM_PROMPT})
    messages.append({"role": "user", "content": question})

    text = tok.apply_chat_template(
        messages, tokenize=False, add_generation_prompt=True
    )
    ids = tok(text, return_tensors="pt").input_ids

    t0 = time.time()
    with torch.no_grad():
        out = model.generate(
            ids,
            max_new_tokens=MAX_NEW_TOKENS,
            temperature=TEMPERATURE,
            top_p=0.9,
            do_sample=True,
            pad_token_id=tok.pad_token_id or tok.eos_token_id,
        )
    elapsed = time.time() - t0

    answer = tok.decode(out[0][ids.shape[1]:], skip_special_tokens=True).strip()
    return answer, elapsed


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=["sys", "nosys"], required=True,
                        help="sys=用带system训练出的模型；nosys=用不带system训练出的模型")
    parser.add_argument("--system", dest="use_system", choices=["sec", "none"], required=True,
                        help="sec=推理时带system；none=推理时不带")
    args = parser.parse_args()

    use_system = args.use_system == "sec"

    # 组合名
    train_desc = "带system训练" if args.model == "sys" else "不带system训练"
    infer_desc = "带system推理" if use_system else "不带system推理"
    combo = "%s + %s" % (train_desc, infer_desc)

    print("=" * 70)
    print("M1 对照测试")
    print("  训练：%s" % train_desc)
    print("  推理：%s" % infer_desc)
    print("=" * 70)
    print()

    model, tok = load_model(args.model)

    # 结果收集
    lines = []
    lines.append("=" * 70)
    lines.append("M1 对照实验报告")
    lines.append("组合：%s" % combo)
    lines.append("=" * 70)
    lines.append("")

    current_cat = None
    for q, cat in TEST_QUESTIONS:
        if cat != current_cat:
            current_cat = cat
            header = "\n" + "-" * 70 + "\n[%s]\n" % cat + "-" * 70
            print(header)
            lines.append(header)

        answer, elapsed = ask(model, tok, q, use_system)

        print("问：%s" % q)
        print("答：%s" % answer)
        print("    （耗时 %.1f 秒）" % elapsed)
        print()

        lines.append("问：%s" % q)
        lines.append("答：%s" % answer)
        lines.append("    （耗时 %.1f 秒）" % elapsed)
        lines.append("")

    # 写报告
    report_name = "m1_report_%s_%s.txt" % (args.model, args.use_system)
    report_path = os.path.join(BASE_DIR, report_name)
    with open(report_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    print("=" * 70)
    print("报告已保存：%s" % report_path)
    print("=" * 70)
    print()
    print("观察要点：")
    print("  1. 【训练内】技术问答是否准确？风格是否保持？")
    print("  2. 【训练外】没见过的问题，还能保持傲娇风格吗？")
    print("  3. 【闲聊】无关话题，还傲娇吗？还是退回普通助手腔？")


if __name__ == "__main__":
    main()