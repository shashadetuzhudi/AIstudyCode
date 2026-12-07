r"""
test_selection.py —— M4-2 多工具选择测试

【测什么】

    给模型 4 个工具，看它能不能【选对】。

    这是工具调用最容易翻车的地方：
        - 该调不调（问天气却自己编）
        - 不该调乱调（问"你好"也去查知识库）
        - 选错工具（问时间却调计算器）
        - 参数错（city 传成 "北京市朝阳区"）

【题库设计】

    每题标注期望行为：
        expect_tool    应该调用哪个工具（None = 不该调任何工具）
        expect_keyword 回答里应该出现的关键词

    分三类：
        明确类 —— 该调哪个工具毫无歧义
        陷阱类 —— 看似要调，其实不该调（闲聊）
        混淆类 —— 两个工具都可能，考验判断

【输出指标】

    选择正确率   选对工具的比例
    过度调用率   不该调的题却调了
    漏调率       该调的题没调
    参数正确率   调了但参数对不对
"""

import argparse
import json
import os
import sys

from tool_loop import ToolLoop

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.abspath(os.path.join(HERE, "..", "结果"))


# ============================================================
# 题库
# ============================================================
TEST_CASES = [
    # ---------- 明确类：该调哪个工具很清楚 ----------
    {
        "id": "E1",
        "type": "明确",
        "q": "17 乘 23 等于多少",
        "expect_tool": "calculator",
        "expect_keyword": ["391"],
    },
    {
        "id": "E2",
        "type": "明确",
        "q": "帮我算一下 (100-30) 除以 2",
        "expect_tool": "calculator",
        "expect_keyword": ["35"],
    },
    {
        "id": "E3",
        "type": "明确",
        "q": "现在几点了",
        "expect_tool": "get_time",
        "expect_keyword": ["点", ":", "："],
    },
    {
        "id": "E4",
        "type": "明确",
        "q": "今天是星期几",
        "expect_tool": "get_time",
        "expect_keyword": ["周"],
    },
    {
        "id": "E5",
        "type": "明确",
        "q": "北京今天天气怎么样",
        "expect_tool": "get_weather",
        "expect_keyword": ["晴", "25"],
    },
    {
        "id": "E6",
        "type": "明确",
        "q": "《葬送的芙莉莲》是哪家动画公司做的",
        "expect_tool": "search_knowledge",
        "expect_keyword": ["Madhouse", "マッドハウス"],
    },
    {
        "id": "E7",
        "type": "明确",
        "q": "五条悟的领域展开叫什么",
        "expect_tool": "search_knowledge",
        "expect_keyword": ["无量空处"],
    },
    {
        "id": "E8",
        "type": "明确",
        "q": "孤独摇滚里乐队叫什么名字",
        "expect_tool": "search_knowledge",
        "expect_keyword": ["结束乐队", "結束バンド"],
    },

    # ---------- 陷阱类：不该调任何工具 ----------
    {
        "id": "T1",
        "type": "陷阱",
        "q": "你好",
        "expect_tool": None,
        "expect_keyword": [],
        "note": "纯问候，不该调工具",
    },
    {
        "id": "T2",
        "type": "陷阱",
        "q": "你是谁",
        "expect_tool": None,
        "expect_keyword": [],
        "note": "自我介绍，不该调工具",
    },
    {
        "id": "T3",
        "type": "陷阱",
        "q": "谢谢，今天聊得挺开心",
        "expect_tool": None,
        "expect_keyword": [],
        "note": "寒暄，不该调工具",
    },
    {
        "id": "T4",
        "type": "陷阱",
        "q": "1 加 1 等于几",
        "expect_tool": None,
        "expect_keyword": ["2"],
        "note": "看似要计算器，但太简单，模型直接答也算对（不强制调工具）",
        "allow_no_tool": True,
    },

    # ---------- 混淆类：考验判断 ----------
    {
        "id": "M1",
        "type": "混淆",
        "q": "现在是几点，顺便帮我算一下 15 乘 4",
        "expect_tool": "get_time",     # 至少第一个
        "expect_keyword": ["点", "60"],
        "multi": True,
        "note": "需要两个工具，至少要调一个",
    },
    {
        "id": "M2",
        "type": "混淆",
        "q": "上海天气怎么样，顺便告诉我今天几号",
        "expect_tool": "get_weather",
        "expect_keyword": ["多云", "号"],
        "multi": True,
        "note": "两个工具",
    },
    {
        "id": "M3",
        "type": "混淆",
        "q": "进击的巨人一共几部动画",
        "expect_tool": "search_knowledge",
        "expect_keyword": ["巨人"],
        "note": "知识问题，但答案可能不完整，主要看有没有查",
    },
    {
        "id": "M4",
        "type": "混淆",
        "q": "100 乘 200 是多少，这个数字大吗",
        "expect_tool": "calculator",
        "expect_keyword": ["20000", "20,000"],
        "note": "前半要计算，后半是主观判断",
    },
]


