r"""
react_parser.py —— ReAct 格式解析器（M9）

═══════════════════════════════════════════════════════════════════════════════
【ReAct 的输出格式】

    模型应该输出：

        Thought: 我需要先查制作公司
        Action: search_knowledge
        Action Input: {"query": "芙莉莲"}

    收到 Observation 后继续，直到：

        Thought: 我有足够信息了
        Final Answer: <最终答案>

═══════════════════════════════════════════════════════════════════════════════
【为什么解析器要"多级兜底"】

    7B 不一定严格守格式。实测见到的偏差：

        ① 用 markdown 代码块包住：
           ```json
           {"query": "芙莉莲"}
           ```

        ② 参数不是合法 JSON：
           Action Input: query="芙莉莲"

        ③ 中文冒号：
           Action：search_knowledge

        ④ 没写 Action Input

    所以解析要逐级降级，不能只匹配一种格式。

═══════════════════════════════════════════════════════════════════════════════
【用法】

    from react_parser import parse_react_output

    r = parse_react_output(model_text)
    # {"type": "action", "name": "search_knowledge", "args": '{"query":"芙莉莲"}'}
    # {"type": "final", "content": "最终答案"}
    # {"type": "unknown", "content": "原始文本"}
"""

import json
import re
import sys

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def _normalize_colons(text):
    """把中文冒号统一成英文冒号（但不动 JSON 内容里的）。"""
    # 只在 "Action：" 这类位置替换，避免破坏 JSON 字符串
    text = re.sub(r"(Thought|Action\s*Input|Action|Final\s*Answer)\s*：",
                  lambda m: m.group(1) + ": ", text)
    return text


def _extract_json_args(text):
    """
    从 Action Input 后面抠出 JSON。

    处理三种情况：
        ① 正常 JSON：{"query": "芙利莲"}
        ② markdown 代码块：```json\n{...}\n```
        ③ 不是 JSON：query="芙利莲"
    """
    if not text:
        return "{}"

    text = text.strip()

    # ① 去掉 markdown 代码块
    if "```" in text:
        m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
        if m:
            text = m.group(1)
        else:
            text = re.sub(r"```(?:json)?", "", text).replace("```", "").strip()

    # ② 找花括号
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        candidate = text[start:end + 1]
        try:
            json.loads(candidate)
            return candidate
        except json.JSONDecodeError:
            pass      # 继续尝试其他方式

    # ③ 不是 JSON，尝试从 key="value" 提取
    pairs = re.findall(r'(\w+)\s*[=:]\s*["\']([^"\']*)["\']', text)
    if pairs:
        return json.dumps(dict(pairs), ensure_ascii=False)

    return "{}"


def parse_react_output(text, tool_names=None):
    """
    解析模型输出。

    Args:
        text:       模型的原始输出
        tool_names: 已知工具名列表（用于第三级兜底）

    Returns:
        {"type": "action", "name": str, "args": str}
        {"type": "final", "content": str}
        {"type": "unknown", "content": str, "reason": str}
    """
    if not text or not text.strip():
        return {"type": "unknown", "content": "", "reason": "空输出"}

    raw = text
    text = _normalize_colons(text)

    # ═══════════════════════════════════════════════════════
    # ① 优先找 Final Answer
    # ═══════════════════════════════════════════════════════
    m = re.search(r"Final\s*Answer\s*:\s*(.+)", text, re.S)
    if m:
        return {
            "type": "final",
            "content": m.group(1).strip(),
        }

    # ═══════════════════════════════════════════════════════
    # ② 找 Action
    # ═══════════════════════════════════════════════════════
    m = re.search(r"Action\s*:\s*([A-Za-z_][A-Za-z0-9_]*)", text)
    if m:
        name = m.group(1).strip()

        # 找 Action Input（取 Action 之后的内容）
        after = text[m.end():]
        inp_match = re.search(r"Action\s*Input\s*:\s*(.+?)(?:\n\s*(?:Thought|Observation|Action)|$)",
                              after, re.S)

        args = _extract_json_args(inp_match.group(1)) if inp_match else "{}"

        return {
            "type": "action",
            "name": name,
            "args": args,
        }

    # ═══════════════════════════════════════════════════════
    # ③ 兜底：在文本里找工具名
    # ═══════════════════════════════════════════════════════
    if tool_names:
        for name in tool_names:
            if name in text:
                # 尝试从附近抠参数
                idx = text.find(name)
                args = _extract_json_args(text[idx:idx + 300])
                return {
                    "type": "action",
                    "name": name,
                    "args": args,
                    "fallback": True,
                }

    # ═══════════════════════════════════════════════════════
    # ④ 完全无法解析
    # ═══════════════════════════════════════════════════════
    return {
        "type": "unknown",
        "content": raw,
        "reason": "没有找到 Action 或 Final Answer",
    }


