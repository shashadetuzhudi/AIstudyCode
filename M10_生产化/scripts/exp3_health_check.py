r"""
exp3_health_check.py —— 实验 10-3：真实健康检查

═══════════════════════════════════════════════════════════════════════════════
【目的】

    验证：光看 HTTP 状态码不够，必须发真实请求。

    四种"假的健康"：
        端口被幽灵进程占着   → 200 但请求全超时
        API key 过期          → 401
        模型下线              → 404
        配额用完              → 429

    你在第二阶段踩过第一个坑。

═══════════════════════════════════════════════════════════════════════════════
【故障注入】

    手动构造几种故障，看三级检查能不能发现：

        F1  错误 key        → 第 2 级应该失败
        F2  不存在的模型    → 第 2 级应该失败
        F3  正常             → 三级都通过
        F4  空 messages     → 第 2 级应该失败（400）

═══════════════════════════════════════════════════════════════════════════════
【用法】

    python exp3_health_check.py
"""

import argparse
import copy
import json
import os
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))

# 【M10 自己的结果目录】——不要写到 M9 里
RESULT_ROOT = os.path.abspath(os.path.join(HERE, "..", "结果"))
sys.path.insert(0, HERE)

M9 = os.path.abspath(os.path.join(HERE, "..", "..", "M9_Agent编排", "scripts"))
if M9 not in sys.path:
    sys.path.insert(0, M9)

from health_check import HealthChecker
from result_io import RunRecorder


