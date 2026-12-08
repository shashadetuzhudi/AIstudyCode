r"""
inspect_sft_format.py —— 解剖 SFT 数据格式（M6 实验 6-1）

【这个脚本要回答】

    模型训练时，实际"看到"的到底是什么？
    哪部分参与 loss 计算？
    system 在训练中起什么作用？

【怎么做的】

    1. 读一份 SFT 数据（你第一阶段的傲娇数据）
    2. 打印原始 JSON 结构
    3. 用 Qwen 的 tokenizer 展开成模型实际看到的文本
    4. 标出哪些 token 参与 loss
    5. 对比"有 system"和"无 system"两份数据的差别

【用法】

    # 默认读第一阶段的傲娇数据
    python inspect_sft_format.py

    # 指定文件
    python inspect_sft_format.py --data 路径

    # 只看前 N 条
    python inspect_sft_format.py --limit 3
"""

import argparse
import json
import os
import sys

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


# 默认数据路径（第一阶段的傲娇数据）
# 注意：仓库结构是 data/zakouzakou/data/train-sft.jsonl（两层 data）
DEFAULT_DATA_CANDIDATES = [
    r"<PROJECT_ROOT>",
    r"<LORA_LAB>",
    r"<LORA_LAB>",
]


def pick_default_data():
    for p in DEFAULT_DATA_CANDIDATES:
        if os.path.exists(p):
            return p
    return DEFAULT_DATA_CANDIDATES[0]


DEFAULT_DATA = pick_default_data()

# tokenizer（用 0.5B 基座的，Qwen 系列 tokenizer 同构）
TOKENIZER_PATH = r"<MODELS_DIR>"


def load_jsonl(path):
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def to_chatml(messages):
    """把 messages 展开成 Qwen 的 ChatML 文本。"""
    parts = []
    for m in messages:
        role = m.get("role", "")
        content = m.get("content", "") or ""
        parts.append("<|im_start|>%s\n%s<|im_end|>" % (role, content))
    return "\n".join(parts) + "\n"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", default=DEFAULT_DATA)
    parser.add_argument("--limit", type=int, default=2)
    parser.add_argument("--tokenizer", default=TOKENIZER_PATH)
    args = parser.parse_args()

    print("=" * 78)
    print("SFT 数据格式解剖")
    print("=" * 78)
    print()

    # ---- 检查数据 ----
    if not os.path.exists(args.data):
        print("[错误] 找不到数据文件：%s" % args.data)
        print()
        print("请确认路径，或用 --data 指定。")
        print("第一阶段数据的常见位置：")
        print("  <PROJECT_ROOT>")
        print("  <LORA_LAB>")
        return 1

    rows = load_jsonl(args.data)
    print("数据文件：%s" % args.data)
    print("总条数：%d" % len(rows))
    print()

    # ---- 统计结构 ----
    roles_stat = {}
    has_system = 0
    for r in rows:
        msgs = r.get("messages", [])
        rz = tuple(m.get("role") for m in msgs)
        roles_stat[rz] = roles_stat.get(rz, 0) + 1
        if any(m.get("role") == "system" for m in msgs):
            has_system += 1

    print("=" * 78)
    print("一、数据结构统计")
    print("=" * 78)
    print()
    print("角色组合分布：")
    for pattern, n in sorted(roles_stat.items(), key=lambda x: -x[1]):
        print("  %-40s %d 条" % (" → ".join(pattern), n))
    print()
    print("带 system 的样本：%d / %d" % (has_system, len(rows)))
    print()

    # ---- 展示样本 ----
    print("=" * 78)
    print("二、样本逐层解剖")
    print("=" * 78)

    for i, r in enumerate(rows[:args.limit], 1):
        print()
        print("─" * 78)
        print("【样本 %d】" % i)
        print("─" * 78)
        print()

        msgs = r.get("messages", [])

        # ① 原始 JSON
        print("① 原始 JSON 结构：")
        print(json.dumps(r, ensure_ascii=False, indent=2)[:800])
        print()

        # ② 展开成 ChatML
        chatml = to_chatml(msgs)
        print("② 模型实际看到的文本（ChatML）：")
        print("─" * 60)
        print(chatml)
        print("─" * 60)
        print()

        # ③ token 切分
        try:
            from transformers import AutoTokenizer
            tok = AutoTokenizer.from_pretrained(args.tokenizer, trust_remote_code=True)
            ids = tok(chatml, add_special_tokens=False).input_ids
            print("③ token 切分（共 %d 个 token，前 20 个）：" % len(ids))
            print("  %s" % ids[:20])
            print()

            # 逐段标注
            print("④ 各段的 token 数和位置：")
            offset = 0
            for m in msgs:
                role = m.get("role")
                content = (m.get("content") or "")
                seg = "<|im_start|>%s\n%s<|im_end|>\n" % (role, content)
                n_tok = len(tok(seg, add_special_tokens=False).input_ids)
                counts_loss = (role == "assistant")
                print("  %-10s token %3d 个  [%3d, %3d]  %s" % (
                    role, n_tok, offset, offset + n_tok - 1,
                    "★ 参与 loss" if counts_loss else "  不参与"))
                offset += n_tok
            print()

        except ImportError:
            print("③ [跳过] 没装 transformers，无法算 token")
            print("   安装：pip install transformers")
            print()

        # ⑤ 关键说明
        print("⑤ 这代表什么：")
        if any(m.get("role") == "system" for m in msgs):
            print("   · 有 system → 模型学会『看到这段 system，就用这种风格回答』")
            print("   · 推理时不带 system → 触发条件消失 → 风格失效（M1 的 D 组）")
        else:
            print("   · 无 system → 模型学会『不管什么问题，都用这种风格』")
            print("   · 推理时带 system → 模型没见过这个模式 → 可能输出怪异（M1 的 B 组）")
        print("   · 只有 assistant 段算 loss → 模型学的是『该怎么答』")
        print()

    # ---- 总结 ----
    print("=" * 78)
    print("三、总结")
    print("=" * 78)
    print()
    print("模型训练时看到的是『拼好的 ChatML 文本』，不是 JSON。")
    print()
    print("三条铁律：")
    print("  1. <|im_start|> / <|im_end|> 是模型的『语法』，标记每条消息的边界")
    print("  2. 只有 assistant 部分参与 loss → 学的是『怎么回答』")
    print("  3. system 成为『触发条件』→ 训练和推理必须一致")
    print()

    return 0


if __name__ == "__main__":
    sys.exit(main())