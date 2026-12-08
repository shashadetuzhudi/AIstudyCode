r"""
weather_demo.py —— 工具调用最小示例（天气工具）

【只做一件事】
    让你看清工具调用的完整流程，不掺任何多余的校验。

【运行】
    python weather_demo.py                      # 默认问题
    python weather_demo.py --q "上海天气怎么样"   # 自定义
"""

import argparse
import json
import sys
import urllib.request

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE = "http://127.0.0.1:8083"


# ═══════════════════════════════════════════════════════════
# 1. 工具实现（模型看不到）
# ═══════════════════════════════════════════════════════════
def get_weather(city: str) -> str:
    """查天气（假数据）。返回字符串，因为 role=tool 的 content 必须是字符串。"""
    mock = {
        "北京": {"weather": "晴", "temp": "25°C", "wind": "北风 3 级"},
        "上海": {"weather": "多云", "temp": "28°C", "wind": "东南风 2 级"},
        "广州": {"weather": "雷阵雨", "temp": "31°C", "wind": "南风 4 级"},
    }
    info = mock.get(city.strip())
    if not info:
        return json.dumps({"error": "查不到该城市", "city": city}, ensure_ascii=False)
    return json.dumps({"city": city, **info}, ensure_ascii=False)


# ═══════════════════════════════════════════════════════════
# 2. 工具说明书（模型看这个）
# ═══════════════════════════════════════════════════════════
TOOL = {
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": (
            "查询城市天气。"
            "适用：问某地天气、温度、有没有下雨。"
            "不适用：计算、查时间、聊天。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "city": {"type": "string", "description": "城市名，如 北京、上海、广州"}
            },
            "required": ["city"],
        },
    },
}


# ═══════════════════════════════════════════════════════════
# 3. 执行器（网关：模型说调什么，这里就去调）
# ═══════════════════════════════════════════════════════════
FUNCTIONS = {"get_weather": get_weather}


def execute(name: str, arguments: str) -> str:
    """执行工具。arguments 是 JSON 字符串，不是字典。"""
    fn = FUNCTIONS.get(name)
    if fn is None:
        return json.dumps({"error": "未知工具：%s" % name}, ensure_ascii=False)

    args = json.loads(arguments) if arguments.strip() else {}
    return fn(**args)


# ═══════════════════════════════════════════════════════════
# 4. 调模型
# ═══════════════════════════════════════════════════════════
def call(messages):
    body = {
        "model": "x",
        "messages": messages,
        "tools": [TOOL],
        "tool_choice": "auto",
        "temperature": 0.1,
        "max_tokens": 300,
    }
    # 日志打印
    print("=" * 35 + "输入内容打印" + "=" * 35)
    print(body)
    print("=" * 70)
    req = urllib.request.Request(
        BASE + "/v1/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=180) as r:
        d = json.loads(r.read().decode("utf-8"))
        # 日志打印
        print("=" * 35 + "响应完整内容" + "=" * 35)
        print(d)
        print("=" * 70)
    c = d["choices"][0]

    return c["message"], c.get("finish_reason", "")


# ═══════════════════════════════════════════════════════════
# 5. 主循环（四步：请求 → 拿 tool_calls → 执行 → 回传再请求）
# ═══════════════════════════════════════════════════════════
def run(question, max_rounds=5):
    messages = [{"role": "user", "content": question}]

    print("=" * 70)
    print("问：%s" % question)
    print("=" * 70)

    for rnd in range(1, max_rounds + 1):
        print()
        print("── 第 %d 轮（messages %d 条）──────────────" % (rnd, len(messages)))

        msg, finish = call(messages)

        print("   finish_reason: %s" % finish)
        print("   content: %s" % (msg.get("content") or "（空）")[:60])

        # 没有工具调用 → 答完了
        if finish != "tool_calls" or not msg.get("tool_calls"):
            print()
            print("【最终答案】%s" % msg.get("content", "").strip())
            return

        # 有工具调用 → 执行
        print()
        print("   模型要调 %d 个工具：" % len(msg["tool_calls"]))

        # ① 回放模型的请求（不加这条，下一轮它不知道自己说过什么）
        messages.append({
            "role": "assistant",
            "content": msg.get("content", ""),
            "tool_calls": msg["tool_calls"],
        })

        for tc in msg["tool_calls"]:
            name = tc["function"]["name"]
            args_str = tc["function"]["arguments"]

            print("     · %s(%s)" % (name, args_str))

            # ② 真正执行
            result = execute(name, args_str)
            print("       → %s" % result)

            # ③ 结果回传（tool_call_id 必须和上面的一致）
            messages.append({
                "role": "tool",
                "tool_call_id": tc["id"],
                "content": result,
            })

    print("⚠️ 超过 %d 轮，停止" % max_rounds)


# ═══════════════════════════════════════════════════════════
if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--q", default="北京今天天气怎么样", help="要问的问题")
    args = p.parse_args()

    run(args.q)