# ═══════════════════════════════════════════════════════════════════════════
def check_with_override(overrides, label):
    """
    用临时覆盖的配置做健康检查。

    Args:
        overrides: 覆盖的字段，如 {"api_key": "sk-bad", "model": "xxx"}
        label:     场景名

    Returns:
        dict
    """
    print()
    print("─" * 70)
    print("【%s】" % label)
    print("─" * 70)

    hc = HealthChecker()

    # 备份并覆盖
    orig = dict(hc.cfg)
    hc.cfg.update(overrides)

    if overrides:
        for k, v in overrides.items():
            if k == "api_key":
                print("  覆盖：api_key = %s...（脱敏）" % str(v)[:8])
            else:
                print("  覆盖：%s = %s" % (k, v))

    print()

    # ---- 逐级 ----
    r1 = hc.check_network()
    print("  第 1 级 网络：   %s %s" % (
        "✅" if r1["ok"] else "❌", r1["detail"][:60]))

    r2 = None
    r3 = None
    if r1["ok"]:
        r2 = hc.check_auth()
        print("  第 2 级 认证：   %s %s" % (
            "✅" if r2["ok"] else "❌", r2["detail"][:60]))

    if r2 and r2["ok"]:
        r3 = hc.check_inference()
        print("  第 3 级 推理：   %s %s" % (
            "✅" if r3["ok"] else "❌", r3["detail"][:60]))

    level = 0
    if r1["ok"]:
        level = 1
        if r2 and r2["ok"]:
            level = 2
            if r3 and r3["ok"]:
                level = 3

    print()
    print("  通过级别：%d / 3" % level)

    # 恢复
    hc.cfg = orig

    return {
        "label": label,
        "overrides": {k: ("***" if k == "api_key" else v)
                      for k, v in overrides.items()},
        "level": level,
        "healthy": level == 3,
        "network": r1,
        "auth": r2,
        "inference": r3,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", default=None)
    args = parser.parse_args()

    try:
        from llm_client import load_provider_config
        cfg = load_provider_config(args.provider)
    except Exception as e:
        print("❌ 配置失败：%s" % e)
        return 1

    rec = RunRecorder("exp3_health_check", provider=cfg["provider"], model=cfg["model"], result_root=RESULT_ROOT)

    print("=" * 70)
    print("实验 10-3：真实健康检查")
    print("=" * 70)
    print()
    print("provider：%s / %s" % (cfg["provider"], cfg["model"]))
    print("结果目录：%s" % rec.dir)

    rec.log("")
    rec.log("实验 10-3：真实健康检查")
    rec.log("provider: %s / %s" % (cfg["provider"], cfg["model"]))
    rec.log("")

    scenarios = [
        ("F0 正常配置", {}, 3, "三级全通过"),
        ("F1 错误 api_key", {"api_key": "sk-xxxxxxxxxxxxxxxxxxxxxxxx"}, 1,
         "第 2 级应失败（401）"),
        ("F2 不存在的模型", {"model": "model-that-does-not-exist-xxx"}, 2,
         "第 3 级应失败（404 不影响认证）"),
        ("F3 空 base_url 主机", {"base_url": "https://localhost:1/v1"}, 0,
         "第 1 级应失败（连不上）"),
    ]

    results = []

    for label, ov, expect_level, expect_desc in scenarios:
        try:
            r = check_with_cond = check_with_override(ov, label)
            r["expected_level"] = expect_level
            r["expected_desc"] = expect_desc
            r["passed"] = (r["level"] <= expect_level)

            mark = "✅" if r["passed"] else "⚠️"
            print()
            print("  预期：%s（第 %d 级）" % (expect_desc, expect_level))
            print("  实际：第 %d 级  %s" % (r["level"], mark))

            results.append(r)

            rec.log("")
            rec.log("%s：" % label)
            rec.log("  预期第 %d 级，实际第 %d 级 %s" % (
                expect_level, r["level"], "符合" if r["passed"] else "不符"))
            rec.log("  详情：见 result.json")

        except Exception as e:
            print()
            print("  ❌ 场景 %s 执行失败：%s" % (label, str(e)[:120]))
            rec.log("%s 失败：%s" % (label, str(e)[:200]))

        time.sleep(0.5)

    # ---- 汇总 ----
    print()
    print("=" * 70)
    print("汇总")
    print("=" * 70)
    print()

    print("%-22s %-12s %-12s %-8s" % ("场景", "预期级别", "实际级别", "判定"))
    print("-" * 70)

    for r in results:
        print("%-22s %-12d %-12d %-8s" % (
            r["label"],
            r["expected_level"],
            r["level"],
            "✅" if r["passed"] else "⚠️",
        ))

    print()

    # ---- 结论 ----
    print("=" * 70)
    print("结论")
    print("=" * 70)
    print()

    # 检查关键场景
    by_label = {r["label"]: r for r in results}

    normal = by_label.get("F0 正常配置")
    bad_key = by_label.get("F1 错误 api_key")
    bad_model = by_label.get("F2 不存在的模型")
    bad_host = by_label.get("F3 空 base_url 主机")

    if normal and normal["healthy"]:
        print("  ✅ 正常配置能通过三级检查")
    else:
        print("  ⚠️ 正常配置都过不了，检查基础配置")

    if bad_key:
        if bad_key["level"] == 1:
            print("  ✅ 错误 key 卡在第 1 级（网络通，认证失败）")
            print("     → 这就是为什么必须查第 2 级")
        elif bad_key["level"] == 0:
            print("  ⚠️ 错误 key 卡在第 1 级（网络都不通？）")
        else:
            print("  ⚠️ 错误 key 通过了第 2 级（检查是否真的发对了请求）")

    if bad_model:
        if bad_model["level"] <= 2:
            print("  ✅ 不存在的模型在第 %d 级被发现" % bad_model["level"])
        else:
            print("  ⚠️ 不存在的模型也通过了？")

    if bad_host:
        if bad_host["level"] == 0:
            print("  ✅ 连不上的主机在第 1 级就被拦住")
        else:
            print("  ⚠️ 连不上的主机通过了第 1 级？")

    print()
    print("  核心结论：")
    print("    · 只看 HTTP 200 不够 —— 错误 key 也会返回某种响应")
    print("    · 必须发【真实推理请求】才能确认'模型真的能干活'")
    print("    · 三级检查 = 网络 → 认证 → 推理，逐级排除")

    # ---- 保存 ----
    for r in results:
        rec.record({
            "label": r["label"],
            "overrides": r["overrides"],
            "level": r["level"],
            "healthy": r["healthy"],
            "expected_level": r["expected_level"],
            "passed": r["passed"],
            "network": r["network"],
            "auth": r["auth"],
            "inference": r["inference"],
        })

    saved = rec.finish({
        "experiment": "exp3_health_check",
        "scenario_count": len(results),
    })

    print()
    print("结果已保存：%s" % saved)
    print()

    return 0


if __name__ == "__main__":
    sys.exit(main())