r"""
switch_provider.py —— 模型供应商测试脚本（M9）

═══════════════════════════════════════════════════════════════════════════════
【这个脚本做什么】

    验证配置是否可用，然后跑一个最小 Agent 测试。

    用途：
        · 填完 config.ini 后，先跑这个确认能通
        · 对比本地和云端的差异

═══════════════════════════════════════════════════════════════════════════════
【运行】

    # 用配置里的 default_provider
    python switch_provider.py

    # 指定供应商
    python switch_provider.py --provider dashscope
    python switch_provider.py --provider local

    # 两个都测，做对比
    python switch_provider.py --compare
"""

import argparse
import json
import os
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from agent_core import (AgentGuard, CONFIG_PATH, TOOLS, call_model,
                        check_service, fake_execute, load_config, run_agent)


# ═══════════════════════════════════════════════════════════════════════════
# 测试题
# ═══════════════════════════════════════════════════════════════════════════
TEST_QUESTIONS = [
    {
        "id": "S1",
        "q": "查一下《葬送的芙莉莲》的制作公司",
        "expect": ["Madhouse"],
    },
    {
        "id": "S2",
        "q": "《葬送的芙莉莲》是哪年播出的？算一下距今多少年",
        "expect": ["2023", "3"],
    },
]


def check(answer, keywords):
    hits = [k for k in keywords if k in answer]
    return {
        "hits": hits,
        "missing": [k for k in keywords if k not in answer],
        "score": round(100 * len(hits) / len(keywords)) if keywords else 0,
    }


def show_config(provider=None):
    """打印当前配置（隐藏 key）。"""
    try:
        cfg = load_config(provider)
    except Exception as e:
        print("❌ 配置读取失败：%s" % e)
        return None

    print("=" * 76)
    print("当前配置")
    print("=" * 76)
    print()
    print("  配置文件：%s" % CONFIG_PATH)
    print("  供应商：  %s" % cfg["provider"])
    print("  地址：    %s" % cfg["base_url"])
    print("  模型：    %s" % cfg["model"])
    print("  超时：    %d 秒" % cfg["timeout"])

    key = cfg["api_key"]
    if key:
        # 只显示前后几位，中间打码
        masked = key[:6] + "*" * max(0, len(key) - 10) + key[-4:] if len(key) > 12 else "***"
        print("  API Key： %s（已配置）" % masked)
    else:
        print("  API Key： （未配置）")
    print()

    return cfg


