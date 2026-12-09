r"""
exp1_native_multistep.py —— 实验 9-1：原生 tool_calls 的多步能力

═══════════════════════════════════════════════════════════════════════════════
【这个实验做什么】

    先测基线：不做 ReAct，只用 M4 的原生 tool_calls 方式，
    7B 能跑几步？能完成多复杂的任务？

═══════════════════════════════════════════════════════════════════════════════
【5 个测试任务（难度递增）】

    T1  帮我算 15 乘 4，现在几点了          → 1 轮（并行 2 个调用）
    T2  查一下芙莉莲的制作公司              → 1 轮
    T3  查芙莉莲的制作公司，算下播出多少年   → 2~3 步
    T4  进击的巨人和咒术回战分别是哪家公司   → 2 步
    T5  查三部动漫，找出作品最多的公司       → 3~5 步（最难）

═══════════════════════════════════════════════════════════════════════════════
【运行】

    需要 7B 服务在 8083
    python exp1_native_multistep.py
"""

import json
import os
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from agent_core import (AgentGuard, BASE_URL, TOOLS, call_model, check_service, load_config, fake_execute, run_agent)

# 模型供应商（由 --provider 参数设置）
_PROVIDER = None


# ═══════════════════════════════════════════════════════════════════════════
# 测试任务
# ═══════════════════════════════════════════════════════════════════════════
TASKS = [
    {
        "id": "T1",
        "q": "帮我算 15 乘 4，现在几点了",
        # 【注意】时间格式因模型而异：
        #   本地 7B 常写 "15点22分"
        #   云端常写 "15:24"
        # 所以关键词要把两种都算上，否则判定会误伤。
        "expect_keywords": ["60"],           # 数字必须有
        "expect_any": ["点", ":", "：", "时"], # 时间表达，任一即可
        "expect_steps": "1 轮（并行 2 调用）",
        "note": "并行调用两个独立工具",
    },
    {
        "id": "T2",
        "q": "查一下《葬送的芙莉莲》的制作公司",
        "expect_keywords": ["Madhouse"],
        "expect_steps": "1 轮",
        "note": "单步检索",
    },
    {
        "id": "T3",
        "q": "《葬送的芙莉莲》是哪年播出的？算一下距今多少年",
        "expect_keywords": ["2023", "3"],
        "expect_steps": "2~3 步",
        "note": "需要串行：先查年份，再算差值",
    },
    {
        "id": "T4",
        "q": "《进击的巨人》和《咒术回战》分别是哪个公司做的",
        "expect_keywords": ["WIT", "MAPPA"],
        "expect_steps": "2 步",
        "note": "两次独立检索，最后汇总",
    },
    {
        "id": "T5",
        "q": "《葬送的芙莉莲》《孤独摇滚》《进击的巨人》这三部，"
             "哪部的制作公司做的作品最多？",
        "expect_keywords": ["MAPPA", "WIT"],
        "expect_steps": "3~5 步",
        "note": "最难的：需要三次检索 + 比较",
    },
]


def check_answer(answer, keywords, expect_any=None):
    """
    检查回答里有没有关键词。

    Args:
        keywords:   必须全部命中的关键词
        expect_any: 至少命中一个即可（用于格式不固定的表达）

    Returns:
        {"hits": [...], "missing": [...], "score": int}
    """
    hits = [k for k in keywords if k in answer]
    missing = [k for k in keywords if k not in answer]

    # 处理 "任一命中即可" 的部分
    any_hit = True
    if expect_any:
        any_hit = any(k in answer for k in expect_any)

    # 得分：必须关键词全中 + 可选部分命中
    total_parts = len(keywords) + (1 if expect_any else 0)
    hit_parts = len(hits) + (1 if (expect_any and any_hit) else 0)

    score = round(100 * hit_parts / total_parts) if total_parts else 0

    # missing 里也标出可选部分没命中
    if expect_any and not any_hit:
        missing = missing + ["时间表达"]

    return {
        "hits": hits,
        "missing": missing,
        "score": score,
    }


