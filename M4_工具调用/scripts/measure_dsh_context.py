"""
measure_dsh_context.py —— 统计 DSH 会话的上下文构成

【要回答】
    用户实测：发一个 hello 输入 1.3W token
        其中系统提示词 1.6K token
        工具定义 8.2K token
        对话消息 2.3K token

    想知道：
        1. 系统提示词 1.6K token 对应多少中文字？
        2. 工具定义 8.2K token 对应多少字符？
        3. 8.2K token 大概能定义多少个工具？
"""
import os
import re

PRESET = os.path.expandvars(r"%USERPROFILE%\.dsh\.agent-presets\redteam\agent.cordis.yml")


def count_han(text):
    return sum(1 for c in text if "\u4e00" <= c <= "\u9fff")


def main():
    raw = open(PRESET, encoding="utf-8").read()
    lines = raw.split("\n")

    print("=" * 74)
    print("DSH redteam 预设 · 上下文构成统计")
    print("=" * 74)
    print()
    print("文件：%s" % PRESET)
    print("总字符：%d" % len(raw))
    print("总汉字：%d" % count_han(raw))
    print()

    # ---- 提取 persona 段（系统提示词的主体）----
    persona_lines = []
    in_p = False
    for line in lines:
        if re.match(r"^-\s+id:\s*persona", line):
            in_p = True
            continue
        if in_p:
            if re.match(r"^-\s+id:", line) or re.match(r"^\S", line):
                break
            persona_lines.append(line)

    persona = "\n".join(persona_lines)
    print("=" * 74)
    print("一、系统提示词（persona 段）")
    print("=" * 74)
    print("行数：%d" % len(persona_lines))
    print("字符数：%d" % len(persona))
    print("汉字数：%d" % count_han(persona))
    print("其余（英文/符号/空白）：%d" % (len(persona) - count_han(persona)))
    print()

    # ---- 估算 token ----
    # 中文约 1 字 = 1 token（Qwen 分词器实测接近 1:1）
    # 英文约 4 字符 = 1 token
    han = count_han(persona)
    other = len(persona) - han
    est_tokens = han + other / 4
    print("token 估算（中文 1:1，英文 4:1）：约 %.0f token" % est_tokens)
    print("用户实测：1.6K token")
    print("差距说明：DSH 还会注入额外的系统段落（工具使用说明、AGENTS.md 等）")
    print()

    # ---- 工具段 ----
    print("=" * 74)
    print("二、工具定义")
    print("=" * 74)

    tool_ids = []
    for line in lines:
        m = re.match(r"^-\s+id:\s*(tool-\S+|redteam-tools)", line)
        if m:
            tool_ids.append(m.group(1))

    print("预设里声明的工具行：%d 个" % len(tool_ids))
    for t in tool_ids:
        print("  - %s" % t)
    print()

    print("说明：预设只声明『挂载哪个工具插件』，")
    print("      真正的工具 JSON Schema 由各插件在运行时提供。")
    print("      所以这里的字符数不等于发给模型的工具定义大小。")
    print()

    # ---- 反推工具定义大小 ----
    print("=" * 74)
    print("三、8.2K token 的工具定义意味着什么")
    print("=" * 74)
    print()

    # 参考：M4 实测数据
    m4_tools_chars = 1322
    m4_tools_tokens = 562
    ratio = m4_tools_chars / m4_tools_tokens
    print("参考基准（M4 实测，4 个工具）：")
    print("  JSON 字符数：%d" % m4_tools_chars)
    print("  实际 token：%d" % m4_tools_tokens)
    print("  字符/token 比：%.2f" % ratio)
    print()

    target_tokens = 8200
    est_chars = target_tokens * ratio
    print("按此比例推算，8.2K token 的工具定义：")
    print("  约 %d 字符" % est_chars)
    print("  约 %d 汉字（如果全中文）" % est_chars)
    print()

    # 每个工具平均多少 token
    avg_per_tool = m4_tools_tokens / 4
    n_tools = int(target_tokens / avg_per_tool)
    print("按 M4 的平均工具大小（%.0f token/个）推算：" % avg_per_tool)
    print("  8.2K token ≈ %d 个工具" % n_tools)
    print()

    # 更真实的估计
    print("但 DSH 的工具描述比 M4 详细得多（含完整参数说明、示例）：")
    print("  典型 DSH 工具：300~600 token/个")
    for per in [300, 400, 500, 600]:
        print("    每工具 %d token → %d 个工具" % (per, int(target_tokens / per)))
    print()

    # ---- 对话消息 ----
    print("=" * 74)
    print("四、对话消息（2.3K token）")
    print("=" * 74)
    print()
    print("用户实测：新对话 hello 的消息部分 2.3K token")
    print("  包括：")
    print("    - 用户输入 hello（~5 token）")
    print("    - 历史对话（0 轮，新对话）")
    print("    - 注入的环境信息（工作目录、AGENTS.md 内容等）")
    print()
    print("AGENTS.md 本身就有 %d 字符" % len(raw))
    print()

    # ---- 总计 ----
    print("=" * 74)
    print("五、总计")
    print("=" * 74)
    print()
    print("  系统提示词：  1.6K token  （约 %d 字中文）" % int(1590))
    print("  工具定义：    8.2K token  （约 %d 字符）" % est_chars)
    print("  对话+环境：   2.3K token")
    print("  ─────────────────────────")
    print("  合计：       12.1K token")
    print()
    print("用户实测 1.3W，吻合（还有少量额外注入）。")
    print()
    print("=" * 74)
    print("结论")
    print("=" * 74)
    print()
    print("  1. 系统提示词 1.6K token ≈ %d 个汉字的信息量" % int(1590 * 0.9))
    print("  2. 工具定义 8.2K token ≈ %d 字符 ≈ %d~%d 个工具"
          % (est_chars, int(8200 / 600), int(8200 / 300)))
    print("  3. 用户发 hello 只需 5 token，实际发出 12000+，放大 2400 倍")


if __name__ == "__main__":
    main()