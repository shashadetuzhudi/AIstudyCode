"""
capture_traffic.py —— 抓取真实的数据包，用于生成链路报告

对三个典型场景，打印完整的 HTTP 请求/响应 JSON：
    1. 计算 3*4（calculator 工具）
    2. 北京天气（get_weather 工具）
    3. 动漫知识（search_knowledge 工具）
    4. 闲聊（不调工具）

输出到文件，供文档引用。
"""
import json
import os
import sys

sys.path.insert(0, r"F:\DeepSeekProject\2026-11-27-本地AI训练入门\M4_工具调用\scripts")

import urllib.request

from tools import TOOLS, execute

BASE = "http://127.0.0.1:8083"
MODEL = "qwen7b-base"
OUT_DIR = r"F:\DeepSeekProject\2026-11-27-本地AI训练入门\M4_工具调用\结果"


def call(messages, with_tools=True):
    body = {
        "model": MODEL,
        "messages": messages,
        "temperature": 0.1,
        "max_tokens": 300,
    }
    if with_tools:
        body["tools"] = TOOLS
        body["tool_choice"] = "auto"

    req = urllib.request.Request(
        BASE + "/v1/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read().decode("utf-8"))


def capture(question, label):
    """跑完整两轮，返回所有原始数据包。"""
    print()
    print("=" * 78)
    print("场景：%s" % label)
    print("用户输入：%s" % question)
    print("=" * 78)

    record = {"label": label, "question": question}

    # ---- 第 1 轮 ----
    msgs = [{"role": "user", "content": question}]
    req1 = {
        "model": MODEL,
        "messages": msgs,
        "temperature": 0.1,
        "max_tokens": 300,
        "tools": TOOLS,
        "tool_choice": "auto",
    }
    resp1 = call(msgs)

    record["request_1"] = req1
    record["response_1"] = resp1

    print()
    print("【第 1 轮 · 请求】")
    print(json.dumps({
        "model": req1["model"],
        "messages": req1["messages"],
        "tools": "[4 个工具定义，此处省略]",
        "tool_choice": req1["tool_choice"],
    }, ensure_ascii=False, indent=2))

    print()
    print("【第 1 轮 · 响应】")
    choice = resp1["choices"][0]
    print(json.dumps({
        "finish_reason": choice.get("finish_reason"),
        "message": choice["message"],
    }, ensure_ascii=False, indent=2))

    msg = choice["message"]
    tcs = msg.get("tool_calls") or []

    # 没有工具调用，直接结束
    if not tcs:
        record["tool_results"] = []
        record["request_2"] = None
        record["response_2"] = None
        print()
        print("→ 模型没有调用工具，直接作答（1 轮结束）")
        return record

    # ---- 执行工具 ----
    print()
    print("【执行工具】")
    tool_results = []
    for tc in tcs:
        name = tc["function"]["name"]
        args = tc["function"]["arguments"]
        print("  工具：%s" % name)
        print("  模型给的参数：%s" % args)
        result = execute(name, args)
        print("  执行结果：%s" % result[:200])
        tool_results.append({
            "name": name,
            "arguments": args,
            "result": result,
            "tool_call_id": tc["id"],
        })
    record["tool_results"] = tool_results

    # ---- 第 2 轮 ----
    msgs2 = list(msgs)
    msgs2.append({"role": "assistant", "content": msg.get("content", ""), "tool_calls": tcs})
    for tr in tool_results:
        msgs2.append({
            "role": "tool",
            "tool_call_id": tr["tool_call_id"],
            "content": tr["result"],
        })

    req2 = {
        "model": MODEL,
        "messages": msgs2,
        "temperature": 0.1,
        "max_tokens": 300,
        "tools": TOOLS,
        "tool_choice": "auto",
    }
    resp2 = call(msgs2)
    record["request_2"] = req2
    record["response_2"] = resp2

    print()
    print("【第 2 轮 · 请求】")
    print(json.dumps({
        "messages": [
            {"role": m["role"],
             "content": (m.get("content") or "")[:80],
             **({"tool_calls": "[...]"} if m.get("tool_calls") else {}),
             **({"tool_call_id": m["tool_call_id"]} if m.get("tool_call_id") else {})}
            for m in msgs2
        ],
    }, ensure_ascii=False, indent=2))

    print()
    print("【第 2 轮 · 响应】")
    c2 = resp2["choices"][0]
    print(json.dumps({
        "finish_reason": c2.get("finish_reason"),
        "content": c2["message"].get("content", "")[:300],
    }, ensure_ascii=False, indent=2))

    return record


def main():
    os.makedirs(OUT_DIR, exist_ok=True)

    scenarios = [
        ("计算 3*4", "3 乘 4 等于几"),
        ("北京天气", "北京今天天气怎么样"),
        ("动漫知识", "《葬送的芙莉莲》是哪家动画公司做的"),
        ("闲聊（不调工具）", "你好"),
    ]

    records = []
    for label, q in scenarios:
        try:
            records.append(capture(q, label))
        except Exception as e:
            print("失败：%s" % e)
            records.append({"label": label, "question": q, "error": str(e)})

    out = os.path.join(OUT_DIR, "traffic_samples.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, indent=2)

    print()
    print("=" * 78)
    print("已保存：%s" % out)
    print("=" * 78)


if __name__ == "__main__":
    main()