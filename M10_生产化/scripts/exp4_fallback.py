r"""
exp4_fallback.py —— 实验 10-4：降级

═══════════════════════════════════════════════════════════════════════════════
【目的】

    验证：
        ① 可降级的错误，降级能不能成功
        ② 不可降级的错误（401/400），会不会被错误地降级
        ③ 降级后质量损失多大

═══════════════════════════════════════════════════════════════════════════════
【重要认知】

    降级要降"能用别的顶上的错误"，不降"代码/配置错误"。

    如果无脑降级，你会把 bug 藏起来。

═══════════════════════════════════════════════════════════════════════════════
【用法】

    python exp4_fallback.py
"""

import argparse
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

from fallback import FallbackRouter
from llm_client import AuthError, BadRequestError, ModelNotFoundError
from result_io import RunRecorder


# ═══════════════════════════════════════════════════════════════════════════
# 测试题（用于对比降级前后的质量）
# ═══════════════════════════════════════════════════════════════════════════
QUALITY_CASES = [
    {
        "q": "《葬送的芙莉莲》是哪家动画公司制作的",
        "expect": ["Madhouse", "マッドハウス", "madhouse"],
    },
    {
        "q": "17 乘 23 等于多少",
        "expect": ["391"],
    },
    {
        "q": "什么是SQL注入，用一句话说明",
        "expect": ["注入", "攻击", "数据库"],
    },
]


def check_quality(answer, keywords):
    """检查回答里有没有关键词。"""
    if not answer:
        return 0
    hits = [k for k in keywords if k.lower() in answer.lower()]
    return round(100 * len(hits) / len(keywords))


# ═══════════════════════════════════════════════════════════════════════════
def scenario_1_normal(cfg, verbose=True):
    """场景 1：正常情况，应该用主模型不降级。"""
    print()
    print("=" * 70)
    print("场景 1：正常配置（主模型可用）")
    print("=" * 70)
    print()

    router = FallbackRouter(
        [
            {"provider": cfg["provider"], "model": cfg["model"], "label": "主"},
            {"provider": cfg["provider"], "model": cfg["model"], "label": "备"},
        ],
        max_retries_per_level=1,
        verbose=verbose,
    )

    try:
        r = router.chat(
            [{"role": "user", "content": "说一个字"}],
            max_tokens=60,
        )
        print()
        print("  ✅ 成功")
        print("     用的模型：%s（level=%d）" % (r["label"], r["level"]))
        print("     是否降级：%s" % ("是" if r["level"] > 0 else "否"))
        print("     耗时：%.2f 秒" % r["elapsed"])

        return {
            "scenario": "normal",
            "success": True,
            "level": r["level"],
            "label": r["label"],
            "fell_back": r["level"] > 0,
            "expect_fell_back": False,
            "correct": r["level"] == 0,
        }
    except Exception as e:
        print()
        print("  ❌ 失败：%s" % str(e)[:150])
        return {
            "scenario": "normal",
            "success": False,
            "error": str(e)[:200],
            "correct": False,
        }


def scenario_2_model_not_found(cfg, verbose=True):
    """场景 2：主模型不存在，应该降级到备用。"""
    print()
    print("=" * 70)
    print("场景 2：主模型不存在（404）—— 应该降级")
    print("=" * 70)
    print()

    router = FallbackRouter(
        [
            {"provider": cfg["provider"], "model": "no-such-model-xxx", "label": "主(假)"},
            {"provider": cfg["provider"], "model": cfg["model"], "label": "备(真)"},
        ],
        max_retries_per_level=0,
        verbose=verbose,
    )

    try:
        r = router.chat(
            [{"role": "user", "content": "说一个字"}],
            max_tokens=60,
        )
        print()
        print("  ✅ 降级成功")
        print("     用的模型：%s（level=%d）" % (r["label"], r["level"]))
        print("     尝试记录：")
        for a in r["attempts"]:
            print("       L%d %s → %s" % (a["level"], a["label"], a["error"][:50]))

        return {
            "scenario": "model_not_found",
            "success": True,
            "level": r["level"],
            "label": r["label"],
            "fell_back": r["level"] > 0,
            "expect_fell_back": True,
            "correct": r["level"] == 1,
        }
    except Exception as e:
        print()
        print("  ❌ 失败：%s" % str(e)[:150])
        return {
            "scenario": "model_not_found",
            "success": False,
            "error": str(e)[:200],
            "correct": False,
        }


def scenario_3_auth_error(cfg, verbose=True):
    """场景 3：错误的 key —— 不应该降级。"""
    print()
    print("=" * 70)
    print("场景 3：错误的 api_key（401）—— 不应该降级")
    print("=" * 70)
    print()

    import llm_client

    orig_loader = llm_client.load_provider_config

    def bad_loader(p=None):
        c = orig_loader(p)
        c["api_key"] = "sk-xxxxxxxxxxxxxxxxxxxxxxxx"
        return c

    llm_client.load_provider_config = bad_loader

    try:
        router = FallbackRouter(
            [
                {"provider": cfg["provider"], "model": cfg["model"], "label": "主"},
                {"provider": cfg["provider"], "model": cfg["model"], "label": "备"},
            ],
            max_retries_per_level=0,
            verbose=verbose,
        )

        r = router.chat([{"role": "user", "content": "hi"}], max_tokens=10)

        # 如果走到这里，说明"降级成功"了 —— 这是错的
        print()
        print("  ⚠️ 居然降级成功了？这不应该是可降级的错误")
        return {
            "scenario": "auth_error",
            "success": True,
            "level": r["level"],
            "expect_fell_back": False,
            "correct": False,
            "note": "认证错误被错误地降级了",
        }

    except AuthError as e:
        print()
        print("  ✅ 正确抛出了 AuthError（没有降级）")
        print("     %s" % str(e)[:100])
        print()
        print("     这说明：认证失败不会被降级掩盖。")
        return {
            "scenario": "auth_error",
            "success": False,
            "error_type": "AuthError",
            "correct": True,
            "note": "正确拦住，没有降级",
        }
    except Exception as e:
        print()
        print("  其他错误：%s" % type(e).__name__)
        print("  %s" % str(e)[:150])
        return {
            "scenario": "auth_error",
            "success": False,
            "error_type": type(e).__name__,
            "correct": False,
        }
    finally:
        llm_client.load_provider_config = orig_loader


