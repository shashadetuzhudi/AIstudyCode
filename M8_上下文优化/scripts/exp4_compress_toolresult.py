r"""
exp4_compress_toolresult.py —— 实验 9-4：工具结果压缩

═══════════════════════════════════════════════════════════════════════════════
【这个实验做什么】

    压缩"工具返回的结果"，而不是对话历史。

    这是 M4 那个坑的延续：
        search_knowledge 返回 2 篇 × 600 字 = 1200 字
        多调两次 = 2400 字 → 超 2048 → 400 报错

    当时的解法是"硬截断"（粗暴，可能切掉关键信息）。
    这个实验验证更好的方案。

═══════════════════════════════════════════════════════════════════════════════
【四种压缩方法】

    ① 原始（不压缩）        → 基准
    ② 硬截断（M4 的做法）   → 简单，但可能切掉关键内容
    ③ 规则压缩（去 JSON 结构）→ 去掉包装，只留内容
    ④ 关键句提取            → 只保留包含关键词的句子

═══════════════════════════════════════════════════════════════════════════════
【运行】

    这个实验不需要模型服务（纯文本处理）。
    python exp4_compress_toolresult.py
"""

import json
import os
import re
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from context_manager import estimate_tokens


# ═══════════════════════════════════════════════════════════════════════════
# 模拟的原始工具返回（模仿 M3 的 search_knowledge）
# ═══════════════════════════════════════════════════════════════════════════
RAW_RESULT = {
    "found": True,
    "count": 2,
    "documents": [
        {
            "id": "A01",
            "title": "《葬送的芙莉莲》",
            "content": (
                "日本漫画，作者**山田钟人**（原作）、**阿部司**（作画），"
                "2020 年起在《周刊少年Sunday》连载。"
                "动画由 **Madhouse（マッドハウス）** 制作，2023 年 9 月播出，共 28 集。"
                "故事讲述精灵魔法使芙莉莲活了上千年，在勇者死后重新踏上旅程，"
                "理解人类情感的过程。核心设定：勇者一行讨伐魔王成功后，"
                "人类同伴只有几十年寿命，而芙莉莲几乎不老。"
                "主要角色：芙莉莲（精灵魔法使）、菲伦（人类少女，芙莉莲的弟子）、"
                "修塔尔克（战士）、辛美尔（勇者）。"
            ),
            "score": 0.0328,
        },
        {
            "id": "A19",
            "title": "动画制作公司速查",
            "content": (
                "| 公司 | 代表作 |\n"
                "|---|---|\n"
                "| **MAPPA** | 咒术回战、进击的巨人最终季、电锯人 |\n"
                "| **ufotable** | 鬼灭之刃、Fate 系列 |\n"
                "| **Madhouse** | 葬送的芙莉莲、一拳超人（第一季）|\n"
                "| **WIT STUDIO** | 进击的巨人前三季、间谍过家家 |\n"
                "| **CloverWorks** | 孤独摇滚、辉夜大小姐想让我告白 |\n"
            ),
            "score": 0.0320,
        },
    ],
}


# ═══════════════════════════════════════════════════════════════════════════
# 四种压缩方法
# ═══════════════════════════════════════════════════════════════════════════
def method_raw():
    """① 原始：不压缩。"""
    return json.dumps(RAW_RESULT, ensure_ascii=False)


def method_truncate(max_chars=600):
    """② 硬截断：M4 的做法。"""
    raw = json.dumps(RAW_RESULT, ensure_ascii=False)
    if len(raw) > max_chars:
        return raw[:max_chars] + "...[已截断]"
    return raw


def method_rule_compress():
    """
    ③ 规则压缩：去掉 JSON 包装，只留 id + title + content。

    这是最实用的方法——不需要调模型，纯代码。
    """
    docs = RAW_RESULT.get("documents", [])
    lines = []
    for d in docs:
        # 去掉 markdown 表格的分隔行（|---|---|）
        content = d["content"]
        content = re.sub(r"\n?\|[-:\s|]+\|", "", content)     # 去掉表格分隔行
        content = content.replace("\n", " ").strip()

        lines.append("[%s] %s：%s" % (d["id"], d["title"], content))

    return "\n".join(lines)


def method_key_sentence(keywords=None, max_sentences=2):
    """
    ④ 关键句提取：只保留包含关键词的句子。

    Args:
        keywords: 关心的关键词列表（来自用户问题）
        max_sentences: 每篇文档最多保留几句
    """
    if keywords is None:
        keywords = ["制作", "动画", "公司", "集", "播出"]

    docs = RAW_RESULT.get("documents", [])
    lines = []

    for d in docs:
        content = d["content"].replace("\n", " ")
        # 按句号、换行切句
        sentences = re.split(r"[。\n]", content)
        sentences = [s.strip() for s in sentences if s.strip()]

        # 选出包含关键词的句子
        picked = [s for s in sentences if any(k in s for k in keywords)]
        picked = picked[:max_sentences]

        if not picked:
            picked = sentences[:1]       # 没有关键词命中，至少留第一句

        lines.append("[%s] %s：%s" % (d["id"], d["title"], "。".join(picked)))

    return "\n".join(lines)


