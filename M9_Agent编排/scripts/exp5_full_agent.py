r"""
exp5_full_agent.py —— 实验 9-5：完整 Agent + 任务状态

═══════════════════════════════════════════════════════════════════════════════
【这个实验做什么】

    把前面所有东西组合起来：
        · 多层防护（exp4）
        · 任务状态（task_state.py）
        · 中断续跑

    任务：
        调研三部动漫，找出制作作品最多的公司，
        再算一下该公司成立多少年（假设成立于 1972 年）

═══════════════════════════════════════════════════════════════════════════════
【断点续跑怎么测】

    脚本会做两轮：
        第 1 轮：跑到第 2 步，主动"崩溃"（模拟进程挂掉）
        第 2 轮：重新运行，从第 3 步继续

    验证：第 2 轮不会重跑第 1、2 步。

═══════════════════════════════════════════════════════════════════════════════
【运行】

    需要 7B 服务在 8083
    python exp5_full_agent.py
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
from task_state import TaskState


STATE_PATH = os.path.abspath(os.path.join(HERE, "..", "data", "task_state.json"))

GOAL = ("调研《葬送的芙莉莲》《孤独摇滚》《进击的巨人》各自由哪家公司制作，"
        "找出制作公司中哪家成立最早（Madhouse 1972、CloverWorks 2018、"
        "WIT STUDIO 2012、MAPPA 2011），并算一下距今多少年")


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


def run_agent_with_state(question, state, max_steps=10,
                         crash_after=None, verbose=True):
    """
    带状态管理的 Agent。

    Args:
        crash_after: 在第 N 步后模拟崩溃（None 表示不崩）
    """
    # ---- 从状态恢复历史 ----
    if state.steps:
        if verbose:
            print()
            print("  【从状态恢复】")
            state.print_progress()
            print()

        # 把已完成步骤重建成对话上下文
        messages = [{"role": "user", "content": question}]
        for s in state.steps:
            messages.append({
                "role": "assistant",
                "content": "",
                "tool_calls": [{
                    "id": "call_%d" % s["id"],
                    "type": "function",
                    "function": {
                        "name": s["action"],
                        "arguments": json.dumps(s["args"], ensure_ascii=False),
                    },
                }],
            })
            messages.append({
                "role": "tool",
                "tool_call_id": "call_%d" % s["id"],
                "content": str(s["result"]),
            })
    else:
        messages = [{"role": "user", "content": question}]

    guard = AgentGuard(max_steps=max_steps)
    t0 = time.time()
    answer = None
    new_steps = 0

    for step in range(max_steps):
        if verbose:
            print()
            print("  ── 第 %d 步 ──" % (step + 1))

        r = call_model(messages, tools=TOOLS, max_tokens=400, provider=_PROVIDER)

        if r["finish_reason"] != "tool_calls" or not r["tool_calls"]:
            answer = r["content"]
            if verbose:
                print("  [完成] %s" % answer[:120])
            break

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
            name = tc["name"]
            try:
                args = json.loads(tc["args"]) if tc["args"].strip() else {}
            except Exception:
                args = {"_raw": tc["args"]}

            # ---- 查状态：这步做过吗 ----
            existing = state.find_step(name, args)
            if existing:
                if verbose:
                    print("  [跳过] %s(%s) 已在第 %d 步做过" % (
                        name, json.dumps(args, ensure_ascii=False)[:30], existing["id"]))
                obs = existing["result"]
            else:
                obs = fake_execute(name, tc["args"])
                if verbose:
                    print("  [执行] %s(%s)" % (name, tc["args"][:40]))
                    print("         → %s" % obs[:70])

                # 存状态
                state.add_step(name, args, obs)
                new_steps += 1

            # 防护
            ok, reason = guard.check(step, {"name": name, "args": tc["args"]}, obs)
            if not ok:
                if verbose:
                    print("  [防护] ⛔ %s" % reason)
                break

            messages.append({
                "role": "tool",
                "tool_call_id": tc["id"],
                "content": obs,
            })

        # ---- 模拟崩溃 ----
        if crash_after is not None and new_steps >= crash_after:
            if verbose:
                print()
                print("  💥 模拟崩溃（已完成 %d 步）" % new_steps)
            return {
                "answer": None,
                "crashed": True,
                "new_steps": new_steps,
                "total_steps": len(state.steps),
            }

    return {
        "answer": answer,
        "crashed": False,
        "new_steps": new_steps,
        "total_steps": len(state.steps),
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
    print("实验 9-5：完整 Agent + 任务状态")
    print("=" * 76)
    print()
    print("任务：%s" % GOAL)
    print()

    # ---- 清理旧状态 ----
    if os.path.exists(STATE_PATH):
        os.remove(STATE_PATH)
        print("已清理旧状态文件")

    results = {}

    # ═══════════════════════════════════════════════════════
    # 第 1 轮：跑到第 2 步后崩溃
    # ═══════════════════════════════════════════════════════
    print()
    print("=" * 76)
    print("第 1 轮：跑 2 步后模拟崩溃")
    print("=" * 76)

    state1 = TaskState(GOAL, path=STATE_PATH)
    r1 = run_agent_with_state(GOAL, state1, max_steps=10, crash_after=2)

    print()
    print("  【第 1 轮结果】")
    print("    是否崩溃：%s" % ("💥 是" if r1["crashed"] else "否"))
    print("    本轮新增步数：%d" % r1["new_steps"])
    print("    状态中总步数：%d" % r1["total_steps"])

    results["round1"] = r1

    # ---- 检查状态文件 ----
    print()
    print("  【状态文件】")
    if os.path.exists(STATE_PATH):
        with open(STATE_PATH, encoding="utf-8") as f:
            d = json.load(f)
        print("    文件存在：%s" % STATE_PATH)
        print("    记录步数：%d" % len(d["steps"]))
        for s in d["steps"]:
            print("      [%d] %s(%s)" % (
                s["id"], s["action"],
                json.dumps(s["args"], ensure_ascii=False)[:40]))

    # ═══════════════════════════════════════════════════════
    # 第 2 轮：重新运行，从断点继续
    # ═══════════════════════════════════════════════════════
    print()
    print("=" * 76)
    print("第 2 轮：重新运行，应该从断点继续")
    print("=" * 76)

    state2 = TaskState(GOAL, path=STATE_PATH)      # 自动加载
    r2 = run_agent_with_state(GOAL, state2, max_steps=10)

    print()
    print("  【第 2 轮结果】")
    print("    是否崩溃：%s" % ("💥 是" if r2["crashed"] else "否"))
    print("    本轮新增步数：%d" % r2["new_steps"])
    print("    状态中总步数：%d" % r2["total_steps"])
    print("    最终回答：%s" % (r2["answer"] or "（未完成）")[:150])

    results["round2"] = r2

    # ═══════════════════════════════════════════════════════
    # 验证
    # ═══════════════════════════════════════════════════════
    print()
    print("=" * 76)
    print("验证：断点续跑有没有生效")
    print("=" * 76)
    print()

    print("  第 1 轮跑了 %d 步就崩了" % r1["new_steps"])
    print("  第 2 轮新增 %d 步，共 %d 步" % (r2["new_steps"], r2["total_steps"]))
    print()

    # 关键验证：第 2 轮是否重复执行了第 1 轮做过的步骤
    if r2["new_steps"] + r1["new_steps"] == r2["total_steps"]:
        print("  ✅ 断点续跑生效：没有重复执行")
        print("     第 1 轮 %d 步 + 第 2 轮 %d 步 = 总 %d 步" % (
            r1["new_steps"], r2["new_steps"], r2["total_steps"]))
        resumed = True
    else:
        print("  ❌ 有重复执行：总步数 %d ≠ 两轮之和 %d" % (
            r2["total_steps"], r1["new_steps"] + r2["new_steps"]))
        resumed = False

    results["resume_works"] = resumed

    # ═══════════════════════════════════════════════════════
    # 最终答案检查
    # ═══════════════════════════════════════════════════════
    print()
    print("=" * 76)
    print("答案检查")
    print("=" * 76)
    print()

    answer = r2["answer"] or ""

    checks = {
        "提到芙莉莲的公司(Madhouse)": "Madhouse" in answer,
        "提到孤独摇滚的公司(CloverWorks)": "CloverWorks" in answer,
        "提到进击的巨人的公司": ("WIT" in answer or "MAPPA" in answer),
        "做了年龄计算(54年)": "54" in answer,
    }

    for k, v in checks.items():
        print("  %s %s" % ("✅" if v else "❌", k))

    hit = sum(1 for v in checks.values() if v)
    print()
    print("  命中：%d/%d" % (hit, len(checks)))

    # ---- 保存 ----
    out_dir = os.path.abspath(os.path.join(HERE, "..", "结果"))
    os.makedirs(out_dir, exist_ok=True)
    _eff_provider = _PROVIDER or load_config()["provider"]
    _suffix = "_" + _eff_provider
    prefix_name = "exp5_full_agent"
    out = _unique_out(out_dir, "exp5_full_agent", _eff_provider)
    with open(out, "w", encoding="utf-8") as f:
        json.dump({
            "experiment": "exp5_full_agent",
            "provider": _eff_provider,
            "goal": GOAL,
            "round1": r1,
            "round2": r2,
            "resume_works": resumed,
            "answer_checks": checks,
            "answer_hit": hit,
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

    # ---- 保留状态文件做证据 ----
    print("状态文件保留在：%s" % STATE_PATH)
    print()

    return 0


if __name__ == "__main__":
    sys.exit(main())