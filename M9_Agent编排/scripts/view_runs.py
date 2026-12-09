r"""
view_runs.py —— 查看和对比历史运行

═══════════════════════════════════════════════════════════════════════════════
【用法】

    # 列出所有运行
    python view_runs.py

    # 看某个实验的所有运行
    python view_runs.py --exp exp1_native

    # 对比两个供应商
    python view_runs.py --compare exp1_native

    # 看某次运行的日志
    python view_runs.py --log 20261209_152448_exp1_native_dashscope

    # 清理旧运行（保留最近 20 个）
    python view_runs.py --cleanup
"""

import argparse
import json
import os
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
RESULT_ROOT = os.path.abspath(os.path.join(HERE, "..", "结果"))
RUNS_DIR = os.path.join(RESULT_ROOT, "runs")


def list_runs(exp_filter=None, provider_filter=None):
    """列出运行目录。"""
    if not os.path.isdir(RUNS_DIR):
        return []

    out = []
    for name in sorted(os.listdir(RUNS_DIR), reverse=True):
        d = os.path.join(RUNS_DIR, name)
        if not os.path.isdir(d):
            continue

        meta_path = os.path.join(d, "meta.json")
        res_path = os.path.join(d, "result.json")

        exp = name
        prov = "?"

        # 从目录名解析
        parts = name.split("_", 2)
        if len(parts) >= 3:
            rest = parts[2]
            for p in ("dashscope", "local", "default"):
                if rest.endswith("_" + p):
                    prov = p
                    exp = rest[:-(len(p) + 1)]
                    break

        # 从 result.json 读更准确的
        info = {}
        if os.path.exists(res_path):
            try:
                with open(res_path, encoding="utf-8") as f:
                    data = json.load(f)
                exp = data.get("experiment", exp)
                prov = data.get("provider", prov)
                info = {
                    "model": data.get("model", ""),
                    "elapsed": data.get("elapsed_seconds"),
                    "n_results": len(data.get("results", [])),
                    "summary": data.get("summary"),
                }
            except Exception:
                pass

        if exp_filter and exp_filter not in exp:
            continue
        if provider_filter and prov != provider_filter:
            continue

        out.append({
            "name": name,
            "dir": d,
            "experiment": exp,
            "provider": prov,
            "has_log": os.path.exists(os.path.join(d, "run.log")),
            "has_result": os.path.exists(res_path),
            "info": info,
        })

    return out


def cmd_list(args):
    runs = list_runs(args.exp, args.provider)

    if not runs:
        print("没有找到运行记录")
        return 0

    print("=" * 90)
    print("历史运行（%d 个）" % len(runs))
    print("=" * 90)
    print()
    print("%-46s %-10s %-8s %-10s %s" % ("目录", "provider", "耗时", "条目", "文件"))
    print("-" * 90)

    for r in runs:
        info = r["info"]
        el = info.get("elapsed")
        el_s = "%.0fs" % el if el else "-"
        files = ("R" if r["has_result"] else "-") + ("L" if r["has_log"] else "-")

        print("%-46s %-10s %-8s %-10s %s" % (
            r["name"][:44],
            r["provider"],
            el_s,
            info.get("n_results", "-"),
            files,
        ))

    print()
    print("R=result.json  L=run.log")
    print()
    return 0


def cmd_compare(args):
    """对比不同 provider 的同一实验。"""
    runs = list_runs(args.compare)

    if not runs:
        print("没有找到 %s 的运行记录" % args.compare)
        return 1

    # 每个 provider 取最新一次
    latest = {}
    for r in runs:
        p = r["provider"]
        if p not in latest:
            latest[p] = r

    print("=" * 80)
    print("对比：%s" % args.compare)
    print("=" * 80)
    print()

    rows = []
    for prov, r in latest.items():
        res_path = os.path.join(r["dir"], "result.json")
        if not os.path.exists(res_path):
            continue
        with open(res_path, encoding="utf-8") as f:
            data = json.load(f)

        results = data.get("results", [])
        scores = []
        steps = []

        for item in results:
            sc = item.get("keyword_score", item.get("score"))
            if sc is not None:
                scores.append(sc)
            st = item.get("steps")
            if st is not None:
                steps.append(st)

        rows.append({
            "provider": prov,
            "model": data.get("model", ""),
            "elapsed": data.get("elapsed_seconds", 0),
            "n": len(results),
            "avg_score": round(sum(scores) / len(scores), 1) if scores else None,
            "avg_steps": round(sum(steps) / len(steps), 1) if steps else None,
            "run": r["name"],
        })

    if not rows:
        print("没有可对比的数据")
        return 1

    print("%-12s %-14s %-10s %-12s %-12s" % (
        "provider", "模型", "耗时", "平均得分", "平均步数"))
    print("-" * 80)

    for r in rows:
        print("%-12s %-14s %-10s %-12s %-12s" % (
            r["provider"],
            (r["model"] or "-")[:12],
            "%.0fs" % r["elapsed"] if r["elapsed"] else "-",
            "%.1f" % r["avg_score"] if r["avg_score"] is not None else "-",
            "%.1f" % r["avg_steps"] if r["avg_steps"] is not None else "-",
        ))

    print()
    print("数据来源：")
    for r in rows:
        print("  %-12s %s" % (r["provider"], r["run"]))
    print()

    return 0


def cmd_log(args):
    """看某次运行的日志。"""
    d = os.path.join(RUNS_DIR, args.log)
    log_path = os.path.join(d, "run.log")

    if not os.path.exists(log_path):
        print("找不到日志：%s" % log_path)
        return 1

    print("=" * 80)
    print("日志：%s" % args.log)
    print("=" * 80)
    print()

    with open(log_path, encoding="utf-8") as f:
        content = f.read()

    # 限制显示行数
    lines = content.split("\n")
    if args.tail and len(lines) > args.tail:
        print("（只显示最后 %d 行，共 %d 行）" % (args.tail, len(lines)))
        print()
        lines = lines[-args.tail:]

    for line in lines:
        print(line)

    return 0


def cmd_cleanup(args):
    """清理旧运行。"""
    runs = list_runs()

    if len(runs) <= args.keep:
        print("当前 %d 个运行，不需要清理（保留 %d 个）" % (len(runs), args.keep))
        return 0

    to_delete = runs[args.keep:]

    print("将删除 %d 个旧运行：" % len(to_delete))
    for r in to_delete:
        print("  %s" % r["name"])

    if args.dry_run:
        print()
        print("（dry-run，没有真删）")
        return 0

    import shutil
    for r in to_delete:
        shutil.rmtree(r["dir"], ignore_errors=True)

    print()
    print("已删除")
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exp", default=None, help="过滤实验名")
    parser.add_argument("--provider", default=None, help="过滤 provider")
    parser.add_argument("--compare", default=None, help="对比某实验的不同 provider")
    parser.add_argument("--log", default=None, help="查看某次运行的日志")
    parser.add_argument("--tail", type=int, default=100, help="日志只显示最后 N 行")
    parser.add_argument("--cleanup", action="store_true", help="清理旧运行")
    parser.add_argument("--keep", type=int, default=20, help="清理时保留几个")
    parser.add_argument("--dry-run", action="store_true", help="只打印，不真删")
    args = parser.parse_args()

    if args.compare:
        return cmd_compare(args)
    if args.log:
        return cmd_log(args)
    if args.cleanup:
        return cmd_cleanup(args)
    return cmd_list(args)


if __name__ == "__main__":
    sys.exit(main())