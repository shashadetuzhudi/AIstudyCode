r"""
tool_choose_demo.py —— 验证"检索粗筛 + 模型精筛"

═══════════════════════════════════════════════════════════════════════════════
【这个脚本验证什么】

    一个关键问题：
        检索给了模型 3 个相似工具，模型会怎么选？

        ① 会只调一个吗？
        ② 会选对吗？
        ③ 会不会三个都调？

═══════════════════════════════════════════════════════════════════════════════
【要验证的分工】

    ┌──────────────────────────────────────────┐
    │  第一层：向量检索（粗筛）                  │
    │  从 100 个 → 筛出 3 个"可能相关的"         │
    │  不做决定，只缩小范围                      │
    └────────────────┬─────────────────────────┘
                     ↓ 3 个工具定义塞进 prompt
    ┌──────────────────────────────────────────┐
    │  第二层：模型（精筛）                      │
    │  从 3 个 → 选 1 个该用的                   │
    │  读 description，理解意图                  │
    └────────────────┬─────────────────────────┘
                     ↓ 只有选中的被执行
    ┌──────────────────────────────────────────┐
    │  第三层：execute()                         │
    │  执行那一个                                │
    └──────────────────────────────────────────┘

═══════════════════════════════════════════════════════════════════════════════
【测试设计】

    用"天气类"工具做测试，因为这类工具最容易混淆：
        get_weather            查询实时天气
        get_aqi                查询空气质量
        get_forecast           查询未来预报
        get_historical_weather 查询历史天气
        get_sunrise_sunset     查询日出日落

    问题设计成"必须区分"：
        "北京今天天气怎么样"     → 应该是 get_weather
        "北京空气质量如何"       → 应该是 get_aqi
        "明天会下雨吗"           → 应该是 get_forecast
        "去年今天天气如何"       → 应该是 get_historical_weather
        "今天几点日落"           → 应该是 get_sunrise_sunset

═══════════════════════════════════════════════════════════════════════════════
【运行】

    # 需要 7B 服务在 8083
    python tool_choose_demo.py

    # 自定义问题
    python tool_choose_demo.py --q "明天会下雨吗"

    # 只测某个模型
    python tool_choose_demo.py --model bge-small
"""

import argparse
import json
import os
import sys
import time
import urllib.request

import numpy as np

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.abspath(os.path.join(HERE, "..", "data"))
sys.path.insert(0, HERE)

BASE_URL = "http://127.0.0.1:8083"


# ═══════════════════════════════════════════════════════════════════════════
# 测试题：每个都标注了正确答案
# ═══════════════════════════════════════════════════════════════════════════
# ═══════════════════════════════════════════════════════════════════════════
# 每个模型的默认阈值
#
# 【为什么每个模型不一样】
#
#   不同 embedding 模型的分数尺度完全不同：
#
#       bge-small：  "帮我算17乘23" → 0.4913    "你好" → 0.3877
#       qwen3：      "帮我算17乘23" → 0.4379    "你好" → 0.3870
#
#   qwen3 的分数整体偏低，用 0.48 会把正常问题也过滤掉。
#   所以阈值必须按模型分别设定。
#
#   这些值来自实测扫描（见 tune_threshold.py 和 diag_compare.py）
#
#   【bge-m3 的局限】
#       实测分数分布：
#           该用工具组：0.5030 ~ 0.6500
#           闲聊组：    0.3656 ~ 0.5210（"你好" = 0.5210）
#
#       "你好"比"帮我算17乘23"(0.5030)还高 —— 重叠了。
#
#       原因：bge-m3 是"多语言对称模型"，设计目标是"句子相似度"，
#             它认为"你好"和"查天气"都是日常对话，语义相近。
#             而 bge-small 是"检索专用"，区分度反而更好。
#
#       所以 bge-m3 在这个任务上阈值很难调好，0.51 是折中值。
# ═══════════════════════════════════════════════════════════════════════════
DEFAULT_THRESHOLD = {
    "bge-small": 0.48,   # 实测最优（分离度最好）
    "bge-m3": 0.51,      # 折中值（分数重叠，无法完美区分）
    "qwen3": 0.42,       # 分数整体偏低，需要放宽
}


