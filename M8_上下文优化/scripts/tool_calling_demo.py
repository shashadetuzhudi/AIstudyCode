r"""
tool_calling_demo.py —— 工具调用完整流程（单文件版）

═══════════════════════════════════════════════════════════════════════════════
【这个文件是什么】

    把"工具调用"的每一个环节都摊开放在一个文件里，让你从头读到尾。

    没有 import 自己的模块，没有多余抽象。
    只有：一个工具 + 一个 execute + 一次完整的模型对话。

    文件比较长（约 500 行），但按编号从头读就行。

═══════════════════════════════════════════════════════════════════════════════
【代码结构导航】

    【第 1 部分】工具的实现         —— 真正干活的 Python 函数
    【第 2 部分】工具的说明书       —— 给模型看的 JSON Schema
    【第 3 部分】工具注册表        —— 名字 → 函数 的对照表
    【第 4 部分】execute()         —— 唯一的执行入口（网关）
    【第 5 部分】调模型的函数       —— 发 HTTP 请求
    【第 6 部分】主循环            —— 把上面串起来的四步
    【第 7 部分】自测             —— 不调模型，只测工具
    【第 8 部分】演示             —— 跑三个真实场景

═══════════════════════════════════════════════════════════════════════════════
【核心认知（读代码前先记住这三条）】

    ① 模型不会执行任何东西
       它只会输出一段 JSON：{"name": "calculator", "arguments": "..."}

    ② 真正执行的是你的代码
       就是这个文件里的 execute()

    ③ 执行结果要"回传"给模型
       用 {"role": "tool", "content": "结果"} 塞回对话历史
       模型看到结果，才能组织成自然语言回答

═══════════════════════════════════════════════════════════════════════════════
【怎么运行】

    # 前提：8083 服务在跑
    python tool_calling_demo.py

    # 自定义问题
    python tool_calling_demo.py --q "365 除以 7 是多少"

    # 只看自测部分（不调模型）
    python tool_calling_demo.py --self-test
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

# Windows 控制台中文乱码修复（这一步不能省，否则 print 中文会崩）
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


# 服务地址（你开好的 8083）
BASE_URL = "http://127.0.0.1:8083"
MODEL_NAME = "qwen7b-base"      # 服务端实际用什么模型都行，这个字段会被忽略


# ═══════════════════════════════════════════════════════════════════════════
#
#  第 1 部分：工具的实现
#
#  【这是什么】真正干活的 Python 函数
#  【模型能看到吗】看不到
#  【谁来调它】execute() 调用它
#
#  这里只定义一个工具：calculator（计算器）
#  选它是因为：逻辑简单、结果确定（17*23 就是 391）、不需要外部依赖
#
# ═══════════════════════════════════════════════════════════════════════════

def calculator(expression: str) -> str:
    """
    计算数学表达式。

    【参数】
        expression: 数学表达式字符串，如 "17*23"、"(100-30)/2"

    【返回值】
        一个 JSON 字符串。注意：必须是字符串，不能是 dict。
        因为 OpenAI 协议要求 role="tool" 消息的 content 是字符串。

    【为什么返回 JSON 而不是纯数字】
        结构化数据模型更容易理解，也方便加错误信息。

    【为什么不用裸 eval】
        裸 eval 能执行任意代码，比如 "import os" 或 "__import__('os').system('rm -rf /')"。
        所以要先做字符白名单检查，再禁用 builtins。
    """

    # ---- 步骤 1：参数校验 ----
    # 模型有可能传空字符串，要挡住
    if not expression or not expression.strip():
        return json.dumps({
            "error": "MISSING_PARAM",
            "message": "缺少 expression 参数"
        }, ensure_ascii=False)

    # ---- 步骤 2：安全检查 ----
    # 只允许数字和四个运算符 + 括号 + 小数点 + 百分号 + 空格
    allowed_chars = set("0123456789+-*/().% ")
    illegal = [c for c in expression if c not in allowed_chars]
    if illegal:
        return json.dumps({
            "error": "ILLEGAL_CHAR",
            "message": "表达式含非法字符：%s。只支持数字和 + - * / ( )" % "".join(illegal[:5])
        }, ensure_ascii=False)

    # ---- 步骤 3：真正计算 ----
    try:
        # eval 的第二个参数 {"__builtins__": {}} 是禁用所有内置函数
        # 这样即使有人绕过字符检查，也执行不了 __import__ 之类的东西
        result = eval(expression, {"__builtins__": {}}, {})

        # 处理浮点数：3.0 显示成 3，而不是 3.0
        if isinstance(result, float):
            if result == int(result):
                result = int(result)
            else:
                result = round(result, 10)

        # ---- 步骤 4：返回结构化结果 ----
        return json.dumps({
            "expression": expression,
            "result": result
        }, ensure_ascii=False)

    except ZeroDivisionError:
        return json.dumps({
            "error": "DIVIDE_BY_ZERO",
            "message": "除数不能为 0"
        }, ensure_ascii=False)

    except Exception as e:
        # 兜底：任何意外都变成可读的错误，而不是抛异常
        return json.dumps({
            "error": "COMPUTE_ERROR",
            "message": "计算失败：%s" % str(e)[:100]
        }, ensure_ascii=False)


# ═══════════════════════════════════════════════════════════════════════════
#
#  第 2 部分：工具的说明书（给模型看的）
#
#  【这是什么】一份 JSON Schema，描述"有个工具叫 calculator，能做什么，要什么参数"
#  【谁看】模型
#  【怎么用】每次请求时随 tools 字段发过去
#
#  ⚠️ 这是整个工具调用里最重要的部分
#     模型靠 description 判断"什么时候该用这个工具"
#     写不清楚，模型就不会调，或者乱调
#
# ═══════════════════════════════════════════════════════════════════════════

TOOL_SCHEMA = {
    "type": "function",           # 固定写法，表示这是个函数工具
    "function": {
        # ---- 工具名 ----
        # 必须和注册表（第 3 部分）里的键完全一致，否则 execute 找不到
        "name": "calculator",

        # ---- 描述 ----
        # 【关键】模型只看得到这段文字，看不到你的代码
        # 好的 description 要包含四件事：
        #   1. 功能：能做什么
        #   2. 适用：什么场景该用
        #   3. 不适用：什么场景不该用  ← 这一条最容易漏，但最重要
        #   4. 示例：帮模型建立参数和问题的对应关系
        "description": (
            "计算数学表达式并返回精确结果。支持加减乘除和括号。\n"
            "【适用场景】需要精确计算的数学题，比如 17*23、(100-30)/2、365/7。\n"
            "【不适用】查询事实、查询天气、查询时间、检索资料。\n"
            "【示例】用户问「17 乘 23 等于几」→ 传 expression='17*23'"
        ),

        # ---- 参数定义 ----
        "parameters": {
            "type": "object",
            "properties": {
                "expression": {
                    "type": "string",
                    # 参数描述也要给示例，模型据此知道该怎么填
                    "description": "数学表达式。示例：17*23、(100-30)/2、365/7"
                }
            },
            # 必填参数列表
            # 如果漏写，模型可能一个参数都不传
            "required": ["expression"],
        },
    },
}


# ═══════════════════════════════════════════════════════════════════════════
#
#  第 3 部分：工具注册表
#
#  【这是什么】一个字典，把"工具名"映射到"真正执行的函数"
#  【为什么需要】execute() 拿到模型给的 name 后，要能查到对应的函数
#
#  ⚠️ 键必须和 TOOL_SCHEMA 里的 "name" 一字不差
#
# ═══════════════════════════════════════════════════════════════════════════

TOOL_FUNCTIONS = {
    "calculator": calculator,        # ← 键 "calculator" 对应上面定义的函数
}


# ═══════════════════════════════════════════════════════════════════════════
#
#  第 4 部分：execute() —— 唯一的执行入口
#
#  【这是什么】网关。模型说"我要调 calculator"，这里负责真的去调
#  【谁调它】主循环（第 6 部分）
#  【它的职责】四件事，每件都不能省
#
#      ① 查表：名字对不对？有没有这个工具？
#      ② 解析：参数是 JSON 字符串，要转成字典
#      ③ 过滤：只传函数签名里有的参数（防模型多传）
#      ④ 兜底：任何异常都变成错误 JSON，不让程序崩
#
# ═══════════════════════════════════════════════════════════════════════════

def execute(name: str, arguments: str) -> str:
    """
    执行一个工具。

    【参数】
        name:       工具名，来自模型输出的 tool_calls[i].function.name
        arguments:  参数，来自模型输出的 tool_calls[i].function.arguments
                    ⚠️ 注意：这是【字符串】，不是字典！
                         模型返回的是 '{"expression": "17*23"}' 这样的文本

    【返回值】
        永远是字符串。成功时是结果 JSON，失败时是错误 JSON。
        ⚠️ 这个函数永远不抛异常 —— 因为抛异常会让整个对话循环崩掉。

    【为什么参数是字符串】
        这是 OpenAI 协议的规定。模型生成的 arguments 是一个 JSON 文本，
        需要你自己 json.loads 解析。新手最常踩的坑就是直接当字典用。
    """

    print("  [execute 开始] 工具=%s 参数=%s" % (name, arguments))

    # ─────────────────────────────────────────────────────────
    # 步骤 ① 查表：这个工具存在吗？
    # ─────────────────────────────────────────────────────────
    fn = TOOL_FUNCTIONS.get(name)

    if fn is None:
        # 模型可能"幻觉"出一个不存在的工具名，必须兜住
        print("  [execute] ❌ 未知工具")
        return json.dumps({
            "error": "UNKNOWN_TOOL",
            "message": "没有名为 %s 的工具。可用工具：%s" % (
                name, ", ".join(TOOL_FUNCTIONS.keys()))
        }, ensure_ascii=False)

    # ─────────────────────────────────────────────────────────
    # 步骤 ② 解析：字符串 → 字典
    # ─────────────────────────────────────────────────────────
    try:
        if isinstance(arguments, str):
            # 空字符串要特殊处理，json.loads("") 会报错
            args = json.loads(arguments) if arguments.strip() else {}
        else:
            args = arguments or {}
    except json.JSONDecodeError as e:
        print("  [execute] ❌ JSON 解析失败")
        return json.dumps({
            "error": "BAD_JSON",
            "message": "参数不是合法的 JSON：%s。收到的原文：%s" % (str(e)[:80], arguments[:100])
        }, ensure_ascii=False)

    if not isinstance(args, dict):
        return json.dumps({
            "error": "BAD_ARGS",
            "message": "参数必须是 JSON 对象，收到的是 %s" % type(args).__name__
        }, ensure_ascii=False)

    print("  [execute] 解析后参数=%s" % json.dumps(args, ensure_ascii=False))

    # ─────────────────────────────────────────────────────────
    # 步骤 ③ 过滤：只传函数签名里有的参数
    # ─────────────────────────────────────────────────────────
    # 为什么需要？
    #   模型有时会多传参数，比如 calculator(expression="17*23", unit="个")
    #   直接 fn(**args) 会报 TypeError: unexpected keyword argument 'unit'
    #
    # 做法：用 inspect 拿到函数的参数名，只保留匹配的
    import inspect
    sig = inspect.signature(fn)
    valid_params = set(sig.parameters.keys())

    filtered = {}
    dropped = []
    for k, v in args.items():
        if k in valid_params:
            filtered[k] = v
        else:
            dropped.append(k)

    if dropped:
        print("  [execute] ⚠️ 丢弃多余参数：%s" % ", ".join(dropped))

    # ─────────────────────────────────────────────────────────
    # 步骤 ④ 执行（带兜底）
    # ─────────────────────────────────────────────────────────
    try:
        result = fn(**filtered)
        print("  [execute] ✅ 执行成功，结果长度=%d" % len(result))
        return result

    except TypeError as e:
        # 参数不对，比如必填参数没传
        print("  [execute] ❌ 参数错误")
        return json.dumps({
            "error": "BAD_PARAMS",
            "message": "参数不匹配：%s。该工具需要：%s" % (
                str(e)[:80], ", ".join(valid_params))
        }, ensure_ascii=False)

    except Exception as e:
        # 任何其他异常
        print("  [execute] ❌ 执行异常")
        return json.dumps({
            "error": "INTERNAL_ERROR",
            "message": "工具执行异常：%s" % str(e)[:100]
        }, ensure_ascii=False)


# ═══════════════════════════════════════════════════════════════════════════
#
#  第 5 部分：调模型（发 HTTP 请求）
#
#  【这是什么】把 messages 和 tools 发给 llama-server，拿回响应
#  【为什么单独抽出来】主循环要调两次（第一次带工具，第二次带结果）
#
# ═══════════════════════════════════════════════════════════════════════════

def call_model(messages, with_tools=True, verbose=True):
    """
    调一次模型。

    【参数】
        messages:   对话历史，[{"role": "user", "content": "..."}, ...]
        with_tools: 要不要带工具定义

    【返回值】
        dict，包含：
            content       模型说的话（可能为空）
            tool_calls    模型请求的工具调用列表（可能为空）
            finish_reason "stop" 表示答完了，"tool_calls" 表示要调工具
            elapsed       耗时秒数

    【关键理解】
        finish_reason 是判断"要不要执行工具"的唯一依据：
            "tool_calls" → 有工具要调，继续循环
            "stop"       → 答完了，退出循环
    """

    # ---- 组装请求体 ----
    body = {
        "model": MODEL_NAME,
        "messages": messages,
        "temperature": 0.1,      # 工具调用要低温度，求稳定
        "max_tokens": 300,
    }

    if with_tools:
        body["tools"] = [TOOL_SCHEMA]       # ← 只在第一次请求时带
        body["tool_choice"] = "auto"        # auto=让模型自己决定调不调

    # ---- 发请求 ----
    req = urllib.request.Request(
        BASE_URL + "/v1/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    if verbose:
        print()
        print("  ┌─ 请求 ─────────────────────────────────────────")
        print("  │ messages: %d 条" % len(messages))
        for i, m in enumerate(messages):
            role = m.get("role")
            content = (m.get("content") or "")[:40].replace("\n", " ")
            extra = ""
            if m.get("tool_calls"):
                extra = " [含 %d 个 tool_calls]" % len(m["tool_calls"])
            if m.get("tool_call_id"):
                extra = " [tool_call_id=%s]" % m["tool_call_id"][:10]
            print("  │   [%d] %-10s %s%s" % (i, role, content, extra))
        print("  │ tools: %s" % ("已附带 1 个工具" if with_tools else "无"))
        print("  └────────────────────────────────────────────────")

    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")
        raise RuntimeError("HTTP %d: %s" % (e.code, err_body[:300]))
    elapsed = time.time() - t0

    # ---- 解析响应 ----
    choice = data["choices"][0]
    msg = choice["message"]

    result = {
        "content": msg.get("content") or "",
        "tool_calls": msg.get("tool_calls") or [],
        "finish_reason": choice.get("finish_reason", ""),
        "elapsed": elapsed,
        "raw_message": msg,       # 保留原始 message，回放时要原样塞回去
    }

    if verbose:
        print()
        print("  ┌─ 响应（%.1f 秒）─────────────────────────────" % elapsed)
        print("  │ finish_reason: %s" % result["finish_reason"])
        print("  │ content: %s" % (result["content"][:80] or "（空）"))
        if result["tool_calls"]:
            print("  │ tool_calls: %d 个" % len(result["tool_calls"]))
            for tc in result["tool_calls"]:
                print("  │   · name=%s" % tc["function"]["name"])
                print("  │     arguments=%s" % tc["function"]["arguments"])
                print("  │     id=%s" % tc.get("id", "")[:16])
        print("  └────────────────────────────────────────────────")

    return result


# ═══════════════════════════════════════════════════════════════════════════
#
#  第 6 部分：主循环 —— 把上面所有部分串起来
#
#  这是工具调用的"四步循环"：
#
#      ① 发请求（带 tools）
#           ↓
#      ② 模型返回 tool_calls
#           ↓
#      ③ execute() 执行，结果塞进 messages
#           ↓
#      ④ 再发请求（带结果）
#           ↓
#      模型返回最终答案 → 结束
#
# ═══════════════════════════════════════════════════════════════════════════

def chat_with_tools(user_input, max_rounds=5, verbose=True):
    """
    完整的工具调用对话。

    【参数】
        user_input: 用户的问题
        max_rounds: 最多循环几轮（防死循环）

    【返回值】
        dict，包含最终答案和完整过程
    """

    print("=" * 78)
    print("用户：" + user_input)
    print("=" * 78)

    # ─────────────────────────────────────────────────────────
    # 初始化：对话历史只有一条用户消息
    # ─────────────────────────────────────────────────────────
    messages = [
        {"role": "user", "content": user_input}
    ]

    all_tool_calls = []
    t_start = time.time()

    # ─────────────────────────────────────────────────────────
    # 循环（最多 max_rounds 轮）
    # ─────────────────────────────────────────────────────────
    for round_no in range(1, max_rounds + 1):

        print()
        print("╔═══════════════════════════════════════════════════════════╗")
        print("║  第 %d 轮                                                  ║" % round_no)
        print("╚═══════════════════════════════════════════════════════════╝")

        # ═════════════════════════════════════════════════════
        # 【步骤 ①】发请求，带上工具定义
        # ═════════════════════════════════════════════════════
        result = call_model(messages, with_tools=True, verbose=verbose)

        # ═════════════════════════════════════════════════════
        # 【判断】模型要调工具，还是答完了？
        # ═════════════════════════════════════════════════════
        if result["finish_reason"] != "tool_calls" or not result["tool_calls"]:

            # ─────── 分支 A：答完了，退出循环 ───────
            print()
            print("  ▶ 模型没有调用工具，直接回答 → 退出循环")

            final_answer = result["content"].strip()
            if not final_answer:
                final_answer = "（模型没有返回内容）"

            total_elapsed = time.time() - t_start

            return {
                "answer": final_answer,
                "tool_calls": all_tool_calls,
                "rounds": round_no,
                "total_elapsed": total_elapsed,
                "messages": messages,
            }

        # ─────── 分支 B：要调工具，继续 ───────
        print()
        print("  ▶ 模型请求调用 %d 个工具" % len(result["tool_calls"]))

        # ═════════════════════════════════════════════════════
        # 【步骤 ②】把模型的"调用请求"加进历史
        #
        # ⚠️ 这一步很多人会漏！
        #    不加的话，模型下一轮不知道自己刚才说过什么，
        #    会以为自己没调过工具，可能重复调用或者困惑。
        #
        #    注意：要原样塞 result["raw_message"]，不要自己拼。
        #    因为里面除了 tool_calls 还可能有其他字段。
        # ═════════════════════════════════════════════════════
        messages.append({
            "role": "assistant",
            "content": result["content"],
            "tool_calls": result["tool_calls"],
        })

        print("  ▶ 已把 assistant 的 tool_calls 加入历史")

        # ═════════════════════════════════════════════════════
        # 【步骤 ③】逐个执行工具，结果加进历史
        # ═════════════════════════════════════════════════════
        for tc in result["tool_calls"]:

            name = tc["function"]["name"]
            args_str = tc["function"]["arguments"]
            call_id = tc.get("id", "call_%d" % len(all_tool_calls))

            print()
            print("  ┌─ 执行工具 ─────────────────────────────────────")
            print("  │ name: %s" % name)
            print("  │ arguments（原始字符串）: %s" % args_str)
            print("  └────────────────────────────────────────────────")

            # ★ 这里就是真正执行的地方 ★
            tool_result = execute(name, args_str)

            # 记录，方便外面查看
            all_tool_calls.append({
                "name": name,
                "arguments": args_str,
                "result": tool_result,
                "call_id": call_id,
            })

            # ═════════════════════════════════════════════════
            # ⚠️ 关键：用 role="tool" 把结果回传
            #
            # tool_call_id 必须和上面 assistant 消息里的 id 完全一致
            # 否则模型不知道"这个结果是给哪次调用的"
            # ═════════════════════════════════════════════════
            messages.append({
                "role": "tool",
                "tool_call_id": call_id,
                "content": tool_result,
            })

            print("  ▶ 已把工具结果加入历史（role=tool, tool_call_id=%s）" % call_id[:16])

        # ─────────────────────────────────────────────────────
        # 这轮结束了，回到循环开头，带着新历史再问一次模型
        # ─────────────────────────────────────────────────────

    # ─────────────────────────────────────────────────────────
    # 超过最大轮次（说明可能死循环了）
    # ─────────────────────────────────────────────────────────
    return {
        "answer": "（达到最大轮次 %d，已停止。可能陷入循环。）" % max_rounds,
        "tool_calls": all_tool_calls,
        "rounds": max_rounds,
        "total_elapsed": time.time() - t_start,
        "messages": messages,
    }


# ═══════════════════════════════════════════════════════════════════════════
#
#  第 7 部分：自测（不调模型）
#
#  先把工具本身测通，再测模型。这样出问题好定位。
#
# ═══════════════════════════════════════════════════════════════════════════

def self_test():
    """测试 execute() 的各种情况。"""
    print("=" * 78)
    print("自测：execute() 的六种情况")
    print("=" * 78)
    print()

    cases = [
        # (说明, 工具名, 参数, 期望包含的关键字)
        ("正常计算", "calculator", '{"expression": "17*23"}', "391"),
        ("带括号", "calculator", '{"expression": "(100-30)/2"}', "35"),
        ("除零", "calculator", '{"expression": "1/0"}', "DIVIDE_BY_ZERO"),
        ("非法字符", "calculator", '{"expression": "import os"}', "ILLEGAL_CHAR"),
        ("未知工具", "no_such_tool", '{}', "UNKNOWN_TOOL"),
        ("参数不是JSON", "calculator", 'not a json', "BAD_JSON"),
    ]

    passed = 0
    for desc, name, args, expect in cases:
        print("─" * 78)
        print("【%s】" % desc)
        print("  工具：%s" % name)
        print("  参数：%s" % args)

        result = execute(name, args)
        print("  结果：%s" % result)

        ok = expect in result
        print("  判定：%s（期望包含「%s」）" % ("✅ 通过" if ok else "❌ 失败", expect))
        if ok:
            passed += 1
        print()

    print("=" * 78)
    print("自测结果：%d/%d 通过" % (passed, len(cases)))
    print("=" * 78)
    print()

    return passed == len(cases)


# ═══════════════════════════════════════════════════════════════════════════
#
#  第 8 部分：演示
#
# ═══════════════════════════════════════════════════════════════════════════

def demo(questions):
    """跑几个场景。"""

    # ---- 先检查服务 ----
    print("=" * 78)
    print("检查服务：%s" % BASE_URL)
    print("=" * 78)
    try:
        with urllib.request.urlopen(BASE_URL + "/health", timeout=5) as r:
            print("服务在线：%s" % r.read().decode("utf-8", errors="ignore").strip())
    except Exception as e:
        print("❌ 服务不可达：%s" % e)
        print()
        print("请先启动：")
        print('  python "...\\M5_服务化评测\\scripts\\serve_model.py" --model qwen7b-base --port 8083 --ctx 4096')
        return 1
    print()

    # ---- 逐个跑 ----
    results = []
    for q in questions:
        r = chat_with_tools(q)
        results.append(r)

        print()
        print("─" * 78)
        print("【最终答案】%s" % r["answer"])
        print("─" * 78)
        print("统计：循环 %d 轮 | 调用工具 %d 次 | 耗时 %.1f 秒" % (
            r["rounds"], len(r["tool_calls"]), r["total_elapsed"]))
        print()

    # ---- 汇总 ----
    print()
    print("=" * 78)
    print("汇总")
    print("=" * 78)
    print()
    for q, r in zip(questions, results):
        called = ",".join(t["name"] for t in r["tool_calls"]) if r["tool_calls"] else "（无）"
        print("  问：%s" % q[:40])
        print("     调用：%s | 轮次：%d" % (called, r["rounds"]))
        print("     答：%s" % r["answer"][:70].replace("\n", " "))
        print()

    print("=" * 78)
    print("观察要点")
    print("=" * 78)
    print()
    print("  1. 数学题：第 1 轮 finish_reason=tool_calls，第 2 轮 stop")
    print("  2. 闲聊题：第 1 轮就 stop，不调工具")
    print("  3. 每次调工具后，messages 会多出 2 条（assistant + tool）")
    print("  4. 答案里的数字来自工具返回，不是模型自己算的")
    print()

    return 0


# ═══════════════════════════════════════════════════════════════════════════
#
#  入口
#
# ═══════════════════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--q", default=None, help="只问一个问题")
    parser.add_argument("--self-test", action="store_true", help="只跑自测，不调模型")
    args = parser.parse_args()

    # ---- 只跑自测 ----
    if args.self_test:
        ok = self_test()
        return 0 if ok else 1

    # ---- 自定义问题 ----
    if args.q:
        questions = [args.q]
        # 自定义问题时先跑自测
        if not self_test():
            print("⚠️ 自测没过，但还是继续跑模型...")
            print()

    # ---- 默认三个场景 ----
    else:
        # 先自测
        if not self_test():
            print("⚠️ 自测没过，先修工具再调模型")
            return 1

        questions = [
            "17 乘 23 等于几",          # 应该调工具
            "帮我算一下 (365-5) 除以 12",  # 应该调工具
            "你好，今天过得怎么样",        # 不该调工具
        ]

    return demo(questions)


if __name__ == "__main__":
    sys.exit(main())