import json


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
    }
]


# ============================================================
# 执行器
# ============================================================
FUNCTIONS = {
    "calculator": calculator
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
        ("calculator", '{"expression": "import os"}')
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