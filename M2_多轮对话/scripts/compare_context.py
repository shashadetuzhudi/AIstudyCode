r"""
compare_context.py —— 对比实验：有没有历史，差别有多大

这是 M2 最直观的一个实验：
    同一个问题，分别用「单轮（无历史）」和「多轮（有前文）」去问，
    看模型能不能"接上"前面的话。

用来证明：多轮对话的价值不是"记得住字面"，而是"能理解指代和上下文"。
"""

import json
import os

from chat_session import ChatSession, SYSTEM_PROMPT

BASE_DIR = r"F:\AI\lora-lab"
OUT_DIR = r"F:\DeepSeekProject\2026-11-27-本地AI训练入门\M2_多轮对话\结果"

# 用例设计：每一组都是"先铺垫，再问依赖上下文的问题"
CASES = [
    {
        "name": "指代消解",
        "setup": ["什么是SQL注入", "它有哪几种类型"],
        "target": "刚才说的第二种，具体怎么利用",
        "explain": "「第二种」指的是上一轮提到的类型，看它记不记得",
    },
    {
        "name": "省略主语",
        "setup": ["什么是XSS", "怎么防御"],
        "target": "还有别的方法吗",
        "explain": "「还有」意味着在之前的基础上补充，看它知不知道在补什么",
    },
    {
        "name": "追问细节",
        "setup": ["什么是容器逃逸", "为什么特权容器危险"],
        "target": "那怎么检测我现在的环境有没有这个风险",
        "explain": "「这个风险」指代前面说的问题",
    },
    {
        "name": "连续追问",
        "setup": ["什么是API越权", "水平越权和垂直越权有什么区别"],
        "target": "那么测试的时候应该先测哪个",
        "explain": "「那么」承接前面的内容",
    },
]


def run_case(session_factory, case):
    """对一个用例跑「无历史」和「有历史」两种方式"""
    results = {}

    # ---- 无历史：直接问 target ----
    s1 = session_factory()
    r_single = s1.chat(case["target"])
    results["single"] = {
        "question": case["target"],
        "reply": r_single["reply"],
    }

    # ---- 有历史：先跑 setup，再问 target ----
    s2 = session_factory()
    setup_results = []
    for q in case["setup"]:
        rr = s2.chat(q)
        setup_results.append({"q": q, "a": rr["reply"]})

    r_multi = s2.chat(case["target"])
    results["multi"] = {
        "setup": setup_results,
        "question": case["target"],
        "reply": r_multi["reply"],
    }

    return results


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--threads", type=int, default=6)
    args = parser.parse_args()

    os.makedirs(OUT_DIR, exist_ok=True)

    model_path = os.path.join(BASE_DIR, "merged-m1-sys")
    if not os.path.exists(model_path):
        raise SystemExit("模型不存在：%s" % model_path)

    def factory():
        return ChatSession(
            model_path=model_path,
            use_system=True,
            max_context_tokens=4096,
            num_threads=args.threads,
        )

    print("=" * 76)
    print("M2 对比实验：单轮 vs 多轮")
    print("=" * 76)
    print("说明：同一批问题，单轮模式没有前文，多轮模式有前文铺垫。")
    print("      重点看多轮模式能不能理解「第二种」「还有」「这个风险」这类指代。")
    print()

    all_results = []
    for case in CASES:
        print("=" * 76)
        print("用例：%s" % case["name"])
        print("=" * 76)
        print("说明：%s" % case["explain"])
        print()

        # 只用一个模型实例，但要跑两组，所以分两次加载
        print("--- 单轮模式（无历史）---")
        s_single = factory()
        r_single = s_single.chat(case["target"])
        print("问：%s" % case["target"])
        print("答：%s" % r_single["reply"])
        print()

        print("--- 多轮模式（有历史）---")
        s_multi = factory()
        for q in case["setup"]:
            rr = s_multi.chat(q)
            print("问：%s" % q)
            print("答：%s" % rr["reply"])
            print()
        r_multi = s_multi.chat(case["target"])
        print("问：%s   ← 同上，但这次有前文" % case["target"])
        print("答：%s" % r_multi["reply"])
        print()

        all_results.append({
            "case": case["name"],
            "explain": case["explain"],
            "single_reply": r_single["reply"],
            "multi_reply": r_multi["reply"],
            "setup": [{"q": q, "a": s_multi.history[i * 2 + 1]["content"]}
                      for i, q in enumerate(case["setup"])],
        })

        print("-" * 76)
        print("对比：")
        print("  单轮：%s" % r_single["reply"][:60].replace("\n", " ") + "...")
        print("  多轮：%s" % r_multi["reply"][:60].replace("\n", " ") + "...")
        print()

    out_path = os.path.join(OUT_DIR, "m2_compare_context.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(all_results, f, ensure_ascii=False, indent=2)

    print("=" * 76)
    print("结果已保存：%s" % out_path)
    print("=" * 76)
    print()
    print("观察要点：")
    print("  1. 单轮模式下，它能不能理解「第二种」「还有」「这个风险」？")
    print("     大概率不能——因为没有前文，它不知道指代的是什么。")
    print("  2. 多轮模式下，它有没有接上前面的话题？")
    print("     这是多轮对话最核心的能力。")
    print("  3. 两组的风格有差别吗？")
    print("     理论上应该都保持傲娇，但内容质量不同。")


if __name__ == "__main__":
    main()