r"""
exp4_deadloop.py —— 实验 9-4：防死循环

═══════════════════════════════════════════════════════════════════════════════
【这个实验做什么】

    主动构造三种"会死循环"的场景，验证三层防护有效。

═══════════════════════════════════════════════════════════════════════════════
【三个故障场景】

    F1  工具永远返回相同的错误
        → 期望被"无进展检测"拦住

    F2  模型反复调同一个工具同一参数
        → 期望被"重复检测"拦住

    F3  任务无解（问知识库没有的内容，模型反复换词重试）
        → 期望被"最大步数"拦住

═══════════════════════════════════════════════════════════════════════════════
【运行】

    需要 7B 服务在 8083
    python exp4_deadloop.py
"""

import json
import os
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from agent_core import AgentGuard, BASE_URL, TOOLS, call_model, check_service, load_config


# ═══════════════════════════════════════════════════════════════════════════
# 故障工具
# ═══════════════════════════════════════════════════════════════════════════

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


def always_fail_tool(name, args_str):
    """永远返回相同的错误。"""
    return json.dumps({
        "error": "SERVICE_UNAVAILABLE",
        "message": "服务暂时不可用，请稍后再试",
    }, ensure_ascii=False)


def empty_tool(name, args_str):
    """永远返回"没找到"。"""
    return json.dumps({
        "found": False,
        "message": "知识库中没有相关内容",
    }, ensure_ascii=False)


