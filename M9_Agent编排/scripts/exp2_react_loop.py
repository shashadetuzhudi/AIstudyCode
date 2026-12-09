r"""
exp2_react_loop.py —— 实验 9-2：ReAct 循环

═══════════════════════════════════════════════════════════════════════════════
【这个实验做什么】

    用显式的 Thought/Action 格式，和 exp1（原生 tool_calls）做对比。

    核心问题：
        ReAct 比原生 tool_calls 更好还是更差？
        （多步能力、格式稳定性、token 成本）

═══════════════════════════════════════════════════════════════════════════════
【ReAct 的关键差异】

    exp1（原生）：
        模型输出 {"tool_calls": [...]}
        → 引擎解析，不会失败
        → 但看不到"为什么"

    exp2（ReAct）：
        模型输出 "Thought: ... Action: ..."
        → 自己解析，可能失败
        → 但能看到推理过程

═══════════════════════════════════════════════════════════════════════════════
【运行】

    需要 7B 服务在 8083
    python exp2_react_loop.py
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
from react_parser import build_react_prompt, parse_react_output


# ═══════════════════════════════════════════════════════════════════════════
# 用同样的 5 个任务（和 exp1 一样）
# ═══════════════════════════════════════════════════════════════════════════
TASKS = [
    {
        "id": "T1",
        "q": "帮我算 15 乘 4，现在几点了",
        "expect_keywords": ["60", "点"],
    },
    {
        "id": "T2",
        "q": "查一下《葬送的芙莉莲》的制作公司",
        "expect_keywords": ["Madhouse"],
    },
    {
        "id": "T3",
        "q": "《葬送的芙莉莲》是哪年播出的？算一下距今多少年",
        "expect_keywords": ["2023", "3"],
    },
    {
        "id": "T4",
        "q": "《进击的巨人》和《咒术回战》分别是哪个公司做的",
        "expect_keywords": ["WIT", "MAPPA"],
    },
    {
        "id": "T5",
        "q": "《葬送的芙莉莲》《孤独摇滚》《进击的巨人》这三部，"
             "哪部的制作公司做的作品最多？",
        "expect_keywords": ["MAPPA", "WIT"],
    },
]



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
    """粗略估 token。"""
    if not text:
        return 0
    han = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    return int(han + (len(text) - han) / 4) + 10


def run_react(question, tools, max_steps=10, verbose=True):
    """
    跑一个 ReAct 循环。

    流程：
        ① 拼提示词
        ② 调模型（不带 tools 参数，纯文本）
        ③ 解析输出
        ④ 如果是 Action → 执行 → 把 Observation 拼进对话 → 回到 ②
        ⑤ 如果是 Final Answer → 结束
    """
    system, user = build_react_prompt(question, tools)

    # 对话历史（纯文本，不用 role:tool）
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]

    guard = AgentGuard(max_steps=max_steps)
    all_calls = []
    parse_failures = 0
    t_start = time.time()
    answer = None
    stopped_by = None
    total_prompt_tokens = 0

    for step in range(max_steps):
        if verbose:
            print()
            print("  ── 第 %d 步 ──" % (step + 1))

        # 调模型（不带 tools，纯文本 ReAct）
        result = call_model(messages, tools=None, max_tokens=400, provider=_PROVIDER)
        text = result["content"]

        # 统计 token
        total_prompt_tokens += sum(estimate_tokens(m["content"]) for m in messages)

        if verbose:
            print("  [模型输出]")
            for line in text.split("\n")[:6]:
                if line.strip():
                    print("    %s" % line[:90])

        # 解析
        parsed = parse_react_output(text, tool_names=[t["function"]["name"] for t in tools])

        # ---- Final Answer ----
        if parsed["type"] == "final":
            answer = parsed["content"]
            if verbose:
                print("  [完成] %s" % answer[:100])
            break

        # ---- 解析失败 ----
        if parsed["type"] == "unknown":
            parse_failures += 1
            if verbose:
                print("  [解析失败] %s" % parsed.get("reason", ""))

            # 给它一次纠正机会
            messages.append({"role": "assistant", "content": text})
            messages.append({
                "role": "user",
                "content": "格式不对。请严格按格式输出：\nThought: ...\nAction: 工具名\n"
                           "Action Input: {...json...}\n或者如果已完成：\nFinal Answer: ...",
            })

            if parse_failures >= 3:
                stopped_by = "解析连续失败"
                break
            continue

        # ---- Action ----
        if parsed["type"] == "action":
            name = parsed["name"]
            args = parsed["args"]

            if verbose:
                print("  [Action] %s(%s)" % (name, args[:50]))

            # 执行
            obs = fake_execute(name, args)

            if verbose:
                print("  [Observation] %s" % obs[:80])

            all_calls.append({"name": name, "args": args, "result": obs})

            # 防护检查
            ok, reason = guard.check(step, {"name": name, "args": args}, obs)
            if not ok:
                stopped_by = reason
                if verbose:
                    print("  [防护] ⛔ %s" % reason)
                break

            # 把 Action 和 Observation 拼进对话
            messages.append({"role": "assistant", "content": text})
            messages.append({"role": "user", "content": "Observation: %s" % obs})

    return {
        "answer": answer or "（未完成）",
        "steps": step + 1 if "step" in dir() else 0,
        "tool_calls": all_calls,
        "parse_failures": parse_failures,
        "elapsed": round(time.time() - t_start, 2),
        "stopped_by": stopped_by,
        "prompt_tokens": total_prompt_tokens,
    }


def check_answer(answer, keywords):
    hits = [k for k in keywords if k in answer]
    return {
        "hits": hits,
        "missing": [k for k in keywords if k not in answer],
        "score": round(100 * len(hits) / len(keywords)) if keywords else 0,
    }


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
    print("实验 9-2：ReAct 循环")
    print("=" * 76)
    print()
    print("模型：7B @ %s" % BASE_URL)
    print("方式：纯文本 ReAct（Thought/Action/Observation）")
    print("最大步数：10")
    print()

    results = []

    for task in TASKS:
        print()
        print("=" * 76)
        print("[%s] %s" % (task["id"], task["q"]))
        print("=" * 76)

        r = run_react(task["q"], TOOLS, max_steps=10, verbose=True)

        print()
        print("  【结果】")
        print("    回答：%s" % r["answer"][:150])
        print("    步数：%d" % r["steps"])
        print("    工具调用：%d 次" % len(r["tool_calls"]))
        print("    解析失败：%d 次" % r["parse_failures"])
        print("    耗时：%.1f 秒" % r["elapsed"])
        print("    累计 prompt token：%d" % r["prompt_tokens"])

        if r["stopped_by"]:
            print("    ⛔ 停止：%s" % r["stopped_by"])

        chk = check_answer(r["answer"], task["expect_keywords"])
        print("    关键词：%d/%d %s" % (
            len(chk["hits"]), len(task["expect_keywords"]),
            "✅" if not chk["missing"] else "缺 %s" % ",".join(chk["missing"])))

        results.append({
            "id": task["id"],
            "question": task["q"],
            "answer": r["answer"],
            "steps": r["steps"],
            "tool_calls": [(tc["name"], tc["args"]) for tc in r["tool_calls"]],
            "parse_failures": r["parse_failures"],
            "elapsed": r["elapsed"],
            "prompt_tokens": r["prompt_tokens"],
            "stopped_by": r["stopped_by"],
            "keyword_score": chk["score"],
        })

    # ---- 汇总 ----
    print()
    print("=" * 76)
    print("ReAct 汇总")
    print("=" * 76)
    print()
    print("%-6s %-8s %-12s %-14s %-12s" % (
        "任务", "步数", "工具调用", "解析失败", "关键词"))
    print("-" * 76)

    for r in results:
        print("%-6s %-8d %-12d %-14d %-12s" % (
            r["id"], r["steps"], len(r["tool_calls"]),
            r["parse_failures"], "%d%%" % r["keyword_score"]))

    total_failures = sum(r["parse_failures"] for r in results)
    ok = sum(1 for r in results if r["keyword_score"] == 100)

    print("-" * 76)
    print("完全正确：%d/%d" % (ok, len(results)))
    print("解析失败总计：%d 次" % total_failures)
    print("平均步数：%.1f" % (sum(r["steps"] for r in results) / len(results)))
    print("平均 prompt token：%d" % (sum(r["prompt_tokens"] for r in results) // len(results)))

    # ---- 和 exp1 对比 ----
    print()
    print("=" * 76)
    print("对比：exp1（原生 tool_calls） vs exp2（ReAct）")
    print("=" * 76)
    print()

    p1 = os.path.abspath(os.path.join(HERE, "..", "结果", "exp1_native.json"))
    if os.path.exists(p1):
        with open(p1, encoding="utf-8") as f:
            exp1 = json.load(f)

        print("%-22s %-12s %-12s" % ("指标", "exp1 原生", "exp2 ReAct"))
        print("-" * 76)

        e1_ok = sum(1 for r in exp1["results"] if r["keyword_score"] == 100)
        e1_steps = sum(r["steps"] for r in exp1["results"]) / len(exp1["results"])

        print("%-22s %-12s %-12s" % (
            "完全正确",
            "%d/%d" % (e1_ok, len(exp1["results"])),
            "%d/%d" % (ok, len(results))))
        print("%-22s %-12s %-12s" % (
            "平均步数",
            "%.1f" % e1_steps,
            "%.1f" % (sum(r["steps"] for r in results) / len(results))))
        print("%-22s %-12s %-12s" % (
            "格式失败",
            "0（引擎解析）",
            "%d 次" % total_failures))
        print("%-22s %-12s %-12s" % (
            "平均 token",
            "（未统计）",
            "%d" % (sum(r["prompt_tokens"] for r in results) // len(results))))

        print()
        print("  结论：")
        if ok < e1_ok:
            print("    · ReAct 完成率更低（%d vs %d）" % (ok, e1_ok))
        elif ok == e1_ok:
            print("    · 完成率相同（%d）" % ok)
        else:
            print("    · ReAct 完成率更高（%d vs %d）" % (ok, e1_ok))

        if total_failures > 0:
            print("    · ReAct 有 %d 次格式解析失败 → 需要更严格的提示词" % total_failures)
            print("    · 原生 tool_calls 没有这个问题（引擎直接解析）")

        print()
        print("  实践建议：")
        if total_failures <= 2 and ok >= e1_ok:
            print("    · 7B 的 ReAct 格式还算稳，可以用")
        else:
            print("    · 7B 的 ReAct 格式不够稳")
            print("    · 多步任务建议用原生 tool_calls（更可靠）")
            print("    · 需要看推理过程时，可以在 system 里要求它先说明理由")

    # ---- 保存 ----
    out_dir = os.path.abspath(os.path.join(HERE, "..", "结果"))
    os.makedirs(out_dir, exist_ok=True)
    _eff_provider = _PROVIDER or load_config()["provider"]
    _suffix = "_" + _eff_provider
    prefix_name = "exp2_react"
    out = _unique_out(out_dir, "exp2_react", _eff_provider)
    with open(out, "w", encoding="utf-8") as f:
        json.dump({
            "experiment": "exp2_react_loop",
            "provider": _eff_provider,
            "results": results,
            "summary": {
                "correct": ok,
                "total": len(results),
                "parse_failures": total_failures,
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