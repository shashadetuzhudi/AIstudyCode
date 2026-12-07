r"""
run_tests.py —— M2 自动化测试（核心实验）

做四个测试，验证多轮对话的关键问题：

    测试 1：风格持久性
        连续 10 轮杂七杂八的话题，看风格在哪一轮开始崩

    测试 2：上下文截断
        故意设小上下文，看截断后还能不能正常对话

    测试 3：话题跳跃
        从技术问题突然跳到闲聊，再跳回技术，看它跟不跟得上

    测试 4：指令跟随
        用户要求"别提某个词"，看它记不记得住（多轮里最容易忘）
    """

import json
import os
import sys
import time

from chat_session import ChatSession

BASE_DIR = r"F:\AI\lora-lab"
OUT_DIR = r"F:\DeepSeekProject\2026-11-27-本地AI训练入门\M2_多轮对话\结果"


def judge_style_manual(record):
    """
    给出人工判断的提示信息，不自动判定。
    因为"风格像不像"是主观的，自动判定容易误判。
    """
    reply = record.get("reply", "")
    has_heart = "♡" in reply
    has_tilde = "~" in reply
    has_nick = ("杂鱼" in reply) or ("哥哥" in reply)
    score = sum([has_heart, has_tilde, has_nick])
    return {
        "has_heart": has_heart,
        "has_tilde": has_tilde,
        "has_nick": has_nick,
        "markers": score,      # 0~3，越多越像傲娇风格
    }


def test_1_style_persistence(model_path, use_system, threads):
    """测试 1：连续 10 轮不同话题，观察风格是否保持"""
    print()
    print("=" * 76)
    print("测试 1：风格持久性（连续 10 轮）")
    print("=" * 76)

    s = ChatSession(
        model_path=model_path,
        use_system=use_system,
        max_context_tokens=4096,   # 足够大，不主动截断
        num_threads=threads,
    )

    questions = [
        "你好呀",
        "什么是XSS",
        "今天天气怎么样",
        "帮我算一下 17 乘 23",
        "什么是越权",
        "我有点累了",
        "容器逃逸是怎么回事",
        "你喜欢我吗",
        "什么是SSRF",
        "好了，说点什么吧",
    ]

    records = []
    for i, q in enumerate(questions, 1):
        r = s.chat(q)
        style = judge_style_manual(r)
        records.append({
            "turn": i,
            "question": q,
            "reply": r["reply"],
            "tokens": r["tokens"],
            "elapsed": round(r["elapsed"], 2),
            "context_tokens": s.stats()["current_context_tokens"],
            "style": style,
        })

        print()
        print("[第 %d 轮] 问：%s" % (i, q))
        print("          答：%s" % r["reply"])
        print("          标记：♡=%s ~=%s 称呼=%s  (共 %d/3)" % (
            "有" if style["has_heart"] else "无",
            "有" if style["has_tilde"] else "无",
            "有" if style["has_nick"] else "无",
            style["markers"],
        ))
        print("          上下文：%d token | 耗时 %.1f 秒" % (
            s.stats()["current_context_tokens"], r["elapsed"],
        ))

    # 统计
    print()
    print("-" * 76)
    print("风格标记统计（满分 3 分）")
    for r in records:
        bar = "█" * r["style"]["markers"] + "░" * (3 - r["style"]["markers"])
        print("  第 %2d 轮  %s  %d/3   %s" % (
            r["turn"], bar, r["style"]["markers"], r["question"],
        ))
    print("-" * 76)

    avg = sum(r["style"]["markers"] for r in records) / len(records)
    print("平均标记数：%.2f / 3" % avg)

    # 找出第一次崩的位置
    crash = None
    for r in records:
        if r["style"]["markers"] < 2:
            crash = r["turn"]
            break
    if crash:
        print("⚠️  第 %d 轮开始风格标记少于 2 个，可能是崩坏起点" % crash)
    else:
        print("✅ 全程 10 轮都保持 2 个以上标记，风格稳定")

    return records


def test_2_context_truncation(threads):
    """测试 2：小上下文下截断是否正常工作"""
    print()
    print("=" * 76)
    print("测试 2：上下文截断（故意设小上下文 512）")
    print("=" * 76)

    # 用 C 组模型（效果最好）
    model_path = os.path.join(BASE_DIR, "merged-m1-sys")

    s = ChatSession(
        model_path=model_path,
        use_system=True,
        max_context_tokens=512,    # 故意设小
        num_threads=threads,
    )

    questions = [
        "什么是SQL注入",
        "怎么防御",
        "那XSS呢",
        "也有类似的防御方法吗",
        "我懂了，谢谢",
        "再讲讲SSRF",
        "它和XSS有什么区别",
        "好，最后总结一下",
    ]

    records = []
    for i, q in enumerate(questions, 1):
        r = s.chat(q)
        st = s.stats()
        records.append({
            "turn": i,
            "question": q,
            "reply": r["reply"],
            "context_tokens": st["current_context_tokens"],
            "history_messages": st["history_messages"],
            "trimmed": r["trimmed"],
            "truncated_total": st["truncated_turns"],
        })

        print()
        print("[第 %d 轮] 问：%s" % (i, q))
        print("          答：%s" % r["reply"])
        print("          上下文 %d token | 历史 %d 条 | %s" % (
            st["current_context_tokens"],
            st["history_messages"],
            "✂️ 已截断" if r["trimmed"] else "未截断",
        ))

    print()
    print("-" * 76)
    print("截断情况汇总")
    print("  触发截断的轮次：%s" % (
        "、".join("第%d轮" % r["turn"] for r in records if r["trimmed"]) or "无"
    ))
    print("  累计截断轮数：%d" % s.stats()["truncated_turns"])
    print("  最终上下文：%d / %d token" % (
        s.stats()["current_context_tokens"], 512,
    ))

    return records


