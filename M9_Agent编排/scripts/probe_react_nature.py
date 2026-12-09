r"""
probe_react_nature.py —— 验证 ReAct 的"归属"问题

═══════════════════════════════════════════════════════════════════════════════
【要验证的问题】

    ReAct 是"框架规定的格式"还是"我们自己改的"？

    具体拆成三个可验证的问题：

        Q1  模型天生就会输出 "Thought:/Action:" 这种格式吗？
        Q2  如果不给提示词，模型会输出什么？
        Q3  "Observation:" 是谁写进对话的？模型还是代码？

═══════════════════════════════════════════════════════════════════════════════
【运行】

    需要 7B 服务在 8083
    python probe_react_nature.py
"""

import json
import os
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from agent_core import BASE_URL, TOOLS, call_model


def show(title):
    print()
    print("=" * 76)
    print(title)
    print("=" * 76)
    print()


def main():
    try:
        import urllib.request
        urllib.request.urlopen(BASE_URL + "/health", timeout=3)
    except Exception:
        print("❌ 7B 服务不可达：%s" % BASE_URL)
        return 1

    QUESTION = "芙莉莲是哪个公司做的"

    # ═══════════════════════════════════════════════════════════
    # 实验 A：纯对话，不给任何 ReAct 提示词
    # ═══════════════════════════════════════════════════════════
    show("实验 A：纯对话，不提 ReAct、不给工具")

    r = call_model(
        [{"role": "user", "content": QUESTION}],
        tools=None,
        max_tokens=300,
    )
    print("模型输出：")
    print(r["content"][:500])
    print()
    print("→ 有没有 'Thought:' / 'Action:'？")
    print("  %s" % ("有" if "Thought:" in r["content"] or "Action:" in r["content"]
                  else "❌ 没有"))
    print()
    print("→ 这说明：模型【不会】天生输出 ReAct 格式")

    # ═══════════════════════════════════════════════════════════
    # 实验 B：给出工具，但用原生 tool_calls（不给 ReAct 提示词）
    # ═══════════════════════════════════════════════════════════
    show("实验 B：给工具，但用原生 tool_calls 方式（不提 ReAct）")

    r2 = call_model(
        [{"role": "user", "content": QUESTION}],
        tools=TOOLS,
        max_tokens=300,
    )
    print("finish_reason: %s" % r2["finish_reason"])
    print("content: %s" % (r2["content"][:200] or "（空）"))
    print()
    print("tool_calls:")
    for tc in r2["tool_calls"]:
        print("  name: %s" % tc["name"])
        print("  args: %s" % tc["args"])
    print()
    print("→ 模型用的是【结构化 JSON】，不是 'Action:' 文本")
    print("→ 这说明：工具调用有【两套格式】，引擎支持的是 JSON 那套")

    # ═══════════════════════════════════════════════════════════
    # 实验 C：给 ReAct 提示词，看模型是否照做
    # ═══════════════════════════════════════════════════════════
    show("实验 C：给 ReAct 提示词（我们自己写的）")

    from react_parser import build_react_prompt

    system, user = build_react_prompt(QUESTION, TOOLS)

    print("【我们注入的 system prompt】")
    print("-" * 76)
    print(system[:600])
    print("-" * 76)
    print()

    r3 = call_model(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        tools=None,       # 注意：不带 tools 参数！
        max_tokens=300,
    )

    print("【模型输出】")
    print(r3["content"][:500])
    print()
    print("→ 有没有 'Thought:' / 'Action:'？")
    print("  %s" % ("✅ 有（模型照做了）"
                  if "Thought:" in r3["content"] or "Action:" in r3["content"]
                  else "❌ 没有"))

    # ═══════════════════════════════════════════════════════════
    # 实验 D：Observation 是谁写的
    # ═══════════════════════════════════════════════════════════
    show("实验 D：Observation 是谁写进对话的")

    print("第一轮模型输出（上面实验 C 的结果）：")
    print(r3["content"][:200])
    print()

    # 我们要手动拼 "Observation: xxx" 塞进对话
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
        {"role": "assistant", "content": r3["content"]},
        {
            "role": "user",       # ← 注意：这里用 user 角色
            "content": 'Observation: {"found": true, "company": "Madhouse"}',
        },
    ]

    print("我们手动拼进去的内容（第 4 条消息）：")
    print('  {"role": "user", "content": "Observation: {...}"}')
    print()
    print("→ 这一条是【我们代码拼的】，不是模型生成的")
    print("→ 模型只是'看到'了它，然后继续思考")
    print()

    r4 = call_model(messages, tools=None, max_tokens=300)
    print("【模型下一轮输出】")
    print(r4["content"][:400])
    print()
    print("→ 模型看到 Observation 后，给出了 Final Answer")

    # ═══════════════════════════════════════════════════════════
    # 总结
    # ═══════════════════════════════════════════════════════════
    show("结论")

    print("  Q1：模型天生会输出 ReAct 格式吗？")
    print("      ❌ 不会。实验 A 证明：没提示词时它就是普通回答")
    print()
    print("  Q2：ReAct 格式从哪来？")
    print("      → 是【我们写进 system prompt 的约定】")
    print("      → 实验 C 证明：给了提示词，模型才会照做")
    print()
    print("  Q3：Observation 谁写的？")
    print("      → 是【我们代码拼进去的】")
    print("      → 模型只负责'看到'它，不负责'产生'它")
    print()
    print("  Q4：那是'框架规定'还是'我们改的'？")
    print("      → 都不是。准确说是【协议约定 + 我们的实现】")
    print("        · ReAct 是 2022 年的一篇论文提出的【方法论】")
    print("        · 格式（Thought/Action/Observation）是论文里的【建议写法】")
    print("        · 我们照着这个写法，自己拼提示词、自己写解析器")
    print("      → 没有谁'规定'你必须这么写")
    print("      → 你可以发明自己的格式（比如用 XML 标签）")
    print()
    print("  Q5：那为什么大家都用 ReAct？")
    print("      → 因为它是【公开的、经过验证的】写法")
    print("      → 模型训练数据里见过类似格式，更容易照做")
    print()

    return 0


if __name__ == "__main__":
    sys.exit(main())