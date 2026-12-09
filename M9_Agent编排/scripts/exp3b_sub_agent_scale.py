r"""
exp3b_sub_agent_scale.py —— 实验 9-3 补充：加大任务规模

═══════════════════════════════════════════════════════════════════════════════
【为什么需要这个补充实验】

    exp3 的任务太小：
        单 Agent 一次并行调 3 个工具就做完了（2 步、163 token）
        体现不出子 Agent 的价值

    真实场景里，子任务的"中间过程"会很长：
        · 每个子任务要查 3~5 次
        · 每次返回 200+ 字
        · 还要多轮推理

    这时单 Agent 的上下文才会爆。

═══════════════════════════════════════════════════════════════════════════════
【这个实验做什么】

    构造一个"中间过程很长"的任务：
        每个子任务要求查**多个动漫的详细信息**（不只是公司名）

    让单 Agent 的上下文真正累积起来，再对比子 Agent 的隔离效果。

═══════════════════════════════════════════════════════════════════════════════
【运行】

    需要 7B 服务在 8083
    python exp3b_sub_agent_scale.py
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
# 用"详细结果"模式——让工具返回更长的内容，模拟真实场景
# ═══════════════════════════════════════════════════════════════════════════
def detailed_execute(name, args_str):
    """工具返回更详细的假数据（模拟真实的检索结果长度）。"""
    try:
        args = json.loads(args_str) if isinstance(args_str, str) and args_str.strip() else {}
    except Exception:
        args = {}

    if name == "search_knowledge":
        q = args.get("query", "")

        db = {
            "芙莉莲": {
                "title": "《葬送的芙莉莲》",
                "company": "Madhouse",
                "year": 2023,
                "episodes": 28,
                "author": "山田钟人（原作）、阿部司（作画）",
                "synopsis": (
                    "勇者一行讨伐魔王成功后，精灵魔法使芙莉莲活了上千年，"
                    "而人类同伴只有几十年寿命。故事以「魔王讨伐后」为起点，"
                    "讲述芙莉莲重新理解人类情感的过程。"
                    "主要角色：芙莉莲（精灵魔法使，年龄超过千年，性格冷淡）、"
                    "菲伦（人类少女，芙莉莲的弟子，魔法天赋极高但性格别扭）、"
                    "修塔尔克（战士）、辛美尔（勇者）。"
                    "动画由 Madhouse 制作，2023 年 9 月播出，共 28 集。"
                ),
            },
            "孤独摇滚": {
                "title": "《孤独摇滚！》",
                "company": "CloverWorks",
                "year": 2022,
                "episodes": 12,
                "author": "滨路晶",
                "synopsis": (
                    "讲述极度社恐的女高中生后藤一里（绰号「波奇」）"
                    "因为机缘巧合加入乐队「结束乐队」，"
                    "在乐队活动中逐渐克服社交恐惧的成长故事。"
                    "乐队成员：后藤一里（吉他手，高中生）、伊地知虹夏（鼓手，队长）、"
                    "山田凉（贝斯手）、喜多郁代（主唱兼吉他手）。"
                    "动画由 CloverWorks 制作，2022 年 10 月播出，共 12 集。"
                ),
            },
            "进击的巨人": {
                "title": "《进击的巨人》",
                "company": "WIT STUDIO / MAPPA",
                "year": 2013,
                "episodes": 87,
                "author": "谏山创",
                "synopsis": (
                    "人类被巨人逼到高墙之内，主角艾伦目睹母亲被巨人吃掉后，"
                    "加入调查兵团誓要驱逐所有巨人。随着剧情推进，"
                    "逐步揭开巨人真相和世界格局。"
                    "三重墙：玛丽亚之墙（最外）、罗塞之墙（中间）、希娜之墙（最内）。"
                    "动画前三季由 WIT STUDIO 制作（2013-2019），"
                    "最终季由 MAPPA 接手（2020-2023），共 87 集。"
                ),
            },
            "咒术回战": {
                "title": "《咒术回战》",
                "company": "MAPPA",
                "year": 2020,
                "episodes": 47,
                "author": "芥见下下",
                "synopsis": (
                    "主角虎杖悠仁吞下特级咒物「两面宿傩的手指」后获得咒力，"
                    "加入东京咒术高专，与最强咒术师五条悟等人一起对抗咒灵。"
                    "五条悟的领域展开：「无量空处」。"
                    "动画由 MAPPA 制作，2020 年 10 月播出。"
                ),
            },
        }

        for key, info in db.items():
            if key in q:
                return json.dumps({"found": True, **info}, ensure_ascii=False)

        return json.dumps({"found": False, "message": "未找到"}, ensure_ascii=False)

    return fake_execute(name, args_str)


# ═══════════════════════════════════════════════════════════════════════════
def run_single(question, max_steps=15):
    """单 Agent：所有详细结果都进同一个上下文。"""
    messages = [{"role": "user", "content": question}]
    guard = AgentGuard(max_steps=max_steps)

    t0 = time.time()
    peak = 0
    answer = None

    for step in range(max_steps):
        cur = sum(estimate_tokens(m.get("content") or "") for m in messages)
        peak = max(peak, cur)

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
            obs = detailed_execute(tc["name"], tc["args"])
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

    return {
        "answer": answer or "（未完成）",
        "steps": step + 1,
        "peak_tokens": peak,
        "final_tokens": sum(estimate_tokens(m.get("content") or "") for m in messages),
        "elapsed": round(time.time() - t0, 2),
    }


def run_sub(task, max_steps=6):
    """子 Agent：独立上下文，只回传结论。"""
    messages = [{"role": "user", "content": task}]
    guard = AgentGuard(max_steps=max_steps)
    peak = 0

    for step in range(max_steps):
        cur = sum(estimate_tokens(m.get("content") or "") for m in messages)
        peak = max(peak, cur)

        r = call_model(messages, tools=TOOLS, max_tokens=300, provider=_PROVIDER)

        if r["finish_reason"] != "tool_calls" or not r["tool_calls"]:
            return {
                "conclusion": r["content"],
                "steps": step + 1,
                "peak_tokens": peak,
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

        broke = False
        for tc in r["tool_calls"]:
            obs = detailed_execute(tc["name"], tc["args"])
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

    return {"conclusion": "（未完成）", "steps": max_steps, "peak_tokens": peak}


def run_master(sub_tasks, final_q):
    """主 Agent：派活 + 汇总。"""
    t0 = time.time()
    conclusions = []
    stats = []

    print()
    print("  【派活阶段】")

    for i, task in enumerate(sub_tasks, 1):
        print()
        print("    子 Agent %d：%s" % (i, task[:50]))
        r = run_sub(task)
        print("      用了 %d 步，峰值 %d token" % (r["steps"], r["peak_tokens"]))
        print("      结论：%s" % r["conclusion"][:80])

        conclusions.append(r["conclusion"])
        stats.append(r)

    print()
    print("  【汇总阶段】")

    prompt = (
        "以下是三个子任务的调查结论：\n\n"
        + "\n\n".join("【%d】%s" % (i + 1, c) for i, c in enumerate(conclusions))
        + "\n\n问题：%s" % final_q
    )

    master_msgs = [{"role": "user", "content": prompt}]
    master_tok = sum(estimate_tokens(m["content"]) for m in master_msgs)

    r = call_model(master_msgs, tools=None, max_tokens=400, provider=_PROVIDER)

    return {
        "answer": r["content"],
        "master_tokens": master_tok,
        "sub_stats": stats,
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
    print("实验 9-3 补充：加大任务规模")
    print("=" * 76)
    print()
    print("与 exp3 的区别：工具返回的是【详细信息】（200+ 字/篇）")
    print("模拟真实场景里检索结果的长度")
    print()

    # ---- 单 Agent ----
    print("=" * 76)
    print("方式 A：单 Agent")
    print("=" * 76)

    single = run_single(
        "请详细调研《葬送的芙莉莲》《孤独摇滚》《进击的巨人》三部动漫，"
        "分别说出：制作公司、播出年份、主要角色。"
        "最后总结哪部作品的角色最多。"
    )

    print()
    print("  回答：%s" % single["answer"][:200])
    print("  步数：%d" % single["steps"])
    print("  峰值上下文：%d token" % single["peak_tokens"])
    print("  最终上下文：%d token" % single["final_tokens"])
    print("  耗时：%.1f 秒" % single["elapsed"])

    # ---- 主+子 ----
    print()
    print("=" * 76)
    print("方式 B：主 + 3 子 Agent")
    print("=" * 76)

    master = run_master(
        sub_tasks=[
            "详细调研《葬送的芙莉莲》：制作公司、播出年份、主要角色",
            "详细调研《孤独摇滚》：制作公司、播出年份、主要角色",
            "详细调研《进击的巨人》：制作公司、播出年份、主要角色",
        ],
        final_q="这三部作品哪部的角色最多？请总结。",
    )

    print()
    print("  汇总回答：%s" % master["answer"][:200])
    print("  主 Agent 上下文：%d token" % master["master_tokens"])
    print("  总耗时：%.1f 秒" % master["elapsed"])

    # ---- 对比 ----
    print()
    print("=" * 76)
    print("对比")
    print("=" * 76)
    print()

    sub_peak = sum(s["peak_tokens"] for s in master["sub_stats"])
    saved = single["peak_tokens"] - master["master_tokens"]
    saved_pct = 100 * saved / single["peak_tokens"] if single["peak_tokens"] else 0

    print("%-28s %-16s %-16s" % ("指标", "单 Agent", "主+子 Agent"))
    print("-" * 76)
    print("%-28s %-16d %-16s" % (
        "主 Agent 上下文峰值", single["peak_tokens"],
        "%d" % master["master_tokens"]))
    print("%-28s %-16s %-16d" % (
        "子 Agent 峰值合计", "—", sub_peak))
    print("%-28s %-16d %-16d" % (
        "总步数", single["steps"],
        sum(s["steps"] for s in master["sub_stats"])))
    print("%-28s %-16.1f %-16.1f" % (
        "总耗时(秒)", single["elapsed"], master["elapsed"]))

    print()
    print("=" * 76)
    print("结论")
    print("=" * 76)
    print()

    print("  主 Agent 上下文：%d → %d token" % (
        single["peak_tokens"], master["master_tokens"]))
    print("  节省：%d token（%.0f%%）" % (saved, saved_pct))
    print()

    if saved_pct > 40:
        print("  ✅ 子 Agent 显著降低了主上下文压力")
        print()
        print("  为什么这次有效（而 exp3 没有）：")
        print("    · exp3：工具返回 30 字 → 单 Agent 上下文只累积 163 token")
        print("    · exp3b：工具返回 200+ 字 → 单 Agent 上下文累积到 %d token" % single["peak_tokens"])
        print()
        print("  → 子 Agent 的价值取决于【中间过程有多长】")
    elif saved_pct > 20:
        print("  ✓ 有一定效果，任务规模越大效果越明显")
    else:
        print("  ⚠️ 节省仍不明显")

    print()
    print("  代价：")
    print("    · 总步数从 %d 增加到 %d" % (
        single["steps"], sum(s["steps"] for s in master["sub_stats"])))
    print("    · 总耗时从 %.0f 秒增加到 %.0f 秒" % (
        single["elapsed"], master["elapsed"]))
    print("    · 因为子 Agent 是串行跑的（可以并行优化）")

    # ---- 保存 ----
    out_dir = os.path.abspath(os.path.join(HERE, "..", "结果"))
    os.makedirs(out_dir, exist_ok=True)
    _eff_provider = _PROVIDER or load_config()["provider"]
    _suffix = "_" + _eff_provider
    prefix_name = "exp3b_subagent_scale"
    out = _unique_out(out_dir, "exp3b_subagent_scale", _eff_provider)
    with open(out, "w", encoding="utf-8") as f:
        json.dump({
            "experiment": "exp3b_sub_agent_scale",
            "provider": _eff_provider,
            "single": single,
            "master": master,
            "comparison": {
                "single_peak": single["peak_tokens"],
                "master_tokens": master["master_tokens"],
                "saved": saved,
                "saved_pct": round(saved_pct, 1),
                "sub_peak_sum": sub_peak,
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