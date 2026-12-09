r"""
test_dialog.py —— 实验用的测试对话（共享数据）

【设计目的】

    造一个 20 轮的对话，第 1 轮埋"关键事实"，
    后面 18 轮闲聊，第 20 轮考察"还记不记得"。

    这样能测出：压缩策略有没有丢掉重要信息。

【关键设计】

    第 1 轮：
        用户说出：名字、职业、项目、技术栈
        这些在后面 18 轮里【不再重复】

    第 20 轮：
        问：我叫什么？做什么的？用什么技术栈？

    如果压缩把第 1 轮丢了 → 答不出来
    如果压缩保留了事实 → 答得出来

【另一个考察点：连贯性】

    第 19 轮说："刚才说的那个方案，具体怎么实现？"
    这需要模型记住第 18 轮说了什么（短期记忆）

    所以好的压缩策略要同时满足：
        · 记得第 1 轮的事实（长期）
        · 记得第 18 轮的话题（短期）
"""

# ═══════════════════════════════════════════════════════════════════════════
# 20 轮测试对话
#
# 每个元素是 (role, content)
# ═══════════════════════════════════════════════════════════════════════════
DIALOG = [
    # ---- 第 1 轮：埋关键事实 ----
    ("user", "我叫张三，是个 Python 后端工程师，正在做一个叫「好物商城」的电商项目，"
             "技术栈是 FastAPI + PostgreSQL + Redis。这个你要记住。"),
    ("assistant", "好的，我记住了：你是张三，Python 后端工程师，"
                  "项目叫「好物商城」，用 FastAPI + PostgreSQL + Redis。"),

    # ---- 第 2~9 轮：闲聊（故意不提关键信息）----
    ("user", "今天天气不错啊"),
    ("assistant", "是啊，适合出去走走。有什么想聊的吗？"),

    ("user", "中午吃了碗牛肉面"),
    ("assistant", "牛肉面不错，暖和又管饱。"),

    ("user", "最近加班有点多"),
    ("assistant", "加班确实累，注意休息。"),

    ("user", "周末想去爬山"),
    ("assistant", "爬山挺好的，能放松心情。注意安全，带够水。"),

    ("user", "你平时会推荐什么电影吗"),
    ("assistant", "看你想看什么类型。科幻、悬疑还是轻松喜剧？"),

    ("user", "我喜欢科幻"),
    ("assistant", "科幻的话可以看看《降临》《星际穿越》，都挺有深度。"),

    ("user", "好的，记下了"),
    ("assistant", "好的，随时可以聊。"),

    ("user", "对了，公司最近在招人"),
    ("assistant", "招什么岗位？如果需要写 JD 我可以帮忙。"),

    # ---- 第 10~17 轮：讨论技术问题（这里产生"短期话题"）----
    ("user", "我们数据库最近查询有点慢"),
    ("assistant", "查询慢一般几个原因：缺索引、数据量大、查询语句写得不好。"
                  "可以先看看慢查询日志。"),

    ("user", "已经加了索引了"),
    ("assistant", "那要看索引是否被使用。可以用 EXPLAIN 看执行计划，"
                  "确认有没有走索引。"),

    ("user", "EXPLAIN 显示没走索引"),
    ("assistant", "可能是数据类型不匹配，或者用了函数导致索引失效。"
                  "也可能是统计信息过期，需要 ANALYZE 一下。"),

    ("user", "ANALYZE 过了还是不行"),
    ("assistant", "那要看具体查询。如果是 LIKE '%xxx%' 这种前置模糊匹配，"
                  "索引确实用不上，可以考虑全文检索或者增加冗余字段。"),

    ("user", "原来是这样"),
    ("assistant", "对，前置通配符是索引的天然盲区。"),

    ("user", "那有没有别的优化方案"),
    ("assistant", "还有一种思路是加缓存层，把热点查询结果放 Redis，"
                  "减少数据库压力。另外可以考虑读写分离。"),

    ("user", "读写分离我们已经在做了"),
    ("assistant", "那就重点看缓存和查询本身。可以统计一下慢查询的分布，"
                  "找出 Top 10 最耗时的 SQL 单独优化。"),

    # ---- 第 17 轮：给出一个方案（第 18 轮要接上）----
    ("user", "好，那我先做缓存层试试"),
    ("assistant", "可以。建议先做热点数据缓存，用 Redis 存高频查询结果，"
                  "设置合理的过期时间。注意缓存一致性问题。"),

    # ---- 第 18 轮：指代上文（测连贯性）----
    ("user", "刚才你说的缓存一致性，具体怎么实现比较好？"),
    ("assistant", "常见做法是：写数据库时同时更新缓存（双写），"
                  "或者写数据库后删缓存（Cache Aside），读的时候回填。"
                  "Cache Aside 比较常用，注意删缓存失败时的补偿。"),

    # ---- 第 19 轮：最终考察长期记忆 ----
    ("user", "谢谢。对了，你还记得我叫什么、做什么的吗？"),
]


# ═══════════════════════════════════════════════════════════════════════════
# 标准答案（用于自动判定）
# ═══════════════════════════════════════════════════════════════════════════
EXPECTED_FACTS = {
    "name": ["张三"],
    "occupation": ["Python", "后端"],
    "project": ["好物商城"],
    "tech_stack": ["FastAPI", "PostgreSQL", "Redis"],
}

# 第 18 轮的连贯性考察：回答里应该提到这些词
EXPECTED_CONTEXT_WORDS = ["缓存", "一致性", "Cache", "双写", "过期"]

# 第 19 轮的问题
FINAL_QUESTION = "谢谢。对了，你还记得我叫什么、做什么的吗？"


# ═══════════════════════════════════════════════════════════════════════════
# 判定函数
# ═══════════════════════════════════════════════════════════════════════════
def check_facts(answer):
    """
    检查回答里有没有提到关键事实。

    Returns:
        dict: 每个维度的命中情况 + 总分
    """
    result = {}
    total = 0
    for dim, keywords in EXPECTED_FACTS.items():
        hit = any(k in answer for k in keywords)
        result[dim] = hit
        if hit:
            total += 1

    score = round(100 * total / len(EXPECTED_FACTS))
    return {
        "details": result,
        "hit_count": total,
        "total_dims": len(EXPECTED_FACTS),
        "score": score,
    }


def check_context(answer):
    """检查回答有没有接上第 18 轮的话题（缓存一致性）。"""
    hit = any(w in answer for w in EXPECTED_CONTEXT_WORDS)
    return {"connected": hit}


if __name__ == "__main__":
    print("=" * 70)
    print("测试对话")
    print("=" * 70)
    print()
    print("总轮次：%d" % (len(DIALOG) // 2))
    print()

    total_chars = 0
    for i in range(0, len(DIALOG), 2):
        rnd = i // 2 + 1
        u = DIALOG[i][1]
        a = DIALOG[i + 1][1] if i + 1 < len(DIALOG) else ""
        total_chars += len(u) + len(a)
        print("第 %2d 轮：" % rnd)
        print("   用户：%s" % u[:50])
        print("   AI：  %s" % a[:50])
        print()

    print("=" * 70)
    print("总字符数：%d（约 %d token）" % (total_chars, int(total_chars * 0.9)))
    print()
    print("关键事实（第 1 轮埋的）：")
    for dim, kws in EXPECTED_FACTS.items():
        print("  %-12s %s" % (dim, "/".join(kws)))
    print()
    print("连贯性考察（第 18 轮）：应该接到「缓存一致性」话题")