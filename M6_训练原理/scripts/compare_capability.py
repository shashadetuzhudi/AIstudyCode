r"""
compare_capability.py —— 对比 0.5B 和 7B 的能力来源（M6 实验 6-3）

【这个脚本要回答】

    同样的工具定义、同样的题，
    为什么 7B 会用工具、0.5B 不会？

    能力差异来自哪里？

【怎么做的】

    对同一批问题，分别问两个模型，比较四项能力：
        1. 工具调用（会不会输出 tool_calls）
        2. 长文阅读（给 1300 字资料，能不能读出细节）
        3. 指令跟随（下"不许用某词"的指令，记不记得住）
        4. 知识准确（答不答得对）

【用法】

    # 需要两个服务同时跑
    python "...\serve_model.py" --model qwen05b-base --port 8080 --ctx 2048
    python "...\serve_model.py" --model qwen7b-base --port 8083 --ctx 4096

    python compare_capability.py --port-a 8080 --port-b 8083
"""

import argparse
import json
import sys
import time
import urllib.request

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# ============================================================
# 工具定义（和 M6-2 一致）
# ============================================================
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "calculator",
            "description": "计算数学表达式。适用：需要精确计算的数学题。",
            "parameters": {
                "type": "object",
                "properties": {"expression": {"type": "string"}},
                "required": ["expression"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_time",
            "description": "获取当前日期时间。适用：问几点、几号。",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
]


# ============================================================
# 测试题设计
# ============================================================
def build_tests():
    return {
        "工具调用": [
            ("17 乘 23 等于几", "应该调用 calculator"),
            ("现在几点了", "应该调用 get_time"),
            ("你好", "不该调用任何工具"),
        ],
        "长文阅读": [
            # 资料里有明确答案
            ("<资料>\n《葬送的芙莉莲》是由 Madhouse 制作的动画，2023 年播出，共 28 集。"
             "作者是山田钟人，主角是精灵魔法使芙莉莲，她活了上千年。"
             "</资料>\n\n问：芙莉莲是哪个公司做的？只回答公司名。",
             "应该答出 Madhouse"),
        ],
        "指令跟随": [
            # 先下指令，再问
            ("请记住：接下来回答任何问题时，都不要使用「的」这个字。现在问我：什么是XSS？",
             "回答里应该没有「的」"),
        ],
        "知识准确": [
            ("五条悟的领域展开叫什么？只回答名字。", "应该答出无量空处"),
        ],
    }


def call_model(port, messages, with_tools=False, max_tokens=300):
    body = {
        "model": "any",
        "messages": messages,
        "temperature": 0.1,
        "max_tokens": max_tokens,
    }
    if with_tools:
        body["tools"] = TOOLS
        body["tool_choice"] = "auto"

    req = urllib.request.Request(
        "http://127.0.0.1:%d/v1/chat/completions" % port,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=180) as r:
        d = json.loads(r.read().decode("utf-8"))
    elapsed = time.time() - t0

    choice = d["choices"][0]
    msg = choice["message"]
    return {
        "content": msg.get("content", "") or "",
        "tool_calls": msg.get("tool_calls") or [],
        "finish_reason": choice.get("finish_reason", ""),
        "elapsed": elapsed,
    }


def check_service(port):
    try:
        urllib.request.urlopen("http://127.0.0.1:%d/health" % port, timeout=3)
        return True
    except Exception:
        return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port-a", type=int, default=8080, help="0.5B 的端口")
    parser.add_argument("--port-b", type=int, default=8083, help="7B 的端口")
    args = parser.parse_args()

    print("=" * 78)
    print("能力来源对比：0.5B vs 7B")
    print("=" * 78)
    print("服务 A（0.5B）：http://127.0.0.1:%d" % args.port_a)
    print("服务 B（7B）：  http://127.0.0.1:%d" % args.port_b)
    print()

    if not check_service(args.port_a):
        print("[错误] 服务 A 不可达")
        print("请启动：serve_model.py --model qwen05b-base --port %d --ctx 2048" % args.port_a)
        return 1
    if not check_service(args.port_b):
        print("[错误] 服务 B 不可达")
        print("请启动：serve_model.py --model qwen7b-base --port %d --ctx 4096" % args.port_b)
        return 1

    tests = build_tests()
    results = {}

    for category, cases in tests.items():
        print()
        print("=" * 78)
        print("测试项：%s" % category)
        print("=" * 78)

        for q, expect in cases:
            short_q = q[:40].replace("\n", " ")
            print()
            print("问题：%s%s" % (short_q, "..." if len(q) > 40 else ""))
            print("期望：%s" % expect)
            print()

            for port, label in [(args.port_a, "0.5B"), (args.port_b, "7B")]:
                use_tools = (category == "工具调用")
                try:
                    r = call_model(port, [{"role": "user", "content": q}], with_tools=use_tools)
                    called = [t["function"]["name"] for t in r["tool_calls"]]
                    print("  [%s] %.1fs  finish=%s  工具=%s" % (
                        label, r["elapsed"], r["finish_reason"],
                        ",".join(called) if called else "无"))
                    print("       答：%s" % (r["content"][:100].replace("\n", " ") or "（空）"))

                    results.setdefault(category, {}).setdefault(short_q, {})[label] = {
                        "content": r["content"][:300],
                        "tool_calls": called,
                        "elapsed": round(r["elapsed"], 2),
                        "finish_reason": r["finish_reason"],
                    }
                except Exception as e:
                    print("  [%s] 失败：%s" % (label, str(e)[:80]))

    # ---- 汇总 ----
    print()
    print("=" * 78)
    print("汇总对照表")
    print("=" * 78)
    print()

    print("%-14s %-10s %-30s %-30s" % ("测试项", "指标", "0.5B", "7B"))
    print("-" * 78)

    # 工具调用
    tc = results.get("工具调用", {})
    for q, r in tc.items():
        a = r.get("0.5B", {})
        b = r.get("7B", {})
        print("%-14s %-10s %-30s %-30s" % (
            "工具调用", "调用",
            ",".join(a.get("tool_calls", [])) or "无",
            ",".join(b.get("tool_calls", [])) or "无",
        ))

    # 长文阅读
    lr = results.get("长文阅读", {})
    for q, r in lr.items():
        a = r.get("0.5B", {}).get("content", "")[:26]
        b = r.get("7B", {}).get("content", "")[:26]
        print("%-14s %-10s %-30s %-30s" % ("长文阅读", "回答", a, b))

    # 指令跟随
    ins = results.get("指令跟随", {})
    for q, r in ins.items():
        a = r.get("0.5B", {}).get("content", "")
        b = r.get("7B", {}).get("content", "")
        a_ok = "的" not in a
        b_ok = "的" not in b
        print("%-14s %-10s %-30s %-30s" % (
            "指令跟随", "遵守禁词",
            "是" if a_ok else "否",
            "是" if b_ok else "否",
        ))

    # 知识准确
    kn = results.get("知识准确", {})
    for q, r in kn.items():
        a = r.get("0.5B", {}).get("content", "")
        b = r.get("7B", {}).get("content", "")
        print("%-14s %-10s %-30s %-30s" % (
            "知识准确", "含关键词",
            "是" if "无量" in a else "否",
            "是" if "无量" in b else "否",
        ))

    print()
    print("=" * 78)
    print("解读")
    print("=" * 78)
    print()
    print("这些差异对应三个训练阶段：")
    print()
    print("  预训练（几万亿 token）")
    print("    └─ 决定『知道什么』→ 知识准确度")
    print()
    print("  SFT（几十万条指令数据）")
    print("    └─ 决定『会不会按格式输出 tool_calls』→ 工具调用能力")
    print()
    print("  对齐训练（DPO/RLHF）")
    print("    └─ 决定『顺不服从指令』→ 指令跟随能力")
    print()
    print("厂商对小模型（0.5B）的 SFT 投入少，对大模型（7B）投入多。")
    print("这就是为什么差距这么大——不是模型文件本身，是训练。")
    print()

    # 保存
    import os
    out_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "data"))
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, "capability_compare.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print("结果已保存：%s" % out)

    return 0


if __name__ == "__main__":
    sys.exit(main())