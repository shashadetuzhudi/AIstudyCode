"""
test_cases.py —— M3 测试题库

每道题带三个标注：
    q         问题
    gold      正确答案应来自哪个知识条目（如 "K01"）
    keywords  回答里应该出现的关键词（判断内容准确率）
    type      题型（直接 / 同义 / 组合）

题型设计：
    直接  —— 问题和知识条目标题基本一致，关键词检索也应该能找到
    同义  —— 用不同说法问，关键词检索可能失败，语义检索应该能中
    组合  —— 需要综合两条知识，考察多文档检索

为什么这个设计重要：
    如果只测"直接"型，BM25 和向量检索表现差不多，看不出差异。
    同义型才能拉开差距 —— 这是 M3 最想验证的点。
"""

TEST_CASES = [
    # ============ 直接型（问题 ≈ 知识标题）============
    {
        "id": "D1",
        "type": "直接",
        "q": "什么是原型链污染",
        "gold": ["K01"],
        "keywords": ["__proto__", "原型", "Object.prototype"],
        "note": "与 K01 标题几乎一致",
    },
    {
        "id": "D2",
        "type": "直接",
        "q": "什么是Log4j漏洞",
        "gold": ["K02"],
        "keywords": ["JNDI", "LDAP", "Log4j"],
        "note": "与 K02 标题一致",
    },
    {
        "id": "D3",
        "type": "直接",
        "q": "DNS重绑定是什么",
        "gold": ["K03"],
        "keywords": ["DNS", "TTL", "同源"],
        "note": "与 K03 标题接近",
    },
    {
        "id": "D4",
        "type": "直接",
        "q": "什么是子域名接管",
        "gold": ["K04"],
        "keywords": ["CNAME", "子域名", "接管"],
        "note": "与 K04 标题一致",
    },
    {
        "id": "D5",
        "type": "直接",
        "q": "HSTS是什么",
        "gold": ["K05"],
        "keywords": ["Strict-Transport-Security", "max-age", "HTTPS"],
        "note": "与 K05 标题一致",
    },

    # ============ 同义型（换个说法问）============
    # 设计说明：这些题故意【不用任何知识条目里的原词】，
    # 逼迫检索器做语义匹配，而不是关键词匹配。
    {
        "id": "S1",
        "type": "同义",
        "q": "网页脚本能偷偷改掉浏览器里的全局变量吗",
        "gold": ["K01"],
        "keywords": ["__proto__", "原型"],
        "note": "完全不含'原型链污染'字眼，描述现象",
    },
    {
        "id": "S2",
        "type": "同义",
        "q": "有个组件因为日志功能被远程执行代码的事故",
        "gold": ["K02"],
        "keywords": ["Log4j", "JNDI"],
        "note": "不提 Log4j 名字，只描述事故特征",
    },
    {
        "id": "S3",
        "type": "同义",
        "q": "网站停用了某个服务但解析记录还留着会怎样",
        "gold": ["K04"],
        "keywords": ["CNAME", "子域名", "接管"],
        "note": "描述成因，不含'子域名接管'词",
    },
    {
        "id": "S4",
        "type": "同义",
        "q": "如何避免用户第一次访问时被降级到明文传输",
        "gold": ["K05"],
        "keywords": ["HSTS", "HTTPS", "降级"],
        "note": "描述防护目标，不含 HSTS",
    },
    {
        "id": "S5",
        "type": "同义",
        "q": "页面被塞了恶意标记后还能执行吗，有什么办法拦住",
        "gold": ["K06"],
        "keywords": ["CSP", "Content-Security-Policy"],
        "note": "描述场景，不含 CSP",
    },
    {
        "id": "S6",
        "type": "同义",
        "q": "内存数据库没设密码暴露在公网能干什么",
        "gold": ["K13"],
        "keywords": ["Redis", "SSH", "公钥", "crontab"],
        "note": "不提 Redis 名字",
    },
    {
        "id": "S7",
        "type": "同义",
        "q": "传上去的文件被当成程序跑起来了怎么办",
        "gold": ["K14"],
        "keywords": ["白名单", "webshell", "不可执行"],
        "note": "描述后果，不含'文件上传'一词",
    },
    {
        "id": "S8",
        "type": "同义",
        "q": "能让我这边服务器去探测你们办公室的路由器吗",
        "gold": ["K15"],
        "keywords": ["SSRF", "内网"],
        "note": "完全口语化，不含 SSRF",
    },
    {
        "id": "S9",
        "type": "同义",
        "q": "密码太简单会被猜出来应该怎么加强",
        "gold": ["K18"],
        "keywords": ["复杂度", "MFA", "锁定"],
        "note": "口语化问法",
    },
    {
        "id": "S10",
        "type": "同义",
        "q": "前端代码里直接写了密钥会有什么风险",
        "gold": ["K19"],
        "keywords": ["JS", "硬编码", "泄露"],
        "note": "描述场景",
    },

    # ============ 组合型（需要多条知识）============
    {
        "id": "C1",
        "type": "组合",
        "q": "CSP和HSTS在防御上有什么区别",
        "gold": ["K05", "K06"],
        "keywords": ["CSP", "HSTS"],
        "note": "需要同时检索 K05 和 K06",
    },
    {
        "id": "C2",
        "type": "组合",
        "q": "CSRF和SameSite有什么关系",
        "gold": ["K07", "K08"],
        "keywords": ["CSRF", "SameSite"],
        "note": "需要 K07 和 K08",
    },
    {
        "id": "C3",
        "type": "组合",
        "q": "JWT的算法混淆和alg=none是一回事吗",
        "gold": ["K11"],
        "keywords": ["alg", "none", "混淆", "RS256"],
        "note": "同一知识条目内的两个概念",
    },
    {
        "id": "C4",
        "type": "组合",
        "q": "什么样的应用容易同时出现SSRF和DNS重绑定",
        "gold": ["K03", "K15"],
        "keywords": ["DNS", "SSRF", "内网"],
        "note": "需要 K03 和 K15 交叉",
    },
]


def get_by_type(t):
    return [c for c in TEST_CASES if c["type"] == t]


def summary():
    print("题库统计")
    print("=" * 50)
    for t in ["直接", "同义", "组合"]:
        cases = get_by_type(t)
        print("  %-4s %d 题：%s" % (t, len(cases), ", ".join(c["id"] for c in cases)))
    print("  %-4s %d 题" % ("合计", len(TEST_CASES)))
    print("=" * 50)


if __name__ == "__main__":
    summary()
    print()
    print("全部测试题：")
    print()
    for c in TEST_CASES:
        print("[%s][%s] %s" % (c["id"], c["type"], c["q"]))
        print("     应来自: %s" % ", ".join(c["gold"]))
        print("     关键词: %s" % ", ".join(c["keywords"]))
        print("     说明: %s" % c["note"])
        print()