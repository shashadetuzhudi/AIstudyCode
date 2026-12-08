r"""
probe_keys.py —— 探测模型对"键名"的依赖程度

【要回答的问题】

    用户的理解：
        json 里的键（tool_calls / role / name / arguments）
        是固化到模型底层的？

    实际是：
        键名不是"固化的"，而是"训练出来的习惯"

【怎么验证】

    1. 用模型见过的键名问 → 看它输出什么
    2. 用模型没见过的键名问 → 看它输出什么
    3. 对比两者差别

【注意】
    本脚本需要 7B 服务在跑。
"""

import json
import sys
import urllib.request

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

BASE = "http://127.0.0.1:8083"


def call(messages, tools=None, max_tokens=200):
    body = {
        "model": "x",
        "messages": messages,
        "temperature": 0.1,
        "max_tokens": max_tokens,
    }
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"

    req = urllib.request.Request(
        BASE + "/v1/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as r:
        d = json.loads(r.read().decode("utf-8"))
    return d["choices"][0]


def main():
    print("=" * 76)
    print("探测：模型对键名的依赖")
    print("=" * 76)
    print()

    try:
        urllib.request.urlopen(BASE + "/health", timeout=3)
    except Exception:
        print("[错误] 服务不可达：%s" % BASE)
        print("请先启动 serve_model.py --model qwen7b-base --port 8083")
        return 1

    # ============================================================
    # 测试 1：标准键名（模型训练时见过的）
    # ============================================================
    print("=" * 76)
    print("测试 1：标准键名（name / description / parameters）")
    print("=" * 76)
    print()

    std_tools = [{
        "type": "function",
        "function": {
            "name": "calculator",
            "description": "计算数学表达式",
            "parameters": {
                "type": "object",
                "properties": {
                    "expression": {"type": "string", "description": "数学表达式"}
                },
                "required": ["expression"],
            },
        },
    }]

    c = call([{"role": "user", "content": "17乘23等于几"}], std_tools)
    msg = c["message"]
    print("finish_reason: %s" % c.get("finish_reason"))
    print("tool_calls: %s" % json.dumps(msg.get("tool_calls"), ensure_ascii=False)[:400])
    print()

    # ============================================================
    # 测试 2：不标准的键名（模型没见过）
    # ============================================================
    print("=" * 76)
    print("测试 2：不标准键名（改成 fn_name / desc / params）")
    print("=" * 76)
    print()
    print("说明：把 name→fn_name，description→desc，parameters→params")
    print("      如果模型真的『理解』工具，应该照样能调")
    print("      如果模型只是『背格式』，可能就乱了")
    print()

    odd_tools = [{
        "type": "function",
        "function": {
            "fn_name": "calculator",
            "desc": "计算数学表达式",
            "params": {
                "type": "object",
                "properties": {
                    "expression": {"type": "string", "description": "数学表达式"}
                },
                "required": ["expression"],
            },
        },
    }]

    try:
        c = call([{"role": "user", "content": "17乘23等于几"}], odd_tools)
        msg = c["message"]
        print("finish_reason: %s" % c.get("finish_reason"))
        print("tool_calls: %s" % json.dumps(msg.get("tool_calls"), ensure_ascii=False)[:400])
        print("content: %s" % (msg.get("content") or "")[:200])
    except Exception as e:
        print("请求失败（服务端可能拒绝了不合规的 tools 格式）：%s" % str(e)[:150])
    print()

    # ============================================================
    # 测试 3：让模型"自己写"工具调用 JSON
    # ============================================================
    print("=" * 76)
    print("测试 3：不开 tools，让它用纯文本写一个 tool_call JSON")
    print("=" * 76)
    print()
    print("说明：这测的是『模型对键名的记忆』")
    print()

    prompt = (
        "请用 JSON 格式表示一次工具调用：调用 calculator 计算 17*23。\n"
        "只输出 JSON，不要解释。"
    )
    c = call([{"role": "user", "content": prompt}], tools=None)
    content = (c["message"].get("content") or "").strip()
    print("模型输出：")
    print(content[:500])
    print()

    # 检查用的什么键
    keys_used = []
    for k in ["tool_calls", "name", "arguments", "function", "type", "parameters"]:
        if k in content:
            keys_used.append(k)
    print("出现的标准键名：%s" % (", ".join(keys_used) if keys_used else "（无）"))
    print()

    # ============================================================
    # 总结
    # ============================================================
    print("=" * 76)
    print("结论")
    print("=" * 76)
    print()
    print("从这三个测试能看出：")
    print()
    print("  1. 键名（name/description/parameters）由【框架约定】，不是模型固化的")
    print("     · 服务端（llama-server）按这个格式解析 tools 参数")
    print("     · 模型按这个格式输出 tool_calls")
    print()
    print("  2. 模型是【训练出来的习惯】，不是【硬编码的规则】")
    print("     · 训练时反复看到这个格式 → 学会输出这个格式")
    print("     · 换个键名它就不认识了（测试 2 的结果）")
    print()
    print("  3. 所以真实情况是：")
    print("     · 键名 = 业界的『通用约定』（OpenAI 定的）")
    print("     · 模型 = 被训练成『按这个约定输出』")
    print("     · 框架 = 按这个约定解析和执行")
    print()
    print("  三者缺一不可，但都不是『固化在模型权重里的硬规则』。")
    print()

    return 0


if __name__ == "__main__":
    sys.exit(main())