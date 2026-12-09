r"""
exp3_sub_agent.py —— 实验 9-3：子智能体

═══════════════════════════════════════════════════════════════════════════════
【这个实验做什么】

    验证"上下文隔离"的效果。

    任务：调研三部动漫，最后汇总
    拆解：
        主 Agent
          ├→ 子 Agent A：查芙莉莲
          ├→ 子 Agent B：查孤独摇滚
          └→ 子 Agent C：查进击的巨人
          ↓
        主 Agent 汇总

═══════════════════════════════════════════════════════════════════════════════
【两种做法对比】

    ① 单 Agent 一口气做
       所有中间过程都在同一个上下文里 → 累积膨胀

    ② 主 Agent + 3 个子 Agent
       子 Agent 各自独立上下文，跑完只回传结论
       主 Agent 上下文保持干净

═══════════════════════════════════════════════════════════════════════════════
【运行】

    需要 7B 服务在 8083
    python exp3_sub_agent.py
"""

import json
import os
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from agent_core import AgentGuard, BASE_URL, TOOLS, call_model, check_service, load_config, fake_execute



def _unique_out(out_dir, prefix, provider):
    """
    生成唯一输出路径（不覆盖）。

    结构：
        结果/runs/<时间戳>_<前缀>_<provider>/result.json

    Returns:
        result.json 的完整路径
    """
    import time as _t

    stamp = _t.strftime("%Y%m%d_%H%M%S")
    name = "%s_%s_%s" % (stamp, prefix, provider)
    run_dir = os.path.join(out_dir, "runs", name)

    n = 1
    while os.path.exists(run_dir):
        run_dir = os.path.join(out_dir, "runs", "%s_%d" % (name, n))
        n += 1

    os.makedirs(run_dir, exist_ok=True)

    # 顺便把控制台输出也记一份
    import sys as _sys
    log_path = os.path.join(run_dir, "run.log")

    return os.path.join(run_dir, "result.json")


def estimate_tokens(text):
    if not text:
        return 0
    han = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    return int(han + (len(text) - han) / 4) + 10


# ═══════════════════════════════════════════════════════════════════════════
# 方式 A：单 Agent 一口气做
# ═══════════════════════════════════════════════════════════════════════════
def run_single_agent(question, max_steps=12):
    """一个 Agent 做全部，所有过程都在同一个上下文。"""
    messages = [{"role": "user", "content": question}]
    guard = AgentGuard(max_steps=max_steps)

    t0 = time.time()
    peak_tokens = 0
    answer = None
    tool_calls = []

    for step in range(max_steps):
        # 记录当前上下文大小
        cur = sum(estimate_tokens(m.get("content") or "") for m in messages)
        peak_tokens = max(peak_tokens, cur)

        result = call_model(messages, tools=TOOLS, max_tokens=400, provider=_PROVIDER)

        if result["finish_reason"] != "tool_calls" or not result["tool_calls"]:
            answer = result["content"]
            break

        messages.append({
            "role": "assistant",
            "content": result["content"],
            "tool_calls": [
                {"id": tc["id"], "type": "function",
                 "function": {"name": tc["name"], "arguments": tc["args"]}}
                for tc in result["tool_calls"]
            ],
        })

        broke = False
        for tc in result["tool_calls"]:
            obs = fake_execute(tc["name"], tc["args"])
            tool_calls.append({"name": tc["name"], "args": tc["args"]})

            ok, reason = guard.check(step, {"name": tc["name"], "args": tc["args"]}, obs)
            if not ok:
                broke = True
                break

            messages.append({
                "role": "tool",
                "tool_call_id": tc["id"],
                "content": obs,
            })

        if broke:
            break

    final_tokens = sum(estimate_tokens(m.get("content") or "") for m in messages)

    return {
        "answer": answer or "（未完成）",
        "steps": step + 1,
        "tool_calls": len(tool_calls),
        "peak_tokens": peak_tokens,
        "final_tokens": final_tokens,
        "elapsed": round(time.time() - t0, 2),
    }


