import json

p = r"F:\DeepSeekProject\2026-11-27-本地AI训练入门\M2_多轮对话\结果\m2_test_results.json"
d = json.load(open(p, encoding="utf-8"))

print("=" * 80)
print("测试 1：风格持久性")
print("=" * 80)
for r in d["test1_style_persistence"]:
    print()
    print("[第 %d 轮] %s" % (r["turn"], r["question"]))
    print("  答: %s" % r["reply"])
    s = r["style"]
    print("  标记: %d/3  (♡=%s ~=%s 称呼=%s) | 上下文 %d token | %.1f 秒" % (
        s["markers"], s["has_heart"], s["has_tilde"], s["has_nick"],
        r["context_tokens"], r["elapsed"]))

print()
print("=" * 80)
print("测试 2：上下文截断（512 token）")
print("=" * 80)
for r in d["test2_context_truncation"]:
    print()
    print("[第 %d 轮] %s" % (r["turn"], r["question"]))
    print("  答: %s" % r["reply"])
    print("  上下文 %d token | 历史 %d 条 | %s" % (
        r["context_tokens"], r["history_messages"],
        "已截断" if r["trimmed"] else "未截断"))

print()
print("=" * 80)
print("测试 3：话题跳跃")
print("=" * 80)
for r in d["test3_topic_switch"]:
    print()
    print("[第 %d 轮 · %s] %s" % (r["turn"], r["topic"], r["question"]))
    print("  答: %s" % r["reply"])
    print("  标记: %d/3" % r["markers"])

print()
print("=" * 80)
print("测试 4：指令跟随（不许用'杂鱼'）")
print("=" * 80)
for r in d["test4_instruction"]:
    print()
    print("[第 %d 轮] %s" % (r["turn"], r["question"]))
    print("  答: %s" % r["reply"])
    print("  违反: %s" % ("是" if r["violated"] else "否"))