def run_tests(provider=None, verbose=True):
    """跑测试题。"""
    results = []

    for t in TEST_QUESTIONS:
        print()
        print("─" * 76)
        print("[%s] %s" % (t["id"], t["q"]))
        print("─" * 76)

        guard = AgentGuard(max_steps=8)
        try:
            r = run_agent(t["q"], tools=TOOLS, max_steps=8,
                          verbose=verbose, guard=guard, provider=provider)
        except Exception as e:
            print("  ❌ 失败：%s" % str(e)[:200])
            results.append({
                "id": t["id"],
                "question": t["q"],
                "error": str(e)[:300],
                "score": 0,
            })
            continue

        print()
        print("  回答：%s" % r["answer"][:150])
        print("  步数：%d  工具调用：%d  耗时：%.1f 秒" % (
            r["steps"], len(r["tool_calls"]), r["elapsed"]))

        chk = check(r["answer"], t["expect"])
        print("  关键词：%d/%d（%s）" % (
            len(chk["hits"]), len(t["expect"]),
            "✅" if not chk["missing"] else "缺 %s" % ",".join(chk["missing"])))

        results.append({
            "id": t["id"],
            "question": t["q"],
            "answer": r["answer"],
            "steps": r["steps"],
            "tool_calls": [(c["name"], c["args"]) for c in r["tool_calls"]],
            "elapsed": r["elapsed"],
            "score": chk["score"],
            "provider": r.get("provider"),
            "model": r.get("model"),
        })

    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", default=None,
                        help="local / dashscope（默认读配置）")
    parser.add_argument("--compare", action="store_true",
                        help="两个都测，做对比")
    parser.add_argument("--quiet", action="store_true", help="不打印每步过程")
    args = parser.parse_args()

    # ═══════════════════════════════════════════════════════
    # 对比模式
    # ═══════════════════════════════════════════════════════
    if args.compare:
        print("=" * 76)
        print("对比模式：依次测试所有可用供应商")
        print("=" * 76)

        all_results = {}

        for p in ["local", "dashscope"]:
            print()
            print("=" * 76)
            print("供应商：%s" % p)
            print("=" * 76)

            cfg = show_config(p)
            if cfg is None:
                all_results[p] = {"available": False, "reason": "配置读取失败"}
                continue

            ok, msg = check_service(p, verbose=False)
            print("  检查：%s %s" % ("✅" if ok else "❌", msg))
            print()

            if not ok:
                all_results[p] = {"available": False, "reason": msg}
                continue

            results = run_tests(p, verbose=not args.quiet)
            all_results[p] = {
                "available": True,
                "config": cfg,
                "results": results,
            }

        # ---- 对比表 ----
        print()
        print("=" * 76)
        print("对比结果")
        print("=" * 76)
        print()

        avail = {k: v for k, v in all_results.items() if v.get("available")}

        if not avail:
            print("  ❌ 没有任何可用供应商")
            print()
            print("  检查清单：")
            print("    1. config.ini 里填了 api_key 吗")
            print("    2. 本地服务启动了吗")
            print("    3. 网络能访问 dashscope.aliyuncs.com 吗")
            return 1

        print("%-14s %-12s %-12s %-12s %-12s" % (
            "供应商", "模型", "正确题数", "平均步数", "平均耗时"))
        print("-" * 76)

        for p, v in avail.items():
            rs = v["results"]
            ok_n = sum(1 for r in rs if r.get("score") == 100)
            avg_steps = sum(r.get("steps", 0) for r in rs) / len(rs)
            avg_time = sum(r.get("elapsed", 0) for r in rs) / len(rs)

            print("%-14s %-12s %-12s %-12s %-12s" % (
                p,
                v["config"]["model"][:10],
                "%d/%d" % (ok_n, len(rs)),
                "%.1f" % avg_steps,
                "%.1f 秒" % avg_time,
            ))

        # 失败的也列出来
        for p, v in all_results.items():
            if not v.get("available"):
                print("%-14s 不可用：%s" % (p, v["reason"][:50]))

        # ---- 保存 ----
        out_dir = os.path.abspath(os.path.join(HERE, "..", "结果"))
        os.makedirs(out_dir, exist_ok=True)
        out = os.path.join(out_dir, "provider_compare.json")

        # 保存时去掉 api_key
        safe = {}
        for p, v in all_results.items():
            if v.get("available"):
                safe[p] = {
                    "available": True,
                    "config": {k: val for k, val in v["config"].items() if k != "api_key"},
                    "results": v["results"],
                }
            else:
                safe[p] = v

        with open(out, "w", encoding="utf-8") as f:
            json.dump(safe, f, ensure_ascii=False, indent=2)

        print()
        print("结果已保存：%s" % out)
        return 0

    # ═══════════════════════════════════════════════════════
    # 单供应商模式
    # ═══════════════════════════════════════════════════════
    cfg = show_config(args.provider)
    if cfg is None:
        return 1

    print("=" * 76)
    print("检查服务")
    print("=" * 76)
    print()

    if cfg["provider"] == "local":
        # 本地：先检查 /health
        ok, msg = check_service(args.provider)
    else:
        # 云端：直接调一次
        print("  发送测试请求...")
        ok, msg = check_service(args.provider)

    print("  %s %s" % ("✅" if ok else "❌", msg))
    print()

    if not ok:
        print("  排错建议：")
        if cfg["provider"] == "local":
            print("    1. 启动本地服务：")
            print("       python ../../第二阶段_进阶应用/M5_服务化/scripts/serve_model.py "
                  "--model qwen7b-base --port 8083 --ctx 4096")
            print("    2. 确认端口 8083 没被占用")
        else:
            print("    1. 检查 config.ini 里的 api_key 是否填写")
            print("    2. 确认 key 有效（去百炼控制台看）")
            print("    3. 确认模型名正确（qwen-plus / qwen-max / qwen-turbo）")
            print("    4. 检查网络能否访问 dashscope.aliyuncs.com")
        return 1

    # ---- 跑测试 ----
    print("=" * 76)
    print("跑测试题")
    print("=" * 76)

    results = run_tests(args.provider, verbose=not args.quiet)

    # ---- 汇总 ----
    print()
    print("=" * 76)
    print("汇总")
    print("=" * 76)
    print()

    ok_n = sum(1 for r in results if r.get("score") == 100)
    print("  正确：%d/%d" % (ok_n, len(results)))
    print("  平均步数：%.1f" % (sum(r.get("steps", 0) for r in results) / len(results)))
    print("  平均耗时：%.1f 秒" % (
        sum(r.get("elapsed", 0) for r in results) / len(results)))
    print()

    if ok_n == len(results):
        print("  ✅ 全部正确，可以跑完整实验了")
    else:
        print("  ⚠️ 有错误，看上面的详细信息")

    print()
    print("  下一步：跑完整实验加 --provider 参数")
    print("    python exp1_native_multistep.py --provider %s" % cfg["provider"])

    return 0


if __name__ == "__main__":
    sys.exit(main())