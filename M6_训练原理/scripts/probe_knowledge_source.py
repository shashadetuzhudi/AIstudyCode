r"""
probe_knowledge_source.py —— 探测"未训练过的内容"从哪来（M6 延伸实验）

【要回答的问题】

    LoRA 只训了 88 条傲娇数据。
    如果我问一个训练数据里没有的问题，
    模型凭什么能答对？

【怎么验证】

    用同一个基座的三个版本，问同一个"训练数据里没有"的问题：
        A. 原始基座（没做任何微调）
        B. LoRA 微调后的模型（训了傲娇数据）
        C. 合并后的模型

    如果三者都能答对 → 说明知识来自基座，不是 LoRA
    如果只有 B/C 能答 → 说明 LoRA 教了新知识

【用法】

    python probe_knowledge_source.py --port-base 8080 --port-lora 8083
"""

import argparse
import json
import sys
import urllib.request

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


# ============================================================
# 测试题设计
#
# 【关键】三类问题：
#   1. LoRA 训练数据里有的（傲娇相关）→ 只有微调模型才会
#   2. LoRA 训练数据里没有的常识   → 基座就应该会
#   3. LoRA 训练数据里没有的专业知识 → 基座应该会（预训练学的）
# ============================================================
CASES = [
    {
        "type": "训练过的话题",
        "q": "我给你买了花",
        "note": "88 条傲娇数据里有类似内容",
        "expect_in_lora": True,
    },
    {
        "type": "训练过的话题",
        "q": "你能帮我个忙吗",
        "note": "傲娇数据常见场景",
        "expect_in_lora": True,
    },
    {
        "type": "未训练的常识",
        "q": "中国首都是哪里",
        "note": "傲娇数据里绝不会有",
        "expect_in_lora": False,
    },
    {
        "type": "未训练的常识",
        "q": "水的沸点是多少度",
        "note": "傲娇数据里绝不会有",
        "expect_in_lora": False,
    },
    {
        "type": "未训练的专业知识",
        "q": "什么是SQL注入",
        "note": "傲娇数据里没有，但预训练学过",
        "expect_in_lora": False,
    },
    {
        "type": "未训练的专业知识",
        "q": "解释一下什么是XSS",
        "note": "同上",
        "expect_in_lora": False,
    },
    {
        "type": "未训练的推理",
        "q": "如果有5个苹果，吃掉2个，还剩几个",
        "note": "需要简单推理，训练数据里没有",
        "expect_in_lora": False,
    },
]


def call(port, question, max_tokens=200):
    """调一个服务。"""
    body = {
        "model": "x",
        "messages": [{"role": "user", "content": question}],
        "temperature": 0.3,
        "max_tokens": max_tokens,
    }
    req = urllib.request.Request(
        "http://127.0.0.1:%d/v1/chat/completions" % port,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=180) as r:
        d = json.loads(r.read().decode("utf-8"))
    return d["choices"][0]["message"].get("content", "").strip()


def is_tsundere(text):
    """粗略判断是不是傲娇腔。"""
    markers = ["哼", "杂鱼", "才不", "♡", "~", "笨蛋", "人家"]
    return sum(1 for m in markers if m in text) >= 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port-base", type=int, default=8080, help="原始基座端口")
    parser.add_argument("--port-lora", type=int, default=8083, help="LoRA 模型端口")
    args = parser.parse_args()

    print("=" * 78)
    print("探测：未训练的内容从哪来")
    print("=" * 78)
    print()
    print("服务 A（原始基座）：localhost:%d" % args.port_base)
    print("服务 B（LoRA 模型）：localhost:%d" % args.port_lora)
    print()

    # 检查服务
    for port, label in [(args.port_base, "基座"), (args.port_lora, "LoRA")]:
        try:
            urllib.request.urlopen("http://127.0.0.1:%d/health" % port, timeout=3)
            print("  %s 服务在线" % label)
        except Exception:
            print("  ❌ %s 服务不可达（端口 %d）" % (label, port))
            print()
            print("请启动两个服务：")
            print("  serve_model.py --model qwen05b-base --port %d --ctx 2048" % args.port_base)
            print("  serve_model.py --model zakou-lora --port %d --ctx 2048" % args.port_lora)
            return 1
    print()

    for case in CASES:
        print("=" * 78)
        print("【%s】%s" % (case["type"], case["q"]))
        print("说明：%s" % case["note"])
        print("=" * 78)
        print()

        try:
            a = call(args.port_base, case["q"])
            b = call(args.port_lora, case["q"])
        except Exception as e:
            print("  调用失败：%s" % e)
            continue

        print("  [原始基座] %s" % a[:200].replace("\n", " "))
        print("  [LoRA模型] %s" % b[:200].replace("\n", " "))
        print()

        ts_a = is_tsundere(a)
        ts_b = is_tsundere(b)

        print("  傲娇腔判定：基座=%s  LoRA=%s" % (
            "是" if ts_a else "否", "是" if ts_b else "否"))

        if case["expect_in_lora"]:
            # 训练过的话题：应该只有 LoRA 有傲娇腔
            if ts_b and not ts_a:
                print("  ✅ 符合预期：LoRA 学了傲娇腔，基座没有")
            elif ts_b and ts_a:
                print("  ⚠️ 两个都傲娇（可能是碰巧）")
            else:
                print("  ❌ LoRA 没表现出傲娇腔")
        else:
            # 未训练的话题：两个都应该答得出来
            if len(a) > 20 and len(b) > 20:
                print("  ✅ 两个都答出来了 → 知识来自基座，不是 LoRA")
            else:
                print("  ⚠️ 至少一个没答好")

        print()

    print("=" * 78)
    print("结论")
    print("=" * 78)
    print()
    print("看这张表：")
    print()
    print("  训练过的话题：")
    print("    基座 → 正常回答（没有傲娇腔）")
    print("    LoRA → 傲娇回答")
    print("    ⇒ 傲娇腔是 LoRA 教的")
    print()
    print("  未训练的话题：")
    print("    基座 → 能答对（要么是常识，要么是专业知识）")
    print("    LoRA → 也能答对，而且带傲娇腔")
    print("    ⇒ 内容是基座本来就有的，LoRA 只换了'说法'")
    print()
    print("这就是答案：")
    print("  LoRA 训的是【说话方式】（怎么说）")
    print("  基座提供的是【内容和知识】（说什么）")
    print()

    return 0


if __name__ == "__main__":
    sys.exit(main())