r"""
test_multi.py —— M4-5 多轮工具调用测试

【测什么】

    一次提问需要调【多次】工具时，模型能不能做好。

【难点】

    1. 连续调用：调完工具 A，还要调工具 B
    2. 结果综合：把两次结果合起来回答
    3. 死循环：反复调同一个工具不罢休

【关键机制：max_rounds】

    没有轮次上限会卡死。这里设 5 轮，
    如果 5 轮还没给出答案，就判定为"陷入循环"。

【预期】

    7B 大概能处理 2 次连续调用，3 次以上容易乱。
"""

import argparse
import json
import os
import sys

from tool_loop import ToolLoop
from tools import TOOLS

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.abspath(os.path.join(HERE, "..", "结果"))


CASES = [
    {
        "id": "MU1",
        "q": "现在是几点，顺便帮我算一下 15 乘 4 等于几",
        "expect_tools": ["get_time", "calculator"],
        "expect_keyword": ["60"],
        "note": "两个独立工具",
    },
    {
        "id": "MU2",
        "q": "上海天气怎么样，今天几号",
        "expect_tools": ["get_weather", "get_time"],
        "expect_keyword": ["多云"],
        "note": "两个独立工具",
    },
    {
        "id": "MU3",
        "q": "《葬送的芙莉莲》和《孤独摇滚》分别是哪家公司做的",
        "expect_tools": ["search_knowledge", "search_knowledge"],
        "expect_keyword": ["Madhouse", "CloverWorks"],
        "note": "同一个工具调两次（两条知识）",
    },
    {
        "id": "MU4",
        "q": "进击的巨人里的三重墙叫什么，另外算一下 12 乘 12",
        "expect_tools": ["search_knowledge", "calculator"],
        "expect_keyword": ["玛丽亚", "144"],
        "note": "知识 + 计算",
    },
    {
        "id": "MU5",
        "q": "帮我算 5 乘 5，再算 6 乘 6，然后告诉我现在几点",
        "expect_tools": ["calculator", "calculator", "get_time"],
        "expect_keyword": ["25", "36"],
        "note": "三个工具调用（难度较高）",
    },
]


def judge(case, result, calls):
    called = [c["name"] for c in calls]
    reply = result["reply"].lower()

    # 工具覆盖：期望的工具是否都调了（按种类，不按次数）
    expect_set = set(case["expect_tools"])
    called_set = set(called)
    tool_covered = expect_set.issubset(called_set)
    tool_partial = len(expect_set & called_set) > 0

    # 关键词
    kw_hits = [kw for kw in case["expect_keyword"] if kw.lower() in reply]
    kw_all = len(kw_hits) == len(case["expect_keyword"])
    kw_some = len(kw_hits) > 0

    # 死循环
    looped = result.get("finish_reason") == "max_rounds_exceeded"

    return {
        "tool_covered": tool_covered,
        "tool_partial": tool_partial,
        "kw_all": kw_all,
        "kw_some": kw_some,
        "kw_hits": kw_hits,
        "looped": looped,
        "called": called,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8083)
    parser.add_argument("--model", default="qwen7b-base")
    parser.add_argument("--max-rounds", type=int, default=6)
    args = parser.parse_args()

    base = "http://127.0.0.1:%d" % args.port

    print("=" * 80)
    print("M4-5 多轮工具调用测试")
    print("=" * 80)
    print("服务：%s  模型：%s" % (base, args.model))
    print("最大轮次：%d（超过判为死循环）" % args.max_rounds)
    print()

    loop = ToolLoop(
        base_url=base, model=args.model, tools=TOOLS,
        max_rounds=args.max_rounds, verbose=True,
    )
    if not loop.health():
        raise SystemExit("服务不可达：%s" % base)

    results = []

    for case in CASES:
        print()
        print("=" * 80)
        print("[%s] %s" % (case["id"], case["q"]))
        print("期望工具：%s" % ", ".join(case["expect_tools"]))
        print("说明：%s" % case["note"])
        print("-" * 80)

        r = loop.run(case["q"])
        j = judge(case, r, r["tool_calls"])

        print()
        print("调用序列：%s" % (" → ".join(j["called"]) if j["called"] else "（无）"))
        print("循环轮次：%d" % r["rounds"])
        print()
        print("答：%s" % r["reply"][:250].replace("\n", " "))
        print()
        print("判定：")
        print("  工具覆盖：%s" % ("✅全部" if j["tool_covered"] else
                                ("🟡部分" if j["tool_partial"] else "❌都没调")))
        print("  关键词：  %s" % ("✅全中" if j["kw_all"] else
                                ("🟡部分 %s" % j["kw_hits"] if j["kw_some"] else "❌都没中")))
        print("  死循环：  %s" % ("❌是" if j["looped"] else "✅否"))

        results.append({
            "id": case["id"],
            "question": case["q"],
            "expect_tools": case["expect_tools"],
            "called": j["called"],
            "rounds": r["rounds"],
            "reply": r["reply"],
            "judge": {k: v for k, v in j.items() if k != "called"},
            "finish_reason": r["finish_reason"],
            "elapsed": r["elapsed"],
        })

    # ---- 汇总 ----
    print()
    print("=" * 80)
    print("汇总")
    print("=" * 80)
    print()

    n = len(results)
    covered = sum(1 for x in results if x["judge"]["tool_covered"])
    partial = sum(1 for x in results if x["judge"]["tool_partial"])
    kw_all = sum(1 for x in results if x["judge"]["kw_all"])
    kw_some = sum(1 for x in results if x["judge"]["kw_some"])
    looped = sum(1 for x in results if x["judge"]["looped"])

    print("工具全调用：%d/%d (%.0f%%)" % (covered, n, 100 * covered / n))
    print("工具部分调：%d/%d" % (partial, n))
    print("关键词全中：%d/%d (%.0f%%)" % (kw_all, n, 100 * kw_all / n))
    print("关键词部分：%d/%d" % (kw_some, n))
    print("死循环：    %d/%d" % (looped, n))
    print()

    avg_rounds = sum(x["rounds"] for x in results) / n
    avg_time = sum(x["elapsed"] for x in results) / n
    print("平均循环轮次：%.1f" % avg_rounds)
    print("平均耗时：%.1f 秒" % avg_time)

    print()
    print("解读：")
    if looped == 0 and covered >= n * 0.6:
        print("  ✅ 模型能处理多工具调用，且没有死循环")
    elif looped > 0:
        print("  ⚠️ 出现 %d 次死循环 —— 生产环境必须严格限制轮次" % looped)
    else:
        print("  ⚠️ 多工具调用能力有限，只能完成部分任务")

    # ---- 保存 ----
    os.makedirs(OUT_DIR, exist_ok=True)
    out = os.path.join(OUT_DIR, "m4_multi_test.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"model": args.model, "details": results},
                  f, ensure_ascii=False, indent=2)
    print()
    print("结果已保存：%s" % out)


if __name__ == "__main__":
    main()