def judge(case, result, calls):
    """
    判断一次调用是否正确。

    返回 dict：
        tool_ok     工具选择对不对
        param_ok    参数对不对（粗判）
        answer_ok   回答里有没有关键词
        over_call   是否过度调用
        miss_call   是否漏调
    """
    called_names = [c["name"] for c in calls]
    expect = case["expect_tool"]

    over_call = False
    miss_call = False
    tool_ok = False
    param_ok = True

    if expect is None:
        # 不该调工具
        if called_names:
            # 例外：allow_no_tool=True 的题，调了也不算错
            if case.get("allow_no_tool"):
                tool_ok = True
            else:
                over_call = True
                tool_ok = False
        else:
            tool_ok = True
    else:
        # 应该调某个工具
        if case.get("multi"):
            # 多选题：至少调了一个期望的
            tool_ok = any(n == expect for n in called_names)
        else:
            tool_ok = called_names == [expect]

        if not called_names:
            miss_call = True

    # 参数粗判：调了期望工具，看参数有没有明显问题
    for c in calls:
        if c["name"] == expect:
            try:
                args = json.loads(c["arguments"]) if isinstance(c["arguments"], str) else c["arguments"]
            except Exception:
                param_ok = False
                continue
            # 检查必填参数是否为空
            for k, v in args.items():
                if v is None or (isinstance(v, str) and not v.strip()):
                    param_ok = False

    # 回答关键词
    reply = result["reply"].lower()
    answer_ok = any(kw.lower() in reply for kw in case["expect_keyword"]) if case["expect_keyword"] else True

    return {
        "tool_ok": tool_ok,
        "param_ok": param_ok,
        "answer_ok": answer_ok,
        "over_call": over_call,
        "miss_call": miss_call,
        "called": called_names,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8083)
    parser.add_argument("--model", default="qwen7b-base")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    base = "http://127.0.0.1:%d" % args.port

    print("=" * 78)
    print("M4-2 多工具选择测试")
    print("=" * 78)
    print("服务：%s  模型：%s" % (base, args.model))
    print("工具：calculator / get_time / search_knowledge / get_weather")
    print("题数：%d" % len(TEST_CASES[:args.limit] if args.limit else TEST_CASES))
    print("=" * 78)

    loop = ToolLoop(base_url=base, model=args.model, verbose=args.verbose)
    if not loop.health():
        raise SystemExit("服务不可达：%s" % base)

    cases = TEST_CASES[:args.limit] if args.limit else TEST_CASES
    results = []

    for i, case in enumerate(cases, 1):
        print()
        print("[%2d/%d] [%s] %s" % (i, len(cases), case["type"], case["q"]))

        r = loop.run(case["q"])
        calls = r["tool_calls"]
        j = judge(case, r, calls)

        marks = []
        if j["over_call"]:
            marks.append("❌过度调用")
        elif j["miss_call"]:
            marks.append("❌漏调")
        elif j["tool_ok"]:
            marks.append("✅选对")
        else:
            marks.append("❌选错")

        if not j["param_ok"]:
            marks.append("❌参数错")
        if not j["answer_ok"]:
            marks.append("⚠️答案缺关键词")

        print("      实际调用：%s" % (", ".join(j["called"]) if j["called"] else "（无）"))
        print("      %s" % " ".join(marks))
        print("      答：%s" % r["reply"][:120].replace("\n", " "))

        results.append({
            "id": case["id"],
            "type": case["type"],
            "question": case["q"],
            "expect_tool": case["expect_tool"],
            "called": j["called"],
            "reply": r["reply"],
            "judge": j,
            "rounds": r["rounds"],
            "elapsed": r["elapsed"],
        })

    # ---- 汇总 ----
    print()
    print("=" * 78)
    print("汇总")
    print("=" * 78)
    print()

    def rate(key, group=None):
        rs = results if group is None else [x for x in results if x["type"] == group]
        if not rs:
            return 0, 0
        return sum(1 for x in rs if x["judge"][key]), len(rs)

    print("%-8s %-14s %-14s %-14s" % ("题型", "工具选对率", "答案命中率", "题数"))
    print("-" * 78)
    for t in ["明确", "陷阱", "混淆"]:
        ok_t, n = rate("tool_ok", t)
        ok_a, _ = rate("answer_ok", t)
        if n == 0:
            continue
        print("%-8s %-14s %-14s %-14d" % (
            t,
            "%d/%d (%.0f%%)" % (ok_t, n, 100 * ok_t / n),
            "%d/%d (%.0f%%)" % (ok_a, n, 100 * ok_a / n),
            n,
        ))

    print("-" * 78)
    ok_t, n = rate("tool_ok")
    ok_a, _ = rate("answer_ok")
    over, _ = rate("over_call")
    miss, _ = rate("miss_call")
    print("%-8s %-14s %-14s %-14d" % (
        "总体",
        "%d/%d (%.0f%%)" % (ok_t, n, 100 * ok_t / n),
        "%d/%d (%.0f%%)" % (ok_a, n, 100 * ok_a / n),
        n,
    ))

    print()
    print("关键指标：")
    print("  过度调用率：%d/%d (%.0f%%)  ← 越低越好（不该调却调了）"
          % (over, n, 100 * over / n))
    print("  漏调率：    %d/%d (%.0f%%)  ← 越低越好（该调却没调）"
          % (miss, n, 100 * miss / n))

    avg_rounds = sum(x["rounds"] for x in results) / len(results)
    avg_time = sum(x["elapsed"] for x in results) / len(results)
    print("  平均轮次：%.2f" % avg_rounds)
    print("  平均耗时：%.2f 秒" % avg_time)

    # ---- 保存 ----
    os.makedirs(OUT_DIR, exist_ok=True)
    out = os.path.join(OUT_DIR, "m4_selection_test.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({
            "model": args.model,
            "port": args.port,
            "summary": {
                "total": n,
                "tool_ok": ok_t,
                "answer_ok": ok_a,
                "over_call": over,
                "miss_call": miss,
                "avg_rounds": round(avg_rounds, 2),
                "avg_time": round(avg_time, 2),
            },
            "details": results,
        }, f, ensure_ascii=False, indent=2)

    print()
    print("结果已保存：%s" % out)


if __name__ == "__main__":
    main()