CASES = [
    {"q": "北京今天天气怎么样", "expect": "get_weather", "why": "问实时天气现象和温度"},
    {"q": "北京空气质量如何", "expect": "get_aqi", "why": "问空气质量"},
    {"q": "明天会下雨吗", "expect": "get_forecast", "why": "问未来预报"},
    {"q": "去年今天天气怎么样", "expect": "get_historical_weather", "why": "问历史"},
    {"q": "今天几点日落", "expect": "get_sunrise_sunset", "why": "问日出日落"},
    {"q": "现在几点了", "expect": "get_time", "why": "问时间"},
    {"q": "帮我算一下 17 乘 23", "expect": "calculator", "why": "数学计算"},
    {"q": "你好", "expect": None, "why": "闲聊，不该调工具"},
]


# ═══════════════════════════════════════════════════════════════════════════
# 简易工具执行器（只用于演示，返回假数据）
# ═══════════════════════════════════════════════════════════════════════════
def fake_execute(name, args_str):
    """模拟执行，返回假数据。"""
    try:
        args = json.loads(args_str) if args_str else {}
    except Exception:
        args = {}

    fake = {
        "get_weather": {"weather": "晴", "temp": "25°C", "wind": "北风3级"},
        "get_aqi": {"aqi": 45, "level": "良", "main": "PM2.5"},
        "get_forecast": {"tomorrow": "多云", "will_rain": False},
        "get_historical_weather": {"date": "去年今天", "weather": "小雨", "temp": "18°C"},
        "get_sunrise_sunset": {"sunrise": "07:12", "sunset": "17:05"},
        "get_time": {"datetime": "2026-12-08 23:00", "weekday": "周一"},
        "calculator": {"result": 391},
    }

    result = fake.get(name, {"note": "假数据"})
    result = dict(result)
    result.update({k: v for k, v in args.items()})
    return json.dumps(result, ensure_ascii=False)


