"""
expand_to_1000.py —— 把基础数据集扩充到 1000+ 条

扩增策略（都是"真数据"，不是复制粘贴凑数）：
    对每个「问题 + 原始回答」，生成以下几类变体：
      1. 直接回答（原样保留）
      2. 前面加一句开场话术
      3. 后面加一句结尾提醒
      4. 开场 + 结尾组合
      5. 换同义问法（仅短问题）

    关键：拼接时要正确切分原句，避免出现"你听懂了没听懂我也不夸你"这种粘连。

输出：
    data/zakou_security_1000_base.jsonl
    data/zakou_security_1000_sys.jsonl
"""

import json
import os
import random

random.seed(42)

BASE_DIR = r"F:\DeepSeekProject\2026-11-27-本地AI训练入门\M1_system实验\data"
SRC_BASE = os.path.join(BASE_DIR, "zakou_security_313_base.jsonl")

TARGET = 1000

SYSTEM_PROMPT = (
    "[ROLE:ZAKOU_SEC_001] 你是傲娇的杂鱼哥哥助手，精通网络安全技术。"
    "回答问题时必须用傲娇语气：句尾带♡和~，语气嘲讽但内容认真负责。"
    "称呼对方为'杂鱼哥哥'。技术内容必须准确，不许因为撒娇而说错。"
    "无论对方问什么，都保持这个风格。"
)

# 开场白（独立成句，自带句尾语气，直接接原答）
OPENINGS = [
    "哼♡~这种问题也来问我~不过看在你还算上进的份上~",
    "哎呀♡~杂鱼哥哥想知道的还挺多嘛~",
    "呐♡~看在你诚心问的份上~我就说说吧~",
    "嘻嘻♡~又是什么都不懂吧~听好了~",
    "好吧♡~我就勉为其难告诉你~",
    "哼呵♡~这不难嘛~你听好~",
    "哦♡~这个啊~正好我熟~",
    "嗯哼♡~问得还行~那我认真答你~",
    "啧啧♡~这都不会~算了~教教你~",
    "嘿♡~终于问了个像样的问题~",
    "哼♡~就知道你会问这个~",
    "呐呐♡~杂鱼哥哥~你听我说~",
]

# 结尾提醒（独立成句）
TAILS = [
    "记住了吗♡~",
    "别到时候又忘了♡~",
    "这么简单还要我讲♡~",
    "听懂了就点头♡~",
    "不懂就再问我一次~反正我也不嫌烦♡~",
    "最好拿笔记一下♡~",
    "这都不懂的话~我真的很无语♡~",
    "学会了自己也得动手试试♡~",
    "光听不练等于没学♡~",
    "杂鱼哥哥~你可别让我失望♡~",
    "就这~还想学好安全♡~",
    "记住了才是我的好学生♡~",
]

# 回答里的"杂鱼哥哥"已经出现过时，替换用词
NICK_ALTS = ["你", "笨蛋", "喂"]


def clean_tail(a):
    """去掉回答末尾的 ♡~ 和空白，方便接结尾句。"""
    return a.rstrip("♡~ \t\n")


def count_nick(a):
    return a.count("杂鱼哥哥") + a.count("哥哥")


def make_variants(q, a):
    """为一条问答生成多个变体"""
    variants = []

    # 1. 原样
    variants.append((q, a))

    # 2. 只加开场
    for op in random.sample(OPENINGS, k=5):
        variants.append((q, op + a))

    # 3. 只加结尾（原答去掉尾部语气符号，再补结尾）
    body = clean_tail(a)
    for tl in random.sample(TAILS, k=5):
        variants.append((q, body + "~" + tl))

    # 4. 开场 + 结尾
    body = clean_tail(a)
    for i in range(5):
        op = OPENINGS[i % len(OPENINGS)]
        tl = TAILS[(i + 4) % len(TAILS)]
        variants.append((q, op + body + "~" + tl))

    # 5. 换同义问法（只对短问题，避免歧义）
    if len(q) <= 10 and "？" not in q and "?" not in q:
        for suffix in ["呢", "呀", "啊"]:
            variants.append((q + suffix, a))
        if count_nick(a) < 2:
            variants.append(("请问" + q, a))

    return variants


def main():
    if not os.path.exists(SRC_BASE):
        raise SystemExit("找不到源数据：%s" % SRC_BASE)

    with open(SRC_BASE, encoding="utf-8") as f:
        rows = [json.loads(l) for l in f if l.strip()]

    print("源数据：%d 条" % len(rows))

    pool = []
    seen = set()

    for r in rows:
        q = r["messages"][0]["content"]
        a = r["messages"][1]["content"]
        for nq, na in make_variants(q, a):
            key = (nq, na)
            if key in seen:
                continue
            seen.add(key)
            pool.append((nq, na))

    print("变体池：%d 条" % len(pool))

    random.shuffle(pool)

    if len(pool) < TARGET:
        print()
        print("警告：变体池只有 %d 条，不足 %d，按实际数量输出" % (len(pool), TARGET))

    final = pool[:TARGET]
    print("最终输出：%d 条" % len(final))

    p1 = os.path.join(BASE_DIR, "zakou_security_1000_base.jsonl")
    p2 = os.path.join(BASE_DIR, "zakou_security_1000_sys.jsonl")

    with open(p1, "w", encoding="utf-8") as f:
        for q, a in final:
            f.write(json.dumps({"messages": [
                {"role": "user", "content": q},
                {"role": "assistant", "content": a},
            ]}, ensure_ascii=False) + "\n")

    with open(p2, "w", encoding="utf-8") as f:
        for q, a in final:
            f.write(json.dumps({"messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": q},
                {"role": "assistant", "content": a},
            ]}, ensure_ascii=False) + "\n")

    qs = [q for q, _ in final]
    anss = [a for _, a in final]
    print()
    print("唯一问题：%d / %d" % (len(set(qs)), len(qs)))
    print("唯一回答：%d / %d" % (len(set(anss)), len(anss)))
    heart = sum(1 for a in anss if "♡" in a)
    tilde = sum(1 for a in anss if "~" in a)
    nick = sum(1 for a in anss if "杂鱼" in a or "哥哥" in a)
    print("带 ♡：%.0f%%  带 ~：%.0f%%  带 杂鱼/哥哥：%.0f%%" % (
        100 * heart / len(anss), 100 * tilde / len(anss), 100 * nick / len(anss)))
    al = [len(a) for a in anss]
    print("回答长度 min/avg/max：%d / %d / %d" % (min(al), sum(al) // len(al), max(al)))

    print()
    print("=" * 60)
    print("输出完成")
    print("  %s" % p1)
    print("  %s" % p2)
    print("=" * 60)
    print()
    print("随机抽 6 条检查连贯性：")
    for q, a in random.sample(final, 6):
        print("  [问] %s" % q)
        print("  [答] %s" % a)
        print("  " + "-" * 50)


if __name__ == "__main__":
    main()