def main():
    global _PROVIDER

    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", default=None,
                        help="local / dashscope（默认读 config.ini）")
    parser.add_argument("--both", action="store_true",
                        help="依次跑 local 和 dashscope，各生成一份结果")
    args = parser.parse_args()

    # ---- --both：串行跑两个 ----
    if args.both:
        print("=" * 76)
        print("依次跑 local 和 dashscope")
        print("=" * 76)
        print()

        summary = []
        for p in ("local", "dashscope"):
            print()
            print("#" * 76)
            print("# 供应商：%s" % p)
            print("#" * 76)
            print()

            _PROVIDER = p
            code = _run_one(p)
            summary.append((p, code))

        print()
        print("=" * 76)
        print("--both 汇总")
        print("=" * 76)
        print()
        for p, code in summary:
            print("  %-12s %s" % (p, "✅ 完成" if code == 0 else "❌ 失败（code=%d）" % code))
        print()
        return 0

    _PROVIDER = args.provider
    return _run_one(_PROVIDER)


def _run_one(_prov):
    """跑一次实验。"""
    from result_io import RunRecorder

    # ---- 检查服务 ----
    ok, msg = check_service(_prov)
    if not ok:
        print("❌ %s" % msg)
        return 1

    # ---- 配置 ----
    try:
        _cfg = load_config(_prov)
        _model = _cfg["model"]
        _prov_name = _cfg["provider"]
    except Exception:
        _model = ""
        _prov_name = _prov or "default"

    # ---- 建记录器 ----
    rec = RunRecorder("exp1_native", provider=_prov_name, model=_model)

    rec.log("")
    rec.log("实验 9-1：原生 tool_calls 的多步能力")
    rec.log("服务检查：%s" % msg)
    rec.log("工具：%d 个" % len(TOOLS))
    rec.log("任务：%d 个" % len(TASKS))
    rec.log("")

    print("=" * 76)
    print("实验 9-1：原生 tool_calls 的多步能力")
    print("=" * 76)
    print()
    print("服务：%s" % msg)
    print("工具：%d 个（search_knowledge / calculator / get_time）" % len(TOOLS))
    print("最大步数：10")
    print("结果目录：%s" % rec.dir)
    print()

    results = []

    for task in TASKS:
        print()
        print("=" * 76)
        print("[%s] %s" % (task["id"], task["q"]))
        print("预期：%s（%s）" % (task["expect_steps"], task["note"]))
        print("=" * 76)
        print()

        rec.log("")
        rec.log("-" * 70)
        rec.log("[%s] %s" % (task["id"], task["q"]))
        rec.log("-" * 70)

        guard = AgentGuard(max_steps=10, max_repeat=2, max_no_progress=2)
        r = run_agent(task["q"], tools=TOOLS, max_steps=10, verbose=True,
                      guard=guard, provider=_prov)

        print()
        print("  【结果】")
        print("    回答：%s" % r["answer"][:150])
        print("    步数：%d" % r["steps"])
        print("    工具调用：%d 次" % len(r["tool_calls"]))
        print("    耗时：%.1f 秒" % r["elapsed"])

        if r["stopped_by"]:
            print("    ⛔ 被防护拦住：%s" % r["stopped_by"])

        chk = check_answer(r["answer"], task["expect_keywords"],
                           task.get("expect_any"))
        print("    关键词命中：%d/%d（%s）" % (
            len(chk["hits"]), len(task["expect_keywords"]),
            "✅ 全中" if not chk["missing"] else "缺 %s" % ",".join(chk["missing"])))

        # ---- 写日志 ----
        rec.log("回答：%s" % r["answer"])
        rec.log("步数：%d  工具调用：%d  耗时：%.1f 秒" % (
            r["steps"], len(r["tool_calls"]), r["elapsed"]))
        rec.log("工具明细：")
        for tc in r["tool_calls"]:
            rec.log("  · %s(%s)" % (tc["name"], tc["args"]))
        if r["stopped_by"]:
            rec.log("⛔ 被防护拦住：%s" % r["stopped_by"])
        rec.log("关键词：%d/%d %s" % (
            len(chk["hits"]), len(task["expect_keywords"]),
            "全中" if not chk["missing"] else "缺 %s" % ",".join(chk["missing"])))

        results.append({
            "id": task["id"],
            "question": task["q"],
            "answer": r["answer"],
            "steps": r["steps"],
            "tool_calls": [(tc["name"], tc["args"]) for tc in r["tool_calls"]],
            "elapsed": r["elapsed"],
            "stopped_by": r["stopped_by"],
            "keyword_score": chk["score"],
            "missing": chk["missing"],
        })

    # ---- 汇总 ----
    print()
    print("=" * 76)
    print("汇总")
    print("=" * 76)
    print()
    print("%-6s %-8s %-12s %-14s %-10s" % (
        "任务", "步数", "工具调用", "关键词得分", "是否卡住"))
    print("-" * 76)

    for r in results:
        print("%-6s %-8d %-12d %-14s %-10s" % (
            r["id"],
            r["steps"],
            len(r["tool_calls"]),
            "%d%%" % r["keyword_score"],
            "⛔ " + r["stopped_by"] if r["stopped_by"] else "否",
        ))

    # ---- 分析 ----
    print()
    print("=" * 76)
    print("分析")
    print("=" * 76)
    print()

    ok = [r for r in results if r["keyword_score"] == 100]
    partial = [r for r in results if 0 < r["keyword_score"] < 100]
    fail = [r for r in results if r["keyword_score"] == 0]
    stuck = [r for r in results if r["stopped_by"]]

    print("  完全正确：%d/%d" % (len(ok), len(results)))
    print("  部分正确：%d/%d" % (len(partial), len(results)))
    print("  完全失败：%d/%d" % (len(fail), len(results)))
    print("  被防护拦住：%d/%d" % (len(stuck), len(results)))
    print()

    if results:
        avg_steps = sum(r["steps"] for r in results) / len(results)
        print("  平均步数：%.1f" % avg_steps)
        print()

    # ---- 分难度看 ----
    print("  分难度：")
    for r in results:
        print("    %s（%s）：%d 步，%d%% 正确" % (
            r["id"],
            next(t["expect_steps"] for t in TASKS if t["id"] == r["id"]),
            r["steps"],
            r["keyword_score"]))

    print()
    print("  结论：")
    if len(ok) >= 4:
        print("    ✅ 7B 原生 tool_calls 能处理大部分多步任务")
    elif len(ok) >= 2:
        print("    ⚠️ 简单任务能做，复杂任务（T5）吃力")
    else:
        print("    ❌ 多步能力不足，可能需要 ReAct 或拆解任务")

    if "T5" in [r["id"] for r in fail]:
        print("    · T5（三作品比较）失败 → 需要 3+ 步串行，超出 7B 单次规划能力")

    # ---- 写日志汇总 ----
    rec.log("")
    rec.log("=" * 70)
    rec.log("汇总")
    rec.log("=" * 70)
    rec.log("完全正确：%d/%d" % (len(ok), len(results)))
    rec.log("部分正确：%d/%d" % (len(partial), len(results)))
    rec.log("完全失败：%d/%d" % (len(fail), len(results)))
    rec.log("被防护拦住：%d/%d" % (len(stuck), len(results)))
    if results:
        rec.log("平均步数：%.1f" % (sum(r["steps"] for r in results) / len(results)))
    rec.log("")
    for r in results:
        rec.log("  %-4s %d 步  %d%% 正确" % (r["id"], r["steps"], r["keyword_score"]))

    # ---- 保存（唯一目录，不覆盖）----
    for r in results:
        rec.record(r)

    saved_dir = rec.finish({
        "max_steps": 10,
        "task_count": len(TASKS),
        "summary": {
            "fully_correct": len(ok),
            "partial": len(partial),
            "failed": len(fail),
            "stuck": len(stuck),
            "avg_steps": round(sum(r["steps"] for r in results) / len(results), 2)
            if results else 0,
        },
    })

    print()
    print("结果已保存：")
    print("  目录：%s" % saved_dir)
    print("  结果：result.json")
    print("  日志：run.log")
    print()

    return 0


if __name__ == "__main__":
    sys.exit(main())