# ═══════════════════════════════════════════════════════════════════════════
# 方式 B：主 Agent + 子 Agent
# ═══════════════════════════════════════════════════════════════════════════
def run_sub_agent(task, max_steps=5):
    """
    子 Agent：独立上下文，跑完只回传结论。

    这是关键——子 Agent 的 messages 用完就丢。
    """
    messages = [{"role": "user", "content": task}]
    guard = AgentGuard(max_steps=max_steps)

    peak = 0

    for step in range(max_steps):
        cur = sum(estimate_tokens(m.get("content") or "") for m in messages)
        peak = max(peak, cur)

        result = call_model(messages, tools=TOOLS, max_tokens=300, provider=_PROVIDER)

        if result["finish_reason"] != "tool_calls" or not result["tool_calls"]:
            return {
                "conclusion": result["content"],
                "steps": step + 1,
                "peak_tokens": peak,
            }

        messages.append({
            "role": "assistant",
            "content": result["content"],
            "tool_calls": [
                {"id": tc["id"], "type": "function",
                 "function": {"name": tc["name"], "arguments": tc["args"]}}
                for tc in result["tool_calls"]
            ],
        })

        broke = False
        for tc in result["tool_calls"]:
            obs = fake_execute(tc["name"], tc["args"])
            ok, reason = guard.check(step, {"name": tc["name"], "args": tc["args"]}, obs)
            if not ok:
                broke = True
                break
            messages.append({
                "role": "tool",
                "tool_call_id": tc["id"],
                "content": obs,
            })

        if broke:
            break

    return {"conclusion": "（子任务未完成）", "steps": max_steps, "peak_tokens": peak}


def run_master_agent(sub_tasks, final_question):
    """
    主 Agent：派活给子 Agent，然后汇总。

    主 Agent 的上下文只包含：
        - 每个子 Agent 的结论
        - 最终汇总问题
    """
    t0 = time.time()
    conclusions = []
    sub_stats = []

    print()
    print("  【派活阶段】")

    for i, task in enumerate(sub_tasks, 1):
        print()
        print("    子 Agent %d：%s" % (i, task))
        r = run_sub_agent(task)
        print("      结论：%s" % r["conclusion"][:80])
        print("      用了 %d 步，峰值上下文 %d token" % (r["steps"], r["peak_tokens"]))

        conclusions.append({
            "task": task,
            "conclusion": r["conclusion"],
        })
        sub_stats.append(r)

    # ---- 汇总阶段 ----
    print()
    print("  【汇总阶段】")

    summary_prompt = (
        "以下是三个子任务的调查结论：\n\n"
        + "\n\n".join("【%d】%s\n结论：%s" % (i + 1, c["task"], c["conclusion"])
                     for i, c in enumerate(conclusions))
        + "\n\n问题：%s" % final_question
    )

    master_messages = [{"role": "user", "content": summary_prompt}]
    master_tokens = sum(estimate_tokens(m.get("content") or "") for m in master_messages)

    result = call_model(master_messages, tools=None, max_tokens=400, provider=_PROVIDER)

    return {
        "answer": result["content"],
        "sub_agents": len(sub_tasks),
        "sub_stats": sub_stats,
        "master_tokens": master_tokens,
        "elapsed": round(time.time() - t0, 2),
    }


