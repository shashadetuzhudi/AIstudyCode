r"""
tools.py —— 工具定义与执行器（M4 核心模块）

【这个文件做什么】

    1. 定义有哪些工具（给模型看的 schema）
    2. 真正执行这些工具（模型说"要调"，这里真的调）

【关键理解：两套东西要对应】

    ┌──────────────────────┐        ┌──────────────────┐
    │ TOOLS（给模型看的）    │        │ FUNCTIONS（实际执行）│
    │ JSON Schema 描述       │  ←→   │ Python 函数        │
    │ name/description/参数  │        │ name 必须一致！     │
    └──────────────────────┘        └──────────────────┘

    模型只看得到左边的 description，
    它靠 description 判断"什么时候该用哪个工具"。

【为什么 description 这么重要】

    模型不知道你的函数里写了什么，它只读 description。

    反面：
        "description": "计算器"

    正面：
        "description": "计算数学表达式，支持加减乘除和括号。
                        用于需要精确计算的场景，比如 17*23。
                        不用于查资料、查时间。"

    写得越清楚，模型选得越准。这是工具调用最常见的调优点。

【工具清单】

    calculator          计算数学表达式
    get_time            查当前时间
    search_knowledge    检索动漫知识库（复用 M3 的检索器）
    get_weather         查天气（模拟数据，不联网）

【用法】

    from tools import TOOLS, execute

    # 发给模型的
    body["tools"] = TOOLS

    # 模型返回 tool_calls 后
    result = execute("calculator", '{"expression": "17*23"}')
"""

import json
import os
import sys
from datetime import datetime

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


# ============================================================
# 工具 ①：计算器
# ============================================================
def calculator(expression: str) -> str:
    """
    算数学表达式。

    安全考虑：不能用裸 eval，要限制 builtins 和可用字符。
    """
    # 白名单字符检查
    allowed = set("0123456789+-*/().% ")
    if not all(c in allowed for c in expression):
        return json.dumps({"error": "表达式含非法字符，只支持数字和 + - * / ( )"},
                          ensure_ascii=False)

    try:
        # 禁用 builtins，防止执行任意代码
        result = eval(expression, {"__builtins__": {}}, {})
        # 处理浮点数精度问题
        if isinstance(result, float):
            if result == int(result):
                result = int(result)
            else:
                result = round(result, 10)
        return json.dumps({"expression": expression, "result": result},
                          ensure_ascii=False)
    except ZeroDivisionError:
        return json.dumps({"error": "除数不能为 0"}, ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error": "计算失败：%s" % str(e)}, ensure_ascii=False)


# ============================================================
# 工具 ②：当前时间
# ============================================================
def get_time(timezone: str = "local") -> str:
    """返回当前时间。"""
    now = datetime.now()
    weekdays = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
    return json.dumps({
        "datetime": now.strftime("%Y-%m-%d %H:%M:%S"),
        "weekday": weekdays[now.weekday()],
        "date": now.strftime("%Y年%m月%d日"),
        "time": now.strftime("%H:%M"),
    }, ensure_ascii=False)


# ============================================================
# 工具 ③：动漫知识库检索（复用 M3）
# ============================================================
_RETRIEVER = None


def _get_retriever():
    """懒加载 M3 的混合检索器（第一次调用时才初始化）。"""
    global _RETRIEVER
    if _RETRIEVER is None:
        m3_scripts = r"F:\DeepSeekProject\2026-11-27-本地AI训练入门\M3_RAG\scripts"
        if m3_scripts not in sys.path:
            sys.path.insert(0, m3_scripts)
        from retriever_hybrid import HybridRetriever
        knowledge = r"F:\DeepSeekProject\2026-11-27-本地AI训练入门\M3_RAG\data\anime_knowledge.md"
        _RETRIEVER = HybridRetriever(knowledge)
    return _RETRIEVER


def search_knowledge(query: str, top_k: int = 2) -> str:
    """
    检索动漫知识库。

    返回检索到的原文片段，让模型自己组织答案。
    """
    try:
        r = _get_retriever()
        results = r.search(query, top_k=int(top_k))

        if not results:
            return json.dumps({"found": False, "message": "知识库中没有找到相关内容"},
                              ensure_ascii=False)

        docs = []
        for doc, score in results:
            docs.append({
                "id": doc["id"],
                "title": doc["title"],
                "content": doc["content"][:600],
                "score": round(float(score), 4),
            })

        return json.dumps({"found": True, "count": len(docs), "documents": docs},
                          ensure_ascii=False)
    except Exception as e:
        return json.dumps({"error": "检索失败：%s" % str(e)}, ensure_ascii=False)


# ============================================================
# 工具 ④：天气（模拟数据）
# ============================================================
_FAKE_WEATHER = {
    "北京": {"weather": "晴", "temp": "25°C", "wind": "北风 3 级"},
    "上海": {"weather": "多云", "temp": "28°C", "wind": "东南风 2 级"},
    "广州": {"weather": "雷阵雨", "temp": "31°C", "wind": "南风 4 级"},
    "深圳": {"weather": "多云", "temp": "30°C", "wind": "东南风 3 级"},
    "杭州": {"weather": "晴转多云", "temp": "27°C", "wind": "东风 2 级"},
}


def get_weather(city: str) -> str:
    """
    查天气（模拟数据，不联网）。

    这是刻意设计的假工具，用来测"工具返回的内容有没有被用上"。
    """
    city = city.strip()
    info = _FAKE_WEATHER.get(city)
    if not info:
        return json.dumps({
            "error": "查不到该城市",
            "message": "数据源里没有 %s 的天气信息" % city,
        }, ensure_ascii=False)
    return json.dumps({
        "city": city,
        "weather": info["weather"],
        "temperature": info["temp"],
        "wind": info["wind"],
        "note": "模拟数据，非真实天气",
    }, ensure_ascii=False)


# ============================================================
# 给模型看的工具定义
# ============================================================
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "calculator",
            "description": (
                "计算数学表达式并返回精确结果。支持加减乘除和括号。"
                "适用场景：需要精确计算的数学题，比如 17*23、(100-30)/2。"
                "不适用：查询事实、天气、时间、资料。"
                "禁止用这个工具做知识检索。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "expression": {
                        "type": "string",
                        "description": "数学表达式，如 17*23 或 (100-30)/2",
                    }
                },
                "required": ["expression"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_time",
            "description": (
                "获取当前日期和时间。"
                "适用场景：用户问现在几点、今天几号、星期几。"
                "不适用：计算、查资料。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "timezone": {
                        "type": "string",
                        "description": "时区，默认 local（本机时区）",
                    }
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_knowledge",
            "description": (
                "检索动漫知识库，返回相关资料的原文。"
                "知识库包含：葬送的芙莉莲、赛博朋克边缘行者、间谍过家家、咒术回战、"
                "进击的巨人、孤独摇滚、辉夜大小姐、Re:从零开始、灌篮高手、攻壳机动队、"
                "新世纪福音战士、你的名字、鬼灭之刃、来自深渊、命运石之门等动漫的详细信息。"
                "适用场景：用户问某部动漫的制作公司、角色、设定、集数等具体信息。"
                "不适用：数学计算、查时间。"
                "注意：知识库里没有的内容，检索会返回 found=false，此时应诚实告知用户。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "检索查询，用关键词或自然语言描述",
                    },
                    "top_k": {
                        "type": "integer",
                        "description": "返回几条结果，默认 2",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": (
                "查询指定城市的天气。"
                "适用场景：用户问某地天气怎么样。"
                "不适用：计算、查动漫资料、查时间。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {
                        "type": "string",
                        "description": "城市名，如 北京、上海、广州",
                    }
                },
                "required": ["city"],
            },
        },
    },
]