# ═══════════════════════════════════════════════════════════════════════════
# ReAct 提示词模板
# ═══════════════════════════════════════════════════════════════════════════
REACT_SYSTEM_PROMPT = """你可以使用以下工具：

{tools_desc}

请严格按这个格式回答：

Thought: 你的思考过程（说明你需要做什么）
Action: 工具名（必须是上面列出的工具之一）
Action Input: JSON 格式的参数（例如 {{"query": "关键词"}}）

收到 Observation 之后，继续输出下一轮的 Thought/Action。

当你有足够信息回答用户问题时，输出：

Thought: 我有足够信息了
Final Answer: 你的最终回答

注意：
- Action 必须单独一行，格式严格是 "Action: 工具名"
- Action Input 必须是合法 JSON
- 不要在 Action 里写解释，解释放在 Thought 里
"""


def build_react_prompt(question, tools):
    """
    构造 ReAct 的完整提示词。

    Args:
        question: 用户问题
        tools:    工具定义列表（OpenAI 格式）

    Returns:
        (system_prompt, user_message)
    """
    # 把工具定义转成易读的文字
    lines = []
    for t in tools:
        f = t["function"]
        params = f.get("parameters", {}).get("properties", {})
        param_str = ", ".join(params.keys()) if params else "无"
        lines.append("- %s: %s（参数：%s）" % (
            f["name"], f["description"], param_str))

    system = REACT_SYSTEM_PROMPT.format(tools_desc="\n".join(lines))

    return system, question


# ═══════════════════════════════════════════════════════════════════════════
# 自测
# ═══════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    print("=" * 70)
    print("ReAct 解析器自测")
    print("=" * 70)
    print()

    cases = [
        # (说明, 输入, 期望类型)
        (
            "标准 Action",
            'Thought: 我需要查资料\nAction: search_knowledge\nAction Input: {"query": "芙莉莲"}',
            "action",
        ),
        (
            "标准 Final Answer",
            'Thought: 我有足够信息了\nFinal Answer: 芙莉莲是 Madhouse 做的',
            "final",
        ),
        (
            "中文冒号",
            'Thought: 查一下\nAction：search_knowledge\nAction Input：{"query": "芙莉莲"}',
            "action",
        ),
        (
            "markdown 代码块包参数",
            'Thought: 查\nAction: search_knowledge\nAction Input: ```json\n{"query": "芙莉莲"}\n```',
            "action",
        ),
        (
            "参数不是 JSON",
            'Thought: 查\nAction: search_knowledge\nAction Input: query="芙莉莲"',
            "action",
        ),
        (
            "没有 Action Input",
            'Thought: 查时间\nAction: get_time',
            "action",
        ),
        (
            "完全不符合格式",
            '我觉得应该先查一下芙莉莲的资料。',
            "unknown",
        ),
    ]

    tool_names = ["search_knowledge", "calculator", "get_time"]
    passed = 0

    for desc, text, expect_type in cases:
        print("─" * 70)
        print("【%s】" % desc)
        print("  输入：%s" % text.replace("\n", " | ")[:80])

        r = parse_react_output(text, tool_names)

        print("  解析：type=%s" % r["type"], end="")
        if r["type"] == "action":
            print("  name=%s  args=%s" % (r["name"], r["args"]))
        elif r["type"] == "final":
            print("  content=%s" % r["content"][:50])
        else:
            print("  reason=%s" % r.get("reason", ""))

        ok = (r["type"] == expect_type)
        print("  判定：%s" % ("✅" if ok else "❌ 期望 %s" % expect_type))
        if ok:
            passed += 1
        print()

    print("=" * 70)
    print("自测结果：%d/%d 通过" % (passed, len(cases)))
    print("=" * 70)
    print()

    # ---- 展示提示词模板 ----
    print("=" * 70)
    print("ReAct 提示词模板（示例）")
    print("=" * 70)
    print()

    mock_tools = [
        {
            "type": "function",
            "function": {
                "name": "search_knowledge",
                "description": "检索动漫知识库",
                "parameters": {
                    "type": "object",
                    "properties": {"query": {"type": "string"}},
                    "required": ["query"],
                },
            },
        },
    ]

    system, user = build_react_prompt("芙莉莲是哪个公司做的", mock_tools)
    print(system)
    print()
    print("=" * 70)
    print("Question: %s" % user)
    print("=" * 70)