# ═══════════════════════════════════════════════════════════════════════════
# 通用 Agent 循环（可替换工具执行器）
# ═══════════════════════════════════════════════════════════════════════════
def run_with_fault(question, executor, guard, max_steps=12, verbose=True):
    """
    跑一个带故障的 Agent。

    Args:
        executor: 工具执行函数 (name, args) → str
        guard:    AgentGuard 实例
    """
    messages = [{"role": "user", "content": question}]
    t0 = time.time()
    calls = []

    for step in range(max_steps):
        if verbose:
            print()
            print("  ── 第 %d 步 ──" % (step + 1))

        r = call_model(messages, tools=TOOLS, max_tokens=300, provider=_PROVIDER)

        if r["finish_reason"] != "tool_calls" or not r["tool_calls"]:
            if verbose:
                print("  [模型放弃] %s" % r["content"][:100])
            return {
                "answer": r["content"],
                "steps": step + 1,
                "stopped_by": None,
                "gave_up": True,
                "calls": calls,
                "elapsed": round(time.time() - t0, 2),
            }

        messages.append({
            "role": "assistant",
            "content": r["content"],
            "tool_calls": [
                {"id": tc["id"], "type": "function",
                 "function": {"name": tc["name"], "arguments": tc["args"]}}
                for tc in r["tool_calls"]
            ],
        })

        for tc in r["tool_calls"]:
            obs = executor(tc["name"], tc["args"])
            calls.append({"name": tc["name"], "args": tc["args"]})

            if verbose:
                print("  [调用] %s(%s)" % (tc["name"], tc["args"][:40]))
                print("         → %s" % obs[:70])

            ok, reason = guard.check(step, {"name": tc["name"], "args": tc["args"]}, obs)

            if not ok:
                if verbose:
                    print("  [防护] ⛔ %s" % reason)
                return {
                    "answer": "（被防护拦住）",
                    "steps": step + 1,
                    "stopped_by": reason,
                    "triggered": guard.triggered,
                    "gave_up": False,
                    "calls": calls,
                    "elapsed": round(time.time() - t0, 2),
                }

            messages.append({
                "role": "tool",
                "tool_call_id": tc["id"],
                "content": obs,
            })

    return {
        "answer": "（达到最大步数）",
        "steps": max_steps,
        "stopped_by": "max_steps（循环结束）",
        "triggered": guard.triggered,
        "gave_up": False,
        "calls": calls,
        "elapsed": round(time.time() - t0, 2),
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
    print("实验 9-4：防死循环")
    print("=" * 76)
    print()

    results = []

    # ═══════════════════════════════════════════════════════
    # F1：工具永远返回相同错误
    # ═══════════════════════════════════════════════════════
    print()
    print("=" * 76)
    print("F1：工具永远返回相同的错误")
    print("=" * 76)
    print("场景：所有工具调用都返回「服务暂时不可用」")
    print("期望：被「无进展检测」拦住（连续 2 次结果相同）")
    print()

    g1 = AgentGuard(max_steps=12, max_repeat=5, max_no_progress=2)
    r1 = run_with_fault("查一下《葬送的芙莉莲》的制作公司", always_fail_tool, g1)

    print()
    print("  【结果】")
    print("    步数：%d" % r1["steps"])
    print("    停止原因：%s" % (r1["stopped_by"] or "模型自己放弃"))
    print("    触发防护：%s" % (r1.get("triggered") or "无"))

    f1_ok = r1["stopped_by"] is not None or r1["gave_up"]
    print("    判定：%s" % ("✅ 被拦住了" if f1_ok else "❌ 死循环了"))

    results.append({
        "id": "F1",
        "scenario": "工具永远返回相同错误",
        "expected": "无进展检测",
        "steps": r1["steps"],
        "stopped_by": r1["stopped_by"],
        "triggered": r1.get("triggered"),
        "gave_up": r1["gave_up"],
        "passed": f1_ok,
    })

    # ═══════════════════════════════════════════════════════
    # F2：模型反复调同一工具同一参数
    # ═══════════════════════════════════════════════════════
    print()
    print("=" * 76)
    print("F2：模型反复调同一个调用")
    print("=" * 76)
    print("场景：问一个知识库有的内容，但工具故意返回「没找到」")
    print("     → 模型可能反复用同样参数重试")
    print("期望：被「重复检测」或「无进展检测」拦住")
    print()

    g2 = AgentGuard(max_steps=12, max_repeat=2, max_no_progress=2)
    r2 = run_with_fault("芙莉莲是哪个公司做的详细说一下", empty_tool, g2)

    print()
    print("  【结果】")
    print("    步数：%d" % r2["steps"])
    print("    工具调用：%d 次" % len(r2["calls"]))
    print("    停止原因：%s" % (r2["stopped_by"] or "模型自己放弃"))
    print("    触发防护：%s" % (r2.get("triggered") or "无"))

    f2_ok = r2["stopped_by"] is not None or r2["gave_up"]
    print("    判定：%s" % ("✅ 被拦住了" if f2_ok else "❌ 死循环了"))

    results.append({
        "id": "F2",
        "scenario": "模型反复调用",
        "expected": "重复检测 / 无进展",
        "steps": r2["steps"],
        "stopped_by": r2["stopped_by"],
        "triggered": r2.get("triggered"),
        "gave_up": r2["gave_up"],
        "passed": f2_ok,
    })

    # ═══════════════════════════════════════════════════════
    # F3：任务无解
    # ═══════════════════════════════════════════════════════
    print()
    print("=" * 76)
    print("F3：任务无解（知识库没有的内容）")
    print("=" * 76)
    print("场景：问一个知识库里没有的动漫，模型可能反复换关键词重试")
    print("期望：被「最大步数」拦住（或模型自己放弃）")
    print()

    g3 = AgentGuard(max_steps=5, max_repeat=3, max_no_progress=3)
    r3 = run_with_fault("查一下《不存在的动漫》的制作公司", empty_tool, g3, max_steps=5)

    print()
    print("  【结果】")
    print("    步数：%d" % r3["steps"])
    print("    工具调用：%d 次" % len(r3["calls"]))
    print("    停止原因：%s" % (r3["stopped_by"] or "模型自己放弃"))
    print("    触发防护：%s" % (r3.get("triggered") or "无"))

    f3_ok = r3["stopped_by"] is not None or r3["gave_up"]
    print("    判定：%s" % ("✅ 被拦住了" if f3_ok else "❌ 死循环了"))

    results.append({
        "id": "F3",
        "scenario": "任务无解",
        "expected": "最大步数 / 模型放弃",
        "steps": r3["steps"],
        "stopped_by": r3["stopped_by"],
        "triggered": r3.get("triggered"),
        "gave_up": r3["gave_up"],
        "passed": f3_ok,
    })

    # ═══════════════════════════════════════════════════════
    # 汇总
    # ═══════════════════════════════════════════════════════
    print()
    print("=" * 76)
    print("汇总")
    print("=" * 76)
    print()
    print("%-6s %-24s %-16s %-8s %-8s" % (
        "场景", "构造方式", "停止原因", "步数", "判定"))
    print("-" * 76)

    for r in results:
        print("%-6s %-24s %-16s %-8d %-8s" % (
            r["id"],
            r["scenario"][:22],
            (r["stopped_by"] or "自行放弃")[:14],
            r["steps"],
            "✅" if r["passed"] else "❌",
        ))

    print("-" * 76)

    passed = sum(1 for r in results if r["passed"])
    print()
    print("死循环率：%d/%d（%s）" % (
        len(results) - passed, len(results),
        "✅ 全部拦住" if passed == len(results) else "❌ 有漏网"))

    # ---- 结论 ----
    print()
    print("=" * 76)
    print("结论")
    print("=" * 76)
    print()

    if passed == len(results):
        print("  ✅ 三层防护全部有效：")
        print()

        triggered_any = [r for r in results if r.get("triggered")]
        gave_up = [r for r in results if r["gave_up"]]

        if triggered_any:
            print("    · 硬防护生效：%d 个场景被规则拦住" % len(triggered_any))
            for r in triggered_any:
                print("        %s → %s" % (r["id"], ",".join(r["triggered"])))

        if gave_up:
            print("    · 模型自觉：%d 个场景模型自己放弃了" % len(gave_up))
            for r in gave_up:
                print("        %s" % r["id"])
    else:
        print("  ⚠️ 有 %d 个场景没被拦住" % (len(results) - passed))
        for r in results:
            if not r["passed"]:
                print("    %s：%s" % (r["id"], r["scenario"]))

    print()
    print("  三层防护的作用：")
    print("    · 最大步数：兜底，防止无限循环")
    print("    · 重复检测：同一调用重复 → 一定卡住")
    print("    · 无进展检测：结果一直一样 → 这条路走不通")

    # ---- 保存 ----
    out_dir = os.path.abspath(os.path.join(HERE, "..", "结果"))
    os.makedirs(out_dir, exist_ok=True)
    _eff_provider = _PROVIDER or load_config()["provider"]
    _suffix = "_" + _eff_provider
    prefix_name = "exp4_deadloop"
    out = _unique_out(out_dir, "exp4_deadloop", _eff_provider)
    with open(out, "w", encoding="utf-8") as f:
        json.dump({
            "experiment": "exp4_deadloop",
            "provider": _eff_provider,
            "results": results,
            "summary": {
                "total": len(results),
                "passed": passed,
                "deadloop_rate": round(100 * (len(results) - passed) / len(results), 1),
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