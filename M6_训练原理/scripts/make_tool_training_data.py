r"""
make_tool_training_data.py —— 造工具调用训练数据（M6 实验 6-2）

【这个脚本要回答】

    模型是怎么"学会"输出 tool_calls 的？
    训练数据到底长什么样？

【怎么做的】

    1. 用 7B 对一批问题生成回答（带 4 个工具定义）
    2. 把模型的响应格式化成【训练样本】
    3. 对比"训练样本"和"推理响应"的差别

【关键理解】

    推理时看到的是：
        {"finish_reason": "tool_calls", "message": {"tool_calls": [...]}}

    训练时喂进去的是：
        {"messages": [
          {"role": "system", "content": "你可以用这些工具..."},
          {"role": "user", "content": "问题"},
          {"role": "assistant", "content": "", "tool_calls": [...]},
          {"role": "tool", "tool_call_id": "...", "content": "结果"},
          {"role": "assistant", "content": "最终回答"}
        ]}

    模型在训练时反复看到这个结构，
    于是学会了"什么时候输出 tool_calls"。

【用法】

    # 需要 7B 服务在跑
    python make_tool_training_data.py --generate 50
    python make_tool_training_data.py --check
"""

import argparse
import json
import os
import sys
import urllib.request
from datetime import datetime

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.abspath(os.path.join(HERE, "..", "data"))
OUT_FILE = os.path.join(OUT_DIR, "tool_calls_samples.jsonl")

BASE = "http://127.0.0.1:8083"
MODEL = "qwen7b-base"

# ============================================================
# 工具定义（复用 M4 的 4 个工具，精简版）
# ============================================================
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "calculator",
            "description": "计算数学表达式。适用：需要精确计算的数学题。不适用：查询事实、天气、时间。",
            "parameters": {
                "type": "object",
                "properties": {
                    "expression": {"type": "string", "description": "数学表达式，如 17*23"}
                },
                "required": ["expression"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_time",
            "description": "获取当前日期时间。适用：问几点、几号、星期几。不适用：计算、查资料。",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "查询城市天气。适用：问某地天气。不适用：计算、查资料、查时间。",
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {"type": "string", "description": "城市名，如 北京、上海"}
                },
                "required": ["city"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_knowledge",
            "description": "检索动漫知识库。适用：问某部动漫的制作公司、角色、设定。不适用：计算、天气、时间。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "检索关键词"}
                },
                "required": ["query"],
            },
        },
    },
]


# ============================================================
# 问题池：混合"该调工具"和"不该调"
# ============================================================
QUESTIONS = [
    # ---- 该调 calculator ----
    ("17 乘 23 等于几", "calculator"),
    ("帮我算一下 (100-30) 除以 2", "calculator"),
    ("365 除以 7 是多少", "calculator"),
    ("12 的平方是多少", "calculator"),
    ("88 加 99 减 7", "calculator"),
    ("如果一天工作 8 小时，一周工作 5 天，一共多少小时", "calculator"),

    # ---- 该调 get_time ----
    ("现在几点了", "get_time"),
    ("今天是星期几", "get_time"),
    ("现在是什么日期", "get_time"),
    ("距离月底还有多少天", "get_time"),

    # ---- 该调 get_weather ----
    ("北京今天天气怎么样", "get_weather"),
    ("上海现在多少度", "get_weather"),
    ("广州会下雨吗", "get_weather"),
    ("深圳天气如何", "get_weather"),

    # ---- 该调 search_knowledge ----
    ("《葬送的芙莉莲》是哪家动画公司做的", "search_knowledge"),
    ("五条悟的领域展开叫什么", "search_knowledge"),
    ("孤独摇滚里乐队叫什么名字", "search_knowledge"),
    ("进击的巨人里的三重墙叫什么", "search_knowledge"),
    ("赛博朋克边缘行者有几集", "search_knowledge"),

    # ---- 不该调（闲聊）----
    ("你好", None),
    ("你是谁", None),
    ("谢谢", None),
    ("今天心情不错", None),
    ("再见", None),
    ("你能做什么", None),

    # ---- 不该调（模型自己有知识）----
    ("一加一等于几", None),
    ("地球是圆的吗", None),
    ("中国首都是哪里", None),
]