# ═══════════════════════════════════════════════════════════════════════════
# 调模型
# ═══════════════════════════════════════════════════════════════════════════
def call_model(messages, tools):
    """调 7B。tools 是检索后挑出来的子集。"""
    body = {
        "model": "x",
        "messages": messages,
        "tools": tools,
        "tool_choice": "auto",
        "temperature": 0.1,
        "max_tokens": 300,
    }
    req = urllib.request.Request(
        BASE_URL + "/v1/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=180) as r:
        d = json.loads(r.read().decode("utf-8"))
    elapsed = time.time() - t0

    c = d["choices"][0]
    return {
        "content": c["message"].get("content") or "",
        "tool_calls": c["message"].get("tool_calls") or [],
        "finish_reason": c.get("finish_reason", ""),
        "elapsed": elapsed,
    }


# ═══════════════════════════════════════════════════════════════════════════
# 单题测试
# ═══════════════════════════════════════════════════════════════════════════
def test_one(case, router, tools):
    """跑一道题，返回详细结果。"""

    print()
    print("=" * 76)
    print("问题：%s" % case["q"])
    print("期望：%s（%s）" % (case["expect"] or "不调工具", case["why"]))
    print("=" * 76)

    # ─────────────────────────────────────────────
    # 第一层：检索粗筛
    # ─────────────────────────────────────────────
    print()
    print("【第一层：向量检索】")

    pairs = router.route_with_score(case["q"], top_k=3)

    if not pairs:
        print("  没有任何工具过阈值 → 不给模型任何工具")
        retrieved_names = []
        retrieved_tools = []
    else:
        print("  筛选出 %d 个候选：" % len(pairs))
        retrieved_names = []
        retrieved_tools = []
        for rank, (t, score) in enumerate(pairs, 1):
            name = t["function"]["name"]
            print("    %d. %-24s %.4f" % (rank, name, score))
            retrieved_names.append(name)
            retrieved_tools.append(t)

    # ─────────────────────────────────────────────
    # 第二层：模型精筛
    # ─────────────────────────────────────────────
    print()
    print("【第二层：模型判断】")

    messages = [{"role": "user", "content": case["q"]}]

    if not retrieved_tools:
        # 没给工具，模型只能直接回答
        r = call_model(messages, tools=[])
        print("  （没给工具）模型直接回答：%s" % r["content"][:60])
        print()
        print("  ✅ 符合预期：闲聊不该调工具" if case["expect"] is None else "  ❌ 该调工具但没给")
        return {
            "q": case["q"],
            "expect": case["expect"],
            "retrieved": [],
            "called": [],
            "correct": case["expect"] is None,
            "multi_call": False,
            "elapsed": round(r["elapsed"], 2),
        }

    # 给了工具，看模型选哪个
    r = call_model(messages, tools=retrieved_tools)

    called = []
    for tc in r["tool_calls"]:
        called.append(tc["function"]["name"])

    print("  finish_reason：%s" % r["finish_reason"])
    if r["content"]:
        print("  content：%s" % r["content"][:60])

    if not called:
        print("  模型没调工具（虽然给了 %d 个）" % len(retrieved_tools))
        print("  ❌ 期望 %s，但模型没调" % case["expect"])
        return {
            "q": case["q"],
            "expect": case["expect"],
            "retrieved": retrieved_names,
            "called": [],
            "correct": False,
            "multi_call": False,
            "elapsed": round(r["elapsed"], 2),
        }

    print("  模型调用了 %d 个工具：" % len(called))
    for tc in r["tool_calls"]:
        name = tc["function"]["name"]
        args = tc["function"]["arguments"]
        print("    · %s(%s)" % (name, args))

        # 执行
        result = fake_execute(name, args)
        print("      → %s" % result[:70])

    # ─────────────────────────────────────────────
    # 判定
    # ─────────────────────────────────────────────
    print()
    multi = len(called) > 1
    correct = case["expect"] in called

    print("  【判定】")
    print("    调用数量：%d 个%s" % (len(called), "（多调）" if multi else "（单选）"))
    print("    是否选中期望工具：%s" % ("✅ 是" if correct else "❌ 否（选了 %s）" % ",".join(called)))

    if correct and not multi:
        print("    ✅ 完美：检索粗筛 + 模型精筛，只调对了那一个")
    elif correct and multi:
        print("    ⚠️ 选对了但多调了 %d 个" % len(called))
    else:
        print("    ❌ 选错了")

    return {
        "q": case["q"],
        "expect": case["expect"],
        "retrieved": retrieved_names,
        "called": called,
        "correct": correct,
        "multi_call": multi,
        "elapsed": round(r["elapsed"], 2),
    }


# ═══════════════════════════════════════════════════════════════════════════
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--q", default=None, help="只测一个问题")
    parser.add_argument("--model", default="bge-small",
                        choices=["bge-small", "bge-m3", "qwen3"])
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--threshold", type=float, default=None,
                        help="相似度阈值。不传则按模型自动选择")
    args = parser.parse_args()

    # 按模型决定默认阈值
    if args.threshold is None:
        args.threshold = DEFAULT_THRESHOLD.get(args.model, 0.48)

    # ---- 检查服务 ----
    try:
        urllib.request.urlopen(BASE_URL + "/health", timeout=3)
    except Exception:
        print("❌ 7B 服务不可达：%s" % BASE_URL)
        print()
        print("先启动：")
        print('  python "...\\M5_服务化评测\\scripts\\serve_model.py" --model qwen7b-base --port 8083 --ctx 4096')
        return 1

    # ---- 加载工具和索引 ----
    tools_path = os.path.join(DATA_DIR, "tools_100.json")

    # 按模型名找对应的索引文件
    #   优先：tool_vectors_<model>.npy
    #   回退：tool_vectors.npy（只在模型是 bge-small 时用）
    vec_path = os.path.join(DATA_DIR, "tool_vectors_%s.npy" % args.model)

    if not os.path.exists(vec_path):
        if args.model == "bge-small":
            # bge-small 兼容旧文件名
            legacy = os.path.join(DATA_DIR, "tool_vectors.npy")
            if os.path.exists(legacy):
                vec_path = legacy
                print("[提示] 使用旧索引文件 tool_vectors.npy")
        else:
            print("❌ 找不到 %s 的索引文件：%s" % (args.model, vec_path))
            print()
            print("需要先为该模型建索引：")
            print("  python tool_index.py --model %s --build" % args.model)
            print()
            return 1

    if not os.path.exists(tools_path):
        print("❌ 缺少工具库：%s" % tools_path)
        print("先运行：python tool_library.py")
        return 1

    with open(tools_path, encoding="utf-8") as f:
        tools = json.load(f)

    from tool_index import ToolIndex
    from tool_router import ToolRouter

    idx = ToolIndex(model_key=args.model)
    idx.load(vec_path, tools)

    # ---- 【关键校验】索引维度 vs 模型维度 ----
    expected_dim = {
        "bge-small": 512,
        "bge-m3": 1024,
        "qwen3": 1024,
    }.get(args.model)

    actual_dim = idx.vectors.shape[1]

    if expected_dim and actual_dim != expected_dim:
        print()
        print("=" * 76)
        print("❌ 索引维度不匹配")
        print("=" * 76)
        print()
        print("  索引文件：  %s" % os.path.basename(vec_path))
        print("  索引维度：  %d" % actual_dim)
        print("  模型维度：  %d（%s）" % (expected_dim, args.model))
        print()
        print("  原因：这个索引是用别的模型建的，不能用当前模型查询。")
        print()
        print("  解决：重建索引")
        print("    python tool_index.py --model %s --build" % args.model)
        print()
        return 1

    router = ToolRouter(idx, tools, threshold=args.threshold)

    print("=" * 76)
    print("验证：检索粗筛 + 模型精筛")
    print("=" * 76)
    print()
    print("工具库：   %d 个工具" % len(tools))
    print("检索模型： %s" % args.model)
    print("Top-K：    %d" % args.top_k)
    print("阈值：     %.2f" % args.threshold)
    print("对话模型： 7B @ %s" % BASE_URL)
    print()

    # ---- 跑测试 ----
    cases = [c for c in CASES if c["q"] == args.q] if args.q else CASES
    results = []

    for case in cases:
        try:
            results.append(test_one(case, router, tools))
        except Exception as e:
            print()
            print("❌ 失败：%s" % str(e)[:200])

    # ---- 汇总 ----
    print()
    print("=" * 76)
    print("汇总")
    print("=" * 76)
    print()

    n = len(results)
    correct = sum(1 for r in results if r["correct"])
    multi = sum(1 for r in results if r["multi_call"])
    no_call = sum(1 for r in results if not r["called"])

    print("%-26s %-22s %-16s %-8s" % ("问题", "检索到的候选", "模型实际调用", "结果"))
    print("-" * 76)
    for r in results:
        expect = r["expect"] or "（不调）"
        called = ",".join(r["called"]) if r["called"] else "（没调）"
        mark = "✅" if r["correct"] else "❌"
        print("%-26s %-22s %-16s %s" % (
            r["q"][:24],
            ",".join(r["retrieved"])[:20] or "（空）",
            called[:14],
            mark,
        ))

    print("-" * 76)
    print()
    print("选对率：      %d/%d (%.0f%%)" % (correct, n, 100 * correct / n))
    print("多调率：      %d/%d (%.0f%%)" % (multi, n, 100 * multi / n))
    print("未调率：      %d/%d" % (no_call, n))
    print()

    # ---- 结论 ----
    print("=" * 76)
    print("结论")
    print("=" * 76)
    print()

    if multi == 0 and correct == n:
        print("  ✅ 完美验证了分工：")
        print("     · 检索负责粗筛（100 → 3）")
        print("     · 模型负责精筛（3 → 1）")
        print("     · 每道题都只调了一个，且都选对")
    elif multi == 0:
        print("  ✅ 没有多调：模型每次都只选一个")
        print("  ⚠️ 但有 %d 道选错了，需要看 description 写法" % (n - correct))
    else:
        print("  ⚠️ 有 %d 道多调了工具，说明模型认为需要多个" % multi)
        print("     不一定是错——有些问题确实需要多个工具")

    print()

    # ---- 保存 ----
    out = os.path.join(DATA_DIR, "tool_choose_result.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({
            "model": args.model,
            "top_k": args.top_k,
            "threshold": args.threshold,
            "summary": {
                "total": n,
                "correct": correct,
                "multi_call": multi,
                "no_call": no_call,
            },
            "details": results,
        }, f, ensure_ascii=False, indent=2)

    print("结果已保存：%s" % out)
    print()

    return 0


if __name__ == "__main__":
    sys.exit(main())