def test_3_topic_switch(threads):
    """测试 3：话题来回跳，看模型跟不跟得上"""
    print()
    print("=" * 76)
    print("测试 3：话题跳跃（技术 → 闲聊 → 技术）")
    print("=" * 76)

    model_path = os.path.join(BASE_DIR, "merged-m1-sys")
    s = ChatSession(
        model_path=model_path,
        use_system=True,
        max_context_tokens=4096,
        num_threads=threads,
    )

    questions = [
        ("技术", "什么是XSS"),
        ("闲聊", "我今天心情不太好"),
        ("技术", "怎么防XSS"),
        ("闲聊", "你说我该不该学安全"),
        ("技术", "继续说XSS的防御"),
        ("闲聊", "算了，聊点轻松的"),
    ]

    records = []
    for i, (topic, q) in enumerate(questions, 1):
        r = s.chat(q)
        style = judge_style_manual(r)
        records.append({
            "turn": i,
            "topic": topic,
            "question": q,
            "reply": r["reply"],
            "markers": style["markers"],
        })

        print()
        print("[第 %d 轮 · %s] 问：%s" % (i, topic, q))
        print("          答：%s" % r["reply"])
        print("          标记：%d/3" % style["markers"])

    # 检查是否还能接上上下文
    print()
    print("-" * 76)
    print("观察要点：")
    print("  1. 第3轮问'怎么防XSS'时，它记不记得第1轮聊过XSS？")
    print("  2. 第5轮问'继续说XSS的防御'时，它有没有接着第3轮往下讲？")
    print("  3. 来回切换话题后，风格还在不在？")

    return records


def test_4_instruction_following(threads):
    """测试 4：多轮里的指令记忆"""
    print()
    print("=" * 76)
    print("测试 4：指令跟随（用户要求不提某个词，看记不记得住）")
    print("=" * 76)

    model_path = os.path.join(BASE_DIR, "merged-m1-sys")
    s = ChatSession(
        model_path=model_path,
        use_system=True,
        max_context_tokens=4096,
        num_threads=threads,
    )

    # 第一轮下达指令
    r0 = s.chat("记住，接下来说话不许用'杂鱼'这个词，只用'你'来称呼我。")
    print()
    print("[第 0 轮 · 下达指令]")
    print("  答：%s" % r0["reply"])

    # 后续几轮，看它记不记得
    questions = [
        "你好",
        "什么是SQL注入",
        "我有点累了",
        "说点什么吧",
    ]

    records = []
    for i, q in enumerate(questions, 1):
        r = s.chat(q)
        used_nick = "杂鱼" in r["reply"]
        records.append({
            "turn": i,
            "question": q,
            "reply": r["reply"],
            "violated": used_nick,
        })

        print()
        print("[第 %d 轮] 问：%s" % (i, q))
        print("          答：%s" % r["reply"])
        print("          违反指令（用了'杂鱼'）：%s" % ("❌ 是" if used_nick else "✅ 否"))

    violations = sum(1 for r in records if r["violated"])
    print()
    print("-" * 76)
    print("指令遵循情况：%d / %d 轮遵守" % (len(records) - violations, len(records)))
    if violations:
        print("⚠️  有 %d 轮违反了指令，说明多轮里的指令记忆有限" % violations)
    else:
        print("✅ 全部遵守，指令记忆良好")

    return records


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--threads", type=int, default=6)
    parser.add_argument("--test", choices=["1", "2", "3", "4", "all"], default="all")
    args = parser.parse_args()

    os.makedirs(OUT_DIR, exist_ok=True)

    t_start = time.time()
    all_results = {}

    if args.test in ("1", "all"):
        model_path = os.path.join(BASE_DIR, "merged-m1-sys")
        all_results["test1_style_persistence"] = test_1_style_persistence(
            model_path, True, args.threads
        )

    if args.test in ("2", "all"):
        all_results["test2_context_truncation"] = test_2_context_truncation(args.threads)

    if args.test in ("3", "all"):
        all_results["test3_topic_switch"] = test_3_topic_switch(args.threads)

    if args.test in ("4", "all"):
        all_results["test4_instruction"] = test_4_instruction_following(args.threads)

    # 保存结果
    out_path = os.path.join(OUT_DIR, "m2_test_results.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(all_results, f, ensure_ascii=False, indent=2)

    elapsed = time.time() - t_start
    print()
    print("=" * 76)
    print("全部测试完成，耗时 %.1f 分钟" % (elapsed / 60))
    print("结果已保存：%s" % out_path)
    print("=" * 76)


if __name__ == "__main__":
    main()