# ═══════════════════════════════════════════════════════════════════════════
# 评测：压缩后还能不能答出关键信息
# ═══════════════════════════════════════════════════════════════════════════
TEST_QUESTIONS = [
    {
        "q": "《葬送的芙莉莲》是哪家动画公司做的",
        "must_have": ["Madhouse"],
    },
    {
        "q": "芙莉莲一共多少集",
        "must_have": ["28"],
    },
    {
        "q": "孤独摇滚是哪家公司做的",
        "must_have": ["CloverWorks"],
    },
    {
        "q": "芙莉莲的弟子叫什么",
        "must_have": ["菲伦"],
    },
]


def evaluate(compressed_text):
    """
    检查压缩后的文本还能不能回答这些问题。

    判定：压缩文本里是否还包含答案关键词。
    """
    results = []
    for t in TEST_QUESTIONS:
        hit = any(k in compressed_text for k in t["must_have"])
        results.append({
            "q": t["q"],
            "must_have": t["must_have"],
            "found": hit,
        })

    score = round(100 * sum(1 for r in results if r["found"]) / len(results))
    return {"results": results, "score": score}


def main():
    print("=" * 76)
    print("实验 9-4：工具结果压缩")
    print("=" * 76)
    print()

    methods = [
        ("① 原始（不压缩）", method_raw()),
        ("② 硬截断 600 字", method_truncate(600)),
        ("③ 规则压缩", method_rule_compress()),
        ("④ 关键句提取", method_key_sentence()),
    ]

    print("%-22s %-10s %-12s %-10s" % ("方法", "字符数", "估算token", "答案保留"))
    print("-" * 76)

    results = []
    for name, text in methods:
        chars = len(text)
        tok = estimate_tokens(text)
        ev = evaluate(text)

        print("%-22s %-10d %-12d %-10s" % (
            name, chars, tok, "%d%%" % ev["score"]))

        results.append({
            "method": name,
            "text": text,
            "chars": chars,
            "tokens": tok,
            "answer_score": ev["score"],
            "details": ev["results"],
        })

    # ---- 详细展示 ----
    print()
    print("=" * 76)
    print("各方法的输出内容")
    print("=" * 76)

    for r in results:
        print()
        print("─" * 76)
        print("%s（%d 字符 / 约 %d token）" % (
            r["method"], r["chars"], r["tokens"]))
        print("─" * 76)
        print(r["text"][:600])
        if len(r["text"]) > 600:
            print("...（还有 %d 字符）" % (len(r["text"]) - 600))
        print()
        print("答案保留情况：")
        for d in r["details"]:
            print("  %s %s（需要含「%s」）" % (
                "✅" if d["found"] else "❌",
                d["q"][:30],
                "/".join(d["must_have"])))

    # ---- 汇总 ----
    print()
    print("=" * 76)
    print("对比汇总")
    print("=" * 76)
    print()
    print("%-22s %-10s %-10s %-12s %-10s" % (
        "方法", "字符", "token", "压缩率", "答案保留"))
    print("-" * 76)

    base_chars = results[0]["chars"]
    for r in results:
        rate = 100 * (1 - r["chars"] / base_chars) if base_chars else 0
        print("%-22s %-10d %-10d %-12s %-10s" % (
            r["method"], r["chars"], r["tokens"],
            "%.0f%%" % rate if rate > 0 else "—",
            "%d%%" % r["answer_score"]))

    print()
    print("=" * 76)
    print("结论")
    print("=" * 76)
    print()

    # 找最优：压缩率高且答案保留 100%
    good = [r for r in results[1:] if r["answer_score"] == 100]
    if good:
        best = min(good, key=lambda r: r["chars"])
        print("  ✅ 最优方法：%s" % best["method"])
        print("     字符：%d（压缩 %.0f%%）" % (
            best["chars"], 100 * (1 - best["chars"] / base_chars)))
        print("     答案保留：%d%%" % best["answer_score"])
    else:
        print("  ⚠️ 没有方法能同时做到高压缩 + 完整保留")
        for r in results[1:]:
            print("     %s：压缩 %.0f%%，保留 %d%%" % (
                r["method"], 100 * (1 - r["chars"] / base_chars), r["answer_score"]))

    print()
    print("  三种方法的取舍：")
    print("    · 硬截断：最省事，但可能切掉关键信息（看运气）")
    print("    · 规则压缩：去掉 JSON 包装，不丢内容，稳定")
    print("    · 关键句提取：最省 token，但依赖关键词选得准")

    # ---- 保存 ----
    out_dir = os.path.abspath(os.path.join(HERE, "..", "结果"))
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, "exp4_toolresult.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({
            "base_chars": base_chars,
            "results": [{k: v for k, v in r.items() if k != "text"} | {"text_preview": r["text"][:300]}
                        for r in results],
        }, f, ensure_ascii=False, indent=2)

    print()
    print("结果已保存：%s" % out)
    print()

    return 0


if __name__ == "__main__":
    sys.exit(main())