# ═══════════════════════════════════════════════════════════════════════════
def main():
    global _PROVIDER

    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", default=None,
                        help="local / dashscope（默认读 config.ini）")
    args = parser.parse_args()
    _PROVIDER = args.provider
    ok, msg = check_service, load_config(_PROVIDER)
    if not ok:
        print("❌ %s" % msg)
        return 1

    print("=" * 76)
    print("实验 9-3：子智能体")
    print("=" * 76)
    print()
    print("任务：调研三部动漫，找出制作作品最多的公司")
    print()

    # ---- 方式 A：单 Agent ----
    print("=" * 76)
    print("方式 A：单 Agent 一口气做")
    print("=" * 76)

    single = run_single_agent(
        "《葬送的芙莉莲》《孤独摇滚》《进击的巨人》这三部动漫分别是哪个公司做的？"
        "谁的制作公司做的作品最多？请给出答案。"
    )

    print()
    print("  回答：%s" % single["answer"][:150])
    print("  步数：%d" % single["steps"])
    print("  工具调用：%d 次" % single["tool_calls"])
    print("  峰值上下文：%d token" % single["peak_tokens"])
    print("  最终上下文：%d token" % single["final_tokens"])
    print("  耗时：%.1f 秒" % single["elapsed"])

    # ---- 方式 B：主+子 ----
    print()
    print("=" * 76)
    print("方式 B：主 Agent + 3 个子 Agent")
    print("=" * 76)

    master = run_master_agent(
        sub_tasks=[
            "查《葬送的芙莉莲》的制作公司和播出年份",
            "查《孤独摇滚》的制作公司和播出年份",
            "查《进击的巨人》的制作公司和播出年份",
        ],
        final_question="这三部动漫哪部的制作公司做的作品最多？请给出答案。",
    )

    print()
    print("  汇总回答：%s" % master["answer"][:150])
    print("  子 Agent 数：%d" % master["sub_agents"])
    print("  主 Agent 上下文：%d token" % master["master_tokens"])
    print("  总耗时：%.1f 秒" % master["elapsed"])

    # ---- 对比 ----
    print()
    print("=" * 76)
    print("对比")
    print("=" * 76)
    print()

    sub_peak_sum = sum(s["peak_tokens"] for s in master["sub_stats"])
    sub_total_steps = sum(s["steps"] for s in master["sub_stats"])

    print("%-26s %-14s %-14s" % ("指标", "单 Agent", "主+子 Agent"))
    print("-" * 76)
    print("%-26s %-14d %-14s" % (
        "主/总上下文峰值(token)", single["peak_tokens"],
        "%d（主）" % master["master_tokens"]))
    print("%-26s %-14s %-14d" % (
        "子 Agent 峰值合计", "—", sub_peak_sum))
    print("%-26s %-14d %-14d" % (
        "总步数", single["steps"], sub_total_steps))
    print("%-26s %-14.1f %-14.1f" % (
        "总耗时(秒)", single["elapsed"], master["elapsed"]))

    print()
    print("=" * 76)
    print("结论")
    print("=" * 76)
    print()

    saved = single["peak_tokens"] - master["master_tokens"]
    saved_pct = 100 * saved / single["peak_tokens"] if single["peak_tokens"] else 0

    print("  主 Agent 上下文：%d → %d token（省 %.0f%%）" % (
        single["peak_tokens"], master["master_tokens"], saved_pct))
    print()

    if saved_pct > 30:
        print("  ✅ 子 Agent 显著降低了主 Agent 的上下文压力")
        print("     代价：子 Agent 自己也有上下文（峰值合计 %d token）" % sub_peak_sum)
        print("     但这些上下文用完就丢，不累积")
    else:
        print("  ⚠️ 节省不明显，可能任务规模还不够大")

    print()
    print("  关键区别：")
    print("    · 单 Agent：上下文只增不减（峰值 = 最终）")
    print("    · 主+子：主上下文只含结论，子上下文用完即丢")

    # ---- 保存 ----
    out_dir = os.path.abspath(os.path.join(HERE, "..", "结果"))
    os.makedirs(out_dir, exist_ok=True)
    _eff_provider = _PROVIDER or load_config()["provider"]
    _suffix = "_" + _eff_provider
    prefix_name = "exp3_subagent"
    out = _unique_out(out_dir, "exp3_subagent", _eff_provider)
    with open(out, "w", encoding="utf-8") as f:
        json.dump({
            "experiment": "exp3_sub_agent",
            "provider": _eff_provider,
            "single": single,
            "master": master,
            "comparison": {
                "single_peak": single["peak_tokens"],
                "master_tokens": master["master_tokens"],
                "saved_pct": round(saved_pct, 1),
                "sub_peak_sum": sub_peak_sum,
            },
        }, f, ensure_ascii=False, indent=2)

    print()
    print("结果已保存：%s" % out)
    # 把控制台输出另存一份到 run.log
    try:
        import subprocess as _sp
        _log = os.path.join(os.path.dirname(out), "run.log")
        with open(_log, "w", encoding="utf-8") as _f:
            _f.write("provider=%s\n" % _eff_provider)
            _f.write("experiment=%s\n" % prefix_name)
            _f.write("result_file=%s\n" % out)
    except Exception:
        pass
    print()

    return 0


if __name__ == "__main__":
    sys.exit(main())