# ============================================================
# 执行器
# ============================================================
FUNCTIONS = {
    "calculator": calculator,
    "get_time": get_time,
    "search_knowledge": search_knowledge,
    "get_weather": get_weather,
}


def execute(name: str, arguments: str) -> str:
    """
    执行工具。模型给的 arguments 是 JSON 字符串。

    返回：字符串形式的结果（会作为 role=tool 的 content 塞回去）
    """
    fn = FUNCTIONS.get(name)
    if fn is None:
        return json.dumps({"error": "未知工具：%s" % name}, ensure_ascii=False)

    # 解析参数
    try:
        if isinstance(arguments, str):
            args = json.loads(arguments) if arguments.strip() else {}
        else:
            args = arguments or {}
    except json.JSONDecodeError as e:
        return json.dumps({"error": "参数不是合法 JSON：%s" % e}, ensure_ascii=False)

    # 调用（只传函数签名里有的参数，避免模型多传导致 TypeError）
    try:
        import inspect
        sig = inspect.signature(fn)
        valid = {k: v for k, v in args.items() if k in sig.parameters}
        return fn(**valid)
    except Exception as e:
        return json.dumps({"error": "工具执行异常：%s" % str(e)}, ensure_ascii=False)


# ============================================================
# 自测
# ============================================================
if __name__ == "__main__":
    print("=" * 72)
    print("工具自测（不调模型，只测执行器）")
    print("=" * 72)
    print()

    tests = [
        ("calculator", '{"expression": "17*23"}'),
        ("calculator", '{"expression": "(100-30)/2"}'),
        ("calculator", '{"expression": "1/0"}'),
        ("calculator", '{"expression": "import os"}'),
        ("get_time", '{}'),
        ("get_weather", '{"city": "北京"}'),
        ("get_weather", '{"city": "火星"}'),
        ("unknown_tool", '{}'),
        ("calculator", '不是json'),
    ]

    for name, args in tests:
        print("[%s] %s" % (name, args))
        result = execute(name, args)
        print("  → %s" % result[:150])
        print()

    print("=" * 72)
    print("工具定义（发给模型的部分）")
    print("=" * 72)
    print()
    for t in TOOLS:
        f = t["function"]
        print("- %s" % f["name"])
        print("  描述：%s" % f["description"][:70])
        req = f["parameters"].get("required", [])
        print("  必填参数：%s" % (", ".join(req) if req else "（无）"))
        print()