def call_model(messages):
    body = {
        "model": MODEL,
        "messages": messages,
        "temperature": 0.1,
        "max_tokens": 300,
        "tools": TOOLS,
        "tool_choice": "auto",
    }
    req = urllib.request.Request(
        BASE + "/v1/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read().decode("utf-8"))


def fake_execute(name, arguments):
    """模拟工具执行（不真的调工具，返回假结果）。"""
    try:
        args = json.loads(arguments) if arguments else {}
    except Exception:
        args = {}

    if name == "calculator":
        expr = args.get("expression", "0")
        try:
            allowed = set("0123456789+-*/().% ")
            if all(c in allowed for c in expr):
                return json.dumps({"expression": expr, "result": eval(expr, {"__builtins__": {}}, {})},
                                  ensure_ascii=False)
        except Exception:
            pass
        return json.dumps({"error": "计算失败"}, ensure_ascii=False)

    if name == "get_time":
        now = datetime.now()
        return json.dumps({
            "datetime": now.strftime("%Y-%m-%d %H:%M:%S"),
            "weekday": ["周一", "周二", "周三", "周四", "周五", "周六", "周日"][now.weekday()],
        }, ensure_ascii=False)

    if name == "get_weather":
        city = args.get("city", "")
        mock = {"北京": ("晴", "25°C"), "上海": ("多云", "28°C"),
                "广州": ("雷阵雨", "31°C"), "深圳": ("多云", "30°C")}
        w = mock.get(city, ("未知", "?°C"))
        return json.dumps({"city": city, "weather": w[0], "temperature": w[1],
                           "note": "模拟数据"}, ensure_ascii=False)

    if name == "search_knowledge":
        q = args.get("query", "")
        return json.dumps({
            "found": True,
            "documents": [{"id": "DEMO", "title": "演示文档",
                           "content": "这是「%s」的模拟检索结果。" % q}],
        }, ensure_ascii=False)

    return json.dumps({"error": "未知工具"}, ensure_ascii=False)


def build_training_sample(question, conversation_messages):
    """
    把一次完整的推理对话，转成训练样本。

    conversation_messages 是完整的多轮结构：
        [user, assistant(tool_calls), tool(result), assistant(final)]
    
    训练样本 = 加上 system（工具定义说明）
    """
    system_content = (
        "你可以使用以下工具来回答问题：\n"
        + "\n".join("- %s: %s" % (t["function"]["name"], t["function"]["description"])
                    for t in TOOLS)
        + "\n\n需要时调用工具，不需要时直接回答。"
    )

    return {
        "messages": [{"role": "system", "content": system_content}] + conversation_messages
    }


def generate(count):
    os.makedirs(OUT_DIR, exist_ok=True)

    print("=" * 78)
    print("生成工具调用训练数据")
    print("=" * 78)
    print("服务：%s" % BASE)
    print("模型：%s" % MODEL)
    print("问题池：%d 条" % len(QUESTIONS))
    print("目标生成：%d 条" % count)
    print()

    # 检查服务
    try:
        urllib.request.urlopen(BASE + "/health", timeout=3)
    except Exception:
        print("[错误] 服务不可达：%s" % BASE)
        print()
        print("请先启动：")
        print('  python "...\\M5_服务化评测\\scripts\\serve_model.py" --model %s --port 8083 --ctx 4096' % MODEL)
        return 1

    samples = []
    n_tool = 0
    n_plain = 0

    for i, (q, expect) in enumerate(QUESTIONS[:count], 1):
        print("[%2d/%d] %s" % (i, min(count, len(QUESTIONS)), q))

        try:
            resp = call_model([{"role": "user", "content": q}])
        except Exception as e:
            print("      请求失败：%s" % e)
            continue

        choice = resp["choices"][0]
        msg = choice["message"]
        finish = choice.get("finish_reason", "")
        tcs = msg.get("tool_calls") or []

        conversation = [{"role": "user", "content": q}]

        if tcs:
            # 有工具调用
            print("      → 调用 %d 个工具：%s" % (
                len(tcs), ", ".join(t["function"]["name"] for t in tcs)))

            conversation.append({
                "role": "assistant",
                "content": msg.get("content", "") or "",
                "tool_calls": tcs,
            })

            for tc in tcs:
                name = tc["function"]["name"]
                args = tc["function"]["arguments"]
                result = fake_execute(name, args)
                conversation.append({
                    "role": "tool",
                    "tool_call_id": tc.get("id", "call_demo"),
                    "content": result,
                })

            # 第二轮：拿最终回答
            try:
                resp2 = call_model(conversation)
                final = resp2["choices"][0]["message"].get("content", "").strip()
            except Exception as e:
                final = "[获取最终回答失败]"

            conversation.append({"role": "assistant", "content": final})
            n_tool += 1
        else:
            # 没有工具调用
            print("      → 直接回答")
            conversation.append({
                "role": "assistant",
                "content": msg.get("content", "").strip(),
            })
            n_plain += 1

        samples.append(build_training_sample(q, conversation))

        # 每条都写盘（防止中途失败丢数据）
        with open(OUT_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(samples[-1], ensure_ascii=False) + "\n")

        print()

    print("=" * 78)
    print("生成完成")
    print("=" * 78)
    print("总数：%d" % len(samples))
    print("  带工具调用：%d" % n_tool)
    print("  直接回答：%d" % n_plain)
    print()
    print("保存到：%s" % OUT_FILE)
    return 0


def check():
    """检查已生成的样本结构。"""
    if not os.path.exists(OUT_FILE):
        print("[错误] 没有数据文件：%s" % OUT_FILE)
        print("先跑：python make_tool_training_data.py --generate 50")
        return 1

    rows = []
    with open(OUT_FILE, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))

    print("=" * 78)
    print("训练数据检查")
    print("=" * 78)
    print("文件：%s" % OUT_FILE)
    print("总条数：%d" % len(rows))
    print()

    # 统计
    with_tool = 0
    without_tool = 0
    malformed = 0

    for r in rows:
        msgs = r.get("messages", [])
        roles = [m.get("role") for m in msgs]
        has_tool = any(m.get("role") == "assistant" and m.get("tool_calls") for m in msgs)
        has_tool_role = "tool" in roles

        if has_tool and has_tool_role:
            with_tool += 1
        elif not has_tool:
            without_tool += 1
        else:
            malformed += 1

    print("结构统计：")
    print("  带完整工具调用（assistant.tool_calls + tool 消息）：%d" % with_tool)
    print("  纯文本对话（无工具）：%d" % without_tool)
    print("  格式不完整：%d" % malformed)
    print()

    # 展示一条带工具的样本
    for r in rows:
        msgs = r.get("messages", [])
        if any(m.get("tool_calls") for m in msgs):
            print("=" * 78)
            print("一条带工具调用的训练样本（完整结构）")
            print("=" * 78)
            print()
            for i, m in enumerate(msgs):
                role = m.get("role")
                content = (m.get("content") or "")
                extra = ""
                if m.get("tool_calls"):
                    extra = "  tool_calls=%d" % len(m["tool_calls"])
                if m.get("tool_call_id"):
                    extra = "  tool_call_id=%s" % m["tool_call_id"][:12]
                print("messages[%d]  role=%-10s 长度=%-4d%s" % (i, role, len(content), extra))
                if content:
                    print("              %s" % content[:60].replace("\n", " "))
            print()
            print("完整 JSON：")
            print(json.dumps(r, ensure_ascii=False, indent=2)[:1200])
            print()
            break

    print("=" * 78)
    print("关键理解")
    print("=" * 78)
    print()
    print("训练样本的 5 条消息结构：")
    print("  [0] system       ← 工具定义说明（这是『触发条件』）")
    print("  [1] user         ← 用户问题")
    print("  [2] assistant    ← content 为空 + tool_calls（这是模型要学会输出的）")
    print("  [3] tool         ← 工具执行结果")
    print("  [4] assistant    ← 基于工具结果的最终回答")
    print()
    print("模型在这个结构上反复训练，就学会了：")
    print("  『看到 system 里的工具清单 + 匹配的问题 → 输出 tool_calls』")
    print()

    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--generate", type=int, default=None, help="生成 N 条")
    parser.add_argument("--check", action="store_true", help="检查已有数据")
    parser.add_argument("--reset", action="store_true", help="清空已有数据")
    args = parser.parse_args()

    if args.reset:
        if os.path.exists(OUT_FILE):
            os.remove(OUT_FILE)
            print("已清空：%s" % OUT_FILE)
        return 0

    if args.check:
        return check()

    if args.generate:
        # 追加模式：先清空避免重复
        if os.path.exists(OUT_FILE):
            os.remove(OUT_FILE)
        return generate(args.generate)

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())