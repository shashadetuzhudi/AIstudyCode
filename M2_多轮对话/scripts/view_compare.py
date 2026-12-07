import json

p = r"F:\DeepSeekProject\2026-11-27-本地AI训练入门\M2_多轮对话\结果\m2_compare_context.json"
d = json.load(open(p, encoding="utf-8"))

print("=" * 80)
print("单轮 vs 多轮对比")
print("=" * 80)
print("总用例数: %d" % len(d))

for case in d:
    print()
    print("=" * 80)
    print("用例：%s" % case["case"])
    print("说明：%s" % case["explain"])
    print("=" * 80)
    print()
    print("--- 铺垫（多轮模式才有）---")
    for s in case["setup"]:
        print("  问: %s" % s["q"])
        print("  答: %s" % s["a"][:120])
        print()
    print("--- 目标问题 ---")
    print()
    print("【单轮模式 · 无历史】")
    print("  答: %s" % case["single_reply"])
    print()
    print("【多轮模式 · 有历史】")
    print("  答: %s" % case["multi_reply"])
    print()
    print("-" * 80)
    print("对比：")
    print("  单轮 %d 字 | 多轮 %d 字" % (len(case["single_reply"]), len(case["multi_reply"])))
    print("  单轮带♡: %s | 多轮带♡: %s" % ("♡" in case["single_reply"], "♡" in case["multi_reply"]))