def scenario_4_quality(cfg, verbose=True):
    """场景 4：质量对比（主模型 vs 备用模型）。"""
    print()
    print("=" * 70)
    print("场景 4：质量对比")
    print("=" * 70)
    print()
    print("  说明：这里用同一个模型测两遍（因为你只配了一个模型）。")
    print("        如果配了第二个模型，可以真正对比质量差。")
    print()

    # 主模型
    router_main = FallbackRouter(
        [{"provider": cfg["provider"], "model": cfg["model"], "label": "主"}],
        max_retries_per_level=1,
        verbose=False,
    )

    results = []
    for case in QUALITY_CASES:
        print("  问：%s" % case["q"])
        try:
            r = router_main.chat(
                [{"role": "user", "content": case["q"]}],
                max_tokens=200,
            )
            # 推理模型：content 空时用 reasoning
            answer = r["content"] or r.get("reasoning", "")
            score = check_quality(answer, case["expect"])
            print("    答：%s" % answer[:80])
            print("    质量：%d%%" % score)
            results.append({
                "q": case["q"],
                "answer": answer[:300],
                "score": score,
            })
        except Exception as e:
            print("    ❌ 失败：%s" % str(e)[:100])
            results.append({"q": case["q"], "error": str(e)[:150], "score": 0})
        print()

    avg = sum(r["score"] for r in results) / len(results) if results else 0

    print("  平均质量：%.0f%%" % avg)

    return {
        "scenario": "quality",
        "results": results,
        "avg_score": round(avg, 1),
        "correct": avg > 0,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", default=None)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    try:
        from llm_client import load_provider_config
        cfg = load_provider_config(args.provider)
    except Exception as e:
        print("❌ 配置失败：%s" % e)
        return 1

    rec = RunRecorder("exp4_fallback", provider=cfg["provider"], model=cfg["model"], result_root=RESULT_ROOT)

    print("=" * 70)
    print("实验 10-4：降级")
    print("=" * 70)
    print()
    print("provider：%s / %s" % (cfg["provider"], cfg["model"]))
    print("结果目录：%s" % rec.dir)

    rec.log("")
    rec.log("实验 10-4：降级")
    rec.log("provider: %s / %s" % (cfg["provider"], cfg["model"]))
    rec.log("")

    verbose = not args.quiet
    results = []

    # ---- 四个场景 ----
    results.append(scenario_1_normal(cfg, verbose))
    time.sleep(0.3)
    results.append(scenario_2_model_not_found(cfg, verbose))
    time.sleep(0.3)
    results.append(scenario_3_auth_error(cfg, verbose))
    time.sleep(0.3)
    results.append(scenario_4_quality(cfg, verbose))

    # ---- 汇总 ----
    print()
    print("=" * 70)
    print("汇总")
    print("=" * 70)
    print()

    print("%-20s %-14s %-12s %-8s" % ("场景", "是否降级", "预期", "判定"))
    print("-" * 70)

    for r in results:
        if r["scenario"] == "quality":
            continue

        fb = r.get("fell_back")
        fb_str = ("是" if fb else "否") if fb is not None else "-"
        exp = "是" if r.get("expect_fell_back") else "否"
        if r["scenario"] == "auth_error":
            fb_str = "否（抛错）"
            exp = "否"

        print("%-20s %-14s %-12s %-8s" % (
            r["scenario"],
            fb_str,
            exp,
            "✅" if r.get("correct") else "❌",
        ))

    print()

    # ---- 结论 ----
    print("=" * 70)
    print("结论")
    print("=" * 70)
    print()

    by_sc = {r["scenario"]: r for r in results}

    n = by_sc.get("normal")
    m = by_sc.get("model_not_found")
    a = by_sc.get("auth_error")
    q = by_sc.get("quality")

    if n and n.get("correct"):
        print("  ✅ 正常情况不降级（用主模型）")
    else:
        print("  ⚠️ 正常情况也降级了，检查降级链配置")

    if m and m.get("correct"):
        print("  ✅ 模型不存在能正确降级（这是配置问题，但要能跑起来）")
    else:
        print("  ⚠️ 模型不存在时降级失败")

    if a and a.get("correct"):
        print("  ✅ 认证失败不降级（避免掩盖 key 错误）")
    else:
        print("  ❌ 认证失败被降级了 —— 这会掩盖真实问题")

    if q:
        print("  · 质量基线：%.0f%%" % q["avg_score"])

    print()
    print("  核心原则：")
    print("    降级要降「能用别的顶上的错误」")
    print("    不降「代码/配置错误」（401/400）")
    print("    否则会把 bug 藏起来")

    # ---- 保存 ----
    for r in results:
        rec.record(r)

        rec.log("")
        rec.log("场景 %s：" % r["scenario"])
        rec.log("  %s" % json.dumps(
            {k: v for k, v in r.items() if k != "results"},
            ensure_ascii=False)[:300])

    saved = rec.finish({
        "experiment": "exp4_fallback",
        "scenarios": len(results),
    })

    print()
    print("结果已保存：%s" % saved)
    print()

    return 0


if __name__ == "__main__":
    sys.exit(main())