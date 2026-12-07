"""
measure_tools_cost.py —— 实测工具定义占多少 token

【要回答的问题】

    用户问"早上好"只有 3 个 token，
    但带上 4 个工具定义后，实际发出去多少 token？

【怎么算】

    用 llama-server 的 /tokenize 接口精确计数（不是估算）。
"""
import json
import sys
import urllib.request

sys.path.insert(0, r"F:\DeepSeekProject\2026-11-27-本地AI训练入门\M4_工具调用\scripts")

from tools import TOOLS

BASE = "http://127.0.0.1:8083"
MODEL = "qwen7b-base"


def tokenize(text):
    """调 /tokenize 精确计数。"""
    body = {"content": text}
    req = urllib.request.Request(
        BASE + "/tokenize",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            d = json.loads(r.read().decode("utf-8"))
        return len(d.get("tokens", []))
    except Exception as e:
        return None


def main():
    print("=" * 72)
    print("工具定义的真实 token 开销")
    print("=" * 72)
    print()

    # ---- 1. 用户问题本身 ----
    q = "早上好"
    n_q = tokenize(q)
    print("用户输入：%s" % q)
    print("  单独计 token：%s" % n_q)
    print()

    # ---- 2. tools 定义的 JSON 长度 ----
    tools_json = json.dumps(TOOLS, ensure_ascii=False)
    print("4 个工具的 JSON 定义：")
    print("  字符数：%d" % len(tools_json))
    n_tools = tokenize(tools_json)
    print("  转成 token：%s" % n_tools)
    print()

    # ---- 3. 每个工具单独算 ----
    print("每个工具的开销：")
    print("-" * 72)
    total = 0
    for t in TOOLS:
        f = t["function"]
        s = json.dumps(t, ensure_ascii=False)
        n = tokenize(s)
        if n:
            total += n
        print("  %-18s %5d 字符  %4s token" % (f["name"], len(s), n))
        # 只看 description 部分
        n_desc = tokenize(f["description"])
        print("      └ description: %d 字符 → %s token" % (len(f["description"]), n_desc))
    print("-" * 72)
    print("  合计：%s token" % total)
    print()

    # ---- 4. 完整请求的开销 ----
    print("=" * 72)
    print("完整请求对比")
    print("=" * 72)
    print()
    print("%-30s %-12s" % ("场景", "输入 token"))
    print("-" * 72)
    print("%-30s %-12s" % ("只发消息（无工具）", "~%d" % (n_q + 20)))
    print("%-30s %-12s" % ("消息 + 4 个工具定义", "~%d" % (n_q + n_tools + 40)))
    print()
    print("倍数放大：约 %.0f 倍" % ((n_q + n_tools) / (n_q or 1)))
    print()

    # ---- 5. 模拟 100 个工具 ----
    print("=" * 72)
    print("如果装 100 个工具（你担心的情况）")
    print("=" * 72)
    print()
    if n_tools:
        per_tool = n_tools / len(TOOLS)
        for n in [10, 20, 50, 100]:
            est = int(per_tool * n)
            print("  %3d 个工具 → 约 %6d token（%.1f%% 的 2048 上下文）"
                  % (n, est, 100 * est / 2048))
    print()
    print("注：真实场景工具描述有长有短，这里是按 M4 的平均值推算。")
    print("    MCP 协议的工具描述通常更长（含完整 JSON Schema）。")


if __name__ == "__main__":
    main()