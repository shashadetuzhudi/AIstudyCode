"""
diag_fix.py —— 验证 400 修复效果

【背景】
    之前 test_selection.py 跑到一半报 400：
        request (12681 tokens) exceeds the available context size (2048 tokens)

    根因：工具调用让 messages 越滚越长，search_knowledge 一次返回 1200+ 字。

【修复后应该看到】
    1. 不再出现 400 崩溃
    2. 出现 [裁剪] 或 [400] 重试的日志
    3. 最终仍能拿到答案

【测什么】
    连续跑几个需要多次检索的问题，模拟累积场景。
"""
import sys
import time

sys.path.insert(0, r"F:\DeepSeekProject\2026-11-27-本地AI训练入门\M4_工具调用\scripts")

from tool_loop import ToolLoop
from tools import TOOLS

BASE = "http://127.0.0.1:8083"
MODEL = "qwen7b-base"

# 这些题都会触发 search_knowledge，且答案较长
CASES = [
    "《葬送的芙莉莲》是哪家动画公司做的",
    "五条悟的领域展开叫什么",
    "进击的巨人里的三重墙分别叫什么",
    "孤独摇滚里乐队叫什么名字",
    "赛博朋克边缘行者有几集，制作公司是谁",
    "什么是原型链污染",
]

print("=" * 76)
print("400 错误修复验证")
print("=" * 76)
print("服务：%s" % BASE)
print("题数：%d（都是会触发检索的题）" % len(CASES))
print()

loop = ToolLoop(
    base_url=BASE,
    model=MODEL,
    tools=TOOLS,
    max_rounds=4,
    max_context_tokens=1600,      # 故意设紧一点，触发裁剪
    max_tool_result_chars=800,    # 故意设小，触发截断
    verbose=True,
)

if not loop.health():
    raise SystemExit("服务不可达")

ok = 0
fail = 0

for i, q in enumerate(CASES, 1):
    print()
    print("=" * 76)
    print("[%d/%d] %s" % (i, len(CASES), q))
    print("=" * 76)

    t0 = time.time()
    r = loop.run(q)
    elapsed = time.time() - t0

    called = [c["name"] for c in r["tool_calls"]]
    print()
    print("─" * 76)
    print("答：%s" % r["reply"][:200].replace("\n", " "))
    print("─" * 76)
    print("调用工具：%s | 轮次：%d | 裁剪：%d 次 | 重试：%d 次 | 耗时 %.1f 秒" % (
        ", ".join(called) if called else "无",
        r["rounds"],
        loop.stats.get("truncations", 0),
        loop.stats.get("retries", 0),
        elapsed,
    ))

    if r.get("finish_reason") == "exception":
        print("❌ 执行异常：%s" % r.get("error", "")[:200])
        fail += 1
    else:
        ok += 1

print()
print("=" * 76)
print("结果")
print("=" * 76)
print("成功：%d / %d" % (ok, len(CASES)))
print("失败：%d / %d" % (fail, len(CASES)))
print()
if fail == 0:
    print("✅ 全部通过，400 错误已修复")
else:
    print("❌ 仍有 %d 个失败" % fail)