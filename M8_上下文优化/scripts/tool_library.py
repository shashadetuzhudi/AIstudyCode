r"""
tool_library.py —— 100 个工具的定义（M8 下半部分配套）

【这个文件做什么】

    生成 100 个工具定义，覆盖 10 个领域，用来测试"工具太多装不下"的问题。

【为什么要 100 个】

    M4 实测：
        4 个工具 = 562 token（占 2048 的 27%）
        100 个工具 ≈ 14,050 token（占 686%）

    有了 100 个工具，才能验证"工具路由"的价值。

【结构】

    每个工具都是标准的 OpenAI function calling 格式：
        {
            "type": "function",
            "function": {
                "name": "...",
                "description": "...（含适用/不适用）",
                "parameters": {...}
            }
        }

【10 个领域】

    数学(10) 时间(8) 天气(6) 文件(10) 网页(8)
    数据库(9) 邮件(7) 知识库(8) 系统(8) 文本处理(10)
    代码(8) 网络(8)
    ────────────────
    合计：100

【用法】

    from tool_library import build_tool_library
    tools = build_tool_library()
    print(len(tools))    # 100
"""

import json


def _tool(name, description, properties=None, required=None):
    """构造一个工具定义的快捷函数。"""
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties or {},
                "required": required or [],
            },
        },
    }


def _s(name, desc):
    """字符串参数的快捷构造。"""
    return {"type": "string", "description": "%s。%s" % (name, desc) if desc else name}


def _i(name, desc):
    """整数参数的快捷构造。"""
    return {"type": "integer", "description": "%s。%s" % (name, desc) if desc else name}


def build_tool_library():
    """构建 100 个工具的完整列表。"""
    T = []

    # ==========================================================
    # 一、数学计算类（10 个）
    # ==========================================================
    T.append(_tool(
        "calculator",
        "计算数学表达式并返回精确结果。支持加减乘除和括号。"
        "适用：需要精确计算的数学题，如 17*23、(100-30)/2。"
        "不适用：查时间、查天气、查资料、单位换算。",
        {"expression": _s("expression", "数学表达式，如 17*23")},
        ["expression"],
    ))
    T.append(_tool(
        "unit_convert",
        "单位换算：长度、重量、温度、面积、体积。"
        "适用：如「5公里等于多少米」「100华氏度是多少摄氏度」。"
        "不适用：货币汇率（用 currency_convert）、纯数学计算。",
        {"value": _s("value", "数值"),
         "from_unit": _s("from_unit", "源单位，如 km"),
         "to_unit": _s("to_unit", "目标单位，如 m")},
        ["value", "from_unit", "to_unit"],
    ))
    T.append(_tool(
        "statistics",
        "计算一组数据的统计量：均值、中位数、标准差、最大最小值。"
        "适用：给一堆数字求统计指标。不适用：单次数学计算。",
        {"numbers": _s("numbers", "逗号分隔的数字，如 1,2,3,4,5")},
        ["numbers"],
    ))
    T.append(_tool(
        "percentage",
        "计算百分比：求占比、增减幅、折扣价。"
        "适用：「A 占 B 的百分之几」「原价 100 打八折」。不适用：复杂图表分析。",
        {"value": _s("value", "数值"),
         "total": _s("total", "基数"),
         "mode": _s("mode", "模式：ratio/change/discount")},
        ["value", "total"],
    ))
    T.append(_tool(
        "round_number",
        "对数字做四舍五入、向上取整、向下取整。"
        "适用：需要控制小数位数时。不适用：复杂计算。",
        {"value": _s("value", "数值"),
         "digits": _i("digits", "保留几位小数"),
         "mode": _s("mode", "模式：round/ceil/floor")},
        ["value"],
    ))
    T.append(_tool(
        "solve_equation",
        "解一元一次或一元二次方程。"
        "适用：「2x+3=7 求x」「x^2-5x+6=0」。不适用：多元方程组。",
        {"equation": _s("equation", "方程表达式，如 2x+3=7")},
        ["equation"],
    ))
    T.append(_tool(
        "gcd_lcm",
        "求最大公约数和最小公倍数。"
        "适用：「12 和 18 的最大公约数」。不适用：其他数学运算。",
        {"a": _i("a", "第一个整数"), "b": _i("b", "第二个整数")},
        ["a", "b"],
    ))
    T.append(_tool(
        "prime_check",
        "判断一个数是否为质数，或列出范围内的质数。"
        "适用：「97 是质数吗」。不适用：大数分解。",
        {"number": _i("number", "要判断的整数")},
        ["number"],
    ))
    T.append(_tool(
        "random_number",
        "生成指定范围内的随机数。"
        "适用：「生成 1 到 100 的随机数」。不适用：加密随机数。",
        {"min": _i("min", "最小值"), "max": _i("max", "最大值")},
        ["min", "max"],
    ))
    T.append(_tool(
        "compound_interest",
        "计算复利、贷款月供、投资回报。"
        "适用：「贷款 100 万，利率 4%，20 年月供多少」。不适用：简单加减乘除。",
        {"principal": _s("principal", "本金"),
         "rate": _s("rate", "年利率，如 0.04"),
         "years": _i("years", "年数")},
        ["principal", "rate", "years"],
    ))

    # ==========================================================
    # 二、时间日期类（8 个）
    # ==========================================================
    T.append(_tool(
        "get_time",
        "获取当前日期和时间。"
        "适用：问「现在几点了」「今天几号」「今天星期几」。"
        "不适用：数学计算、查天气、查资料。",
        {},
        [],
    ))
    T.append(_tool(
        "date_diff",
        "计算两个日期之间相差多少天。"
        "适用：「2024-01-01 到今天过了多少天」。不适用：获取当前时间。",
        {"start": _s("start", "开始日期 YYYY-MM-DD"),
         "end": _s("end", "结束日期，留空表示今天")},
        ["start"],
    ))
    T.append(_tool(
        "date_add",
        "在某个日期上加或减若干天/月/年。"
        "适用：「今天往后 30 天是哪天」。不适用：单纯查日期差。",
        {"date": _s("date", "基准日期 YYYY-MM-DD"),
         "amount": _i("amount", "加减数值"),
         "unit": _s("unit", "单位：day/month/year")},
        ["date", "amount", "unit"],
    ))
    T.append(_tool(
        "timezone_convert",
        "把时间从一个时区转换到另一个时区。"
        "适用：「北京时间下午 3 点是纽约几点」。不适用：获取当前时间。",
        {"time": _s("time", "时间 HH:MM"),
         "from_tz": _s("from_tz", "源时区，如 Asia/Shanghai"),
         "to_tz": _s("to_tz", "目标时区，如 America/New_York")},
        ["time", "from_tz", "to_tz"],
    ))
    T.append(_tool(
        "is_weekend",
        "判断某个日期是周末还是工作日。"
        "适用：「2024-12-25 是周末吗」。不适用：其他日期计算。",
        {"date": _s("date", "日期 YYYY-MM-DD")},
        ["date"],
    ))
    T.append(_tool(
        "lunar_date",
        "查询某个公历日期对应的农历日期、节气。"
        "适用：「今天农历几号」「今年春节是几月几号」。不适用：简单日期计算。",
        {"date": _s("date", "公历日期 YYYY-MM-DD")},
        ["date"],
    ))
    T.append(_tool(
        "count_business_days",
        "计算两个日期之间有多少个工作日（排除周末）。"
        "适用：「这个月还有几个工作日」。不适用：总天数计算。",
        {"start": _s("start", "开始日期"),
         "end": _s("end", "结束日期")},
        ["start", "end"],
    ))
    T.append(_tool(
        "timer_set",
        "设置一个提醒计时器。"
        "适用：「10 分钟后提醒我」。不适用：查询当前时间。",
        {"seconds": _i("seconds", "多少秒后提醒"),
         "message": _s("message", "提醒内容")},
        ["seconds"],
    ))

    # ==========================================================
    # 三、天气类（6 个）
    # ==========================================================
    T.append(_tool(
        "get_weather",
        "查询指定城市的实时天气（温度、天气现象、风向风力）。"
        "适用：「北京今天天气怎么样」「上海现在多少度」。"
        "不适用：未来天气预报（用 get_forecast）、空气质量（用 get_aqi）、历史天气。",
        {"city": _s("city", "城市名，如 北京、上海、广州")},
        ["city"],
    ))
    T.append(_tool(
        "get_forecast",
        "查询未来几天的天气预报。"
        "适用：「明天会下雨吗」「未来三天天气」。"
        "不适用：当前实时天气（用 get_weather）。",
        {"city": _s("city", "城市名"),
         "days": _i("days", "预报几天，默认 3")},
        ["city"],
    ))
    T.append(_tool(
        "get_aqi",
        "查询城市空气质量指数和主要污染物。"
        "适用：「北京空气质量怎么样」「今天能开窗吗」。"
        "不适用：温度天气（用 get_weather）。",
        {"city": _s("city", "城市名")},
        ["city"],
    ))
    T.append(_tool(
        "get_historical_weather",
        "查询某个历史日期的天气。"
        "适用：「去年今天天气怎么样」。不适用：当前天气、未来预报。",
        {"city": _s("city", "城市名"),
         "date": _s("date", "历史日期 YYYY-MM-DD")},
        ["city", "date"],
    ))
    T.append(_tool(
        "get_sunrise_sunset",
        "查询某地某天的日出日落时间。"
        "适用：「北京今天几点日落」。不适用：天气温度。",
        {"city": _s("city", "城市名"),
         "date": _s("date", "日期，默认今天")},
        ["city"],
    ))
    T.append(_tool(
        "compare_weather",
        "对比两个城市的天气。"
        "适用：「北京和上海哪个更热」。不适用：单城市天气查询。",
        {"city_a": _s("city_a", "城市A"),
         "city_b": _s("city_b", "城市B")},
        ["city_a", "city_b"],
    ))

    # ==========================================================
    # 四、文件操作类（10 个）
    # ==========================================================
    T.append(_tool(
        "read_file",
        "读取文本文件的完整内容。"
        "适用：「看一下 config.json 的内容」「读取 README.md」。"
        "不适用：搜索文件名（用 search_file）、写文件（用 write_file）。",
        {"path": _s("path", "文件路径，支持相对和绝对路径。示例：./config.json")},
        ["path"],
    ))
    T.append(_tool(
        "write_file",
        "把内容写入文件（覆盖已有内容）。"
        "适用：「把这段文本保存到 out.txt」。不适用：读取文件、追加内容。",
        {"path": _s("path", "文件路径"),
         "content": _s("content", "要写入的内容")},
        ["path", "content"],
    ))
    T.append(_tool(
        "append_file",
        "在文件末尾追加内容。"
        "适用：「在日志文件末尾加一行」。不适用：覆盖写入。",
        {"path": _s("path", "文件路径"),
         "content": _s("content", "要追加的内容")},
        ["path", "content"],
    ))
    T.append(_tool(
        "search_file",
        "按文件名模式搜索文件。"
        "适用：「找一下所有 .py 文件」「搜 config 开头的文件」。"
        "不适用：按内容搜索（用 grep_content）。",
        {"pattern": _s("pattern", "文件名模式，如 *.py 或 config*"),
         "root": _s("root", "搜索起点目录，默认当前目录"),
         "limit": _i("limit", "最多返回几个，默认 20")},
        ["pattern"],
    ))
    T.append(_tool(
        "grep_content",
        "在文件内容里搜索关键词。"
        "适用：「哪些文件里有 TODO」「搜一下定义这个函数的地方」。"
        "不适用：按文件名搜索（用 search_file）。",
        {"pattern": _s("pattern", "要搜索的关键词或正则"),
         "root": _s("root", "搜索目录，默认当前"),
         "file_pattern": _s("file_pattern", "限定文件类型，如 *.py")},
        ["pattern"],
    ))
    T.append(_tool(
        "list_dir",
        "列出目录下的文件和子目录。"
        "适用：「看看当前目录有什么」。不适用：递归搜索文件。",
        {"path": _s("path", "目录路径，默认当前目录")},
        [],
    ))
    T.append(_tool(
        "file_info",
        "获取文件的大小、修改时间、类型等元信息。"
        "适用：「这个文件多大」「什么时候改的」。不适用：读取内容。",
        {"path": _s("path", "文件路径")},
        ["path"],
    ))
    T.append(_tool(
        "create_dir",
        "创建目录（含多级）。"
        "适用：「建一个 out/data 目录」。不适用：创建文件。",
        {"path": _s("path", "目录路径")},
        ["path"],
    ))
    T.append(_tool(
        "delete_file",
        "删除文件。危险操作，需二次确认。"
        "适用：「删掉 temp.txt」。不适用：删除目录。",
        {"path": _s("path", "文件路径"),
         "confirm": _s("confirm", "确认标记，必须传 yes")},
        ["path", "confirm"],
    ))
    T.append(_tool(
        "copy_file",
        "复制文件到新位置。"
        "适用：「把 a.txt 复制成 b.txt」。不适用：移动文件。",
        {"src": _s("src", "源路径"),
         "dst": _s("dst", "目标路径")},
        ["src", "dst"],
    ))

    # ==========================================================
    # 五、网页/网络类（8 个）
    # ==========================================================
    T.append(_tool(
        "fetch_url",
        "抓取网页并返回纯文本内容。"
        "适用：「打开这个链接看看内容」。不适用：搜索网页（用 web_search）。",
        {"url": _s("url", "完整 URL，以 http 开头")},
        ["url"],
    ))
    T.append(_tool(
        "web_search",
        "用搜索引擎在网上搜索信息，返回搜索结果列表。"
        "适用：搜新闻、搜资讯、搜最新消息、搜某个话题的公开信息、"
        "「搜一下最近的 AI 新闻」「查一下某事件的最新进展」。"
        "不适用：抓取具体网页正文（用 fetch_url）、检索内部知识库（用 search_knowledge）。",
        {"query": _s("query", "搜索关键词"),
         "num": _i("num", "返回几条，默认 5")},
        ["query"],
    ))
    T.append(_tool(
        "extract_links",
        "从一个网页里提取所有链接。"
        "适用：「这个页面上有哪些链接」。不适用：抓正文。",
        {"url": _s("url", "网页地址")},
        ["url"],
    ))
    T.append(_tool(
        "http_get",
        "发送 HTTP GET 请求，返回状态码和响应体。"
        "适用：「测一下这个接口返回什么」。不适用：抓网页正文（用 fetch_url）。",
        {"url": _s("url", "请求地址"),
         "headers": _s("headers", "请求头，JSON 格式")},
        ["url"],
    ))
    T.append(_tool(
        "http_post",
        "发送 HTTP POST 请求。"
        "适用：「往这个接口提交数据」。不适用：GET 请求。",
        {"url": _s("url", "请求地址"),
         "body": _s("body", "请求体，JSON 格式")},
        ["url", "body"],
    ))
    T.append(_tool(
        "check_url_status",
        "检查一个 URL 是否可访问、返回什么状态码。"
        "适用：「这个链接还能打开吗」。不适用：获取内容。",
        {"url": _s("url", "要检查的地址")},
        ["url"],
    ))
    T.append(_tool(
        "dns_lookup",
        "查询域名的 DNS 记录（A / CNAME / MX / TXT）。"
        "适用：「这个域名解析到哪个 IP」。不适用：网页抓取。",
        {"domain": _s("domain", "域名，如 example.com"),
         "record_type": _s("record_type", "记录类型，默认 A")},
        ["domain"],
    ))
    T.append(_tool(
        "whois_lookup",
        "查询域名的注册信息（注册商、到期时间、NS）。"
        "适用：「这个域名什么时候到期」。不适用：DNS 解析。",
        {"domain": _s("domain", "域名")},
        ["domain"],
    ))

    # ==========================================================
    # 六、数据库类（9 个）
    # ==========================================================
    T.append(_tool(
        "sql_query",
        "执行只读 SQL 查询（只支持 SELECT）。"
        "适用：「查一下 users 表里有多少人」。"
        "不适用：修改数据（用 sql_execute）、查看表结构（用 describe_table）。",
        {"sql": _s("sql", "SELECT 语句"),
         "db": _s("db", "数据库名，默认 main"),
         "limit": _i("limit", "最多返回行数，默认 100")},
        ["sql"],
    ))
    T.append(_tool(
        "sql_execute",
        "执行写操作 SQL（INSERT/UPDATE/DELETE）。危险，需确认。"
        "适用：「把这些数据插进去」。不适用：查询数据。",
        {"sql": _s("sql", "SQL 语句"),
         "db": _s("db", "数据库名"),
         "confirm": _s("confirm", "必须传 yes 才执行")},
        ["sql", "confirm"],
    ))
    T.append(_tool(
        "list_tables",
        "列出数据库里所有表名。"
        "适用：「这个库有哪些表」。不适用：查看表的数据。",
        {"db": _s("db", "数据库名，默认 main")},
        [],
    ))
    T.append(_tool(
        "describe_table",
        "查看表结构：字段名、类型、是否可空、默认值。"
        "适用：「users 表有哪些字段」。不适用：查表里的数据。",
        {"table": _s("table", "表名"),
         "db": _s("db", "数据库名")},
        ["table"],
    ))
    T.append(_tool(
        "count_rows",
        "统计表里有多少行，可带条件。"
        "适用：「昨天注册了多少用户」。不适用：查具体数据。",
        {"table": _s("table", "表名"),
         "where": _s("where", "WHERE 条件，可省略")},
        ["table"],
    ))
    T.append(_tool(
        "explain_query",
        "分析一条 SQL 的执行计划，看有没有走索引。"
        "适用：「这个查询为什么慢」。不适用：直接执行查询。",
        {"sql": _s("sql", "要分析的 SQL")},
        ["sql"],
    ))
    T.append(_tool(
        "db_size",
        "查询数据库或表占用的磁盘空间。"
        "适用：「这个表有多大」。不适用：行数统计。",
        {"db": _s("db", "数据库名"),
         "table": _s("table", "表名，可省略")},
        [],
    ))
    T.append(_tool(
        "export_csv",
        "把查询结果导出成 CSV 文件。"
        "适用：「把这个查询结果存成 csv」。不适用：直接返回数据。",
        {"sql": _s("sql", "SELECT 语句"),
         "path": _s("path", "输出文件路径")},
        ["sql", "path"],
    ))
    T.append(_tool(
        "import_csv",
        "把 CSV 文件导入数据库表。"
        "适用：「把这个 csv 导进库里」。不适用：导出数据。",
        {"path": _s("path", "CSV 文件路径"),
         "table": _s("table", "目标表名")},
        ["path", "table"],
    ))

    # ==========================================================
    # 七、邮件/消息类（7 个）
    # ==========================================================
    T.append(_tool(
        "send_email",
        "发送邮件。"
        "适用：「给某人发封邮件」。不适用：查看收件箱。",
        {"to": _s("to", "收件人邮箱"),
         "subject": _s("subject", "邮件主题"),
         "body": _s("body", "邮件正文")},
        ["to", "subject", "body"],
    ))
    T.append(_tool(
        "list_inbox",
        "列出收件箱里的邮件。"
        "适用：「最近有哪些邮件」。不适用：发邮件。",
        {"limit": _i("limit", "返回几封，默认 10"),
         "unread_only": _s("unread_only", "只看未读，传 true")},
        [],
    ))
    T.append(_tool(
        "search_email",
        "按关键词搜索邮件。"
        "适用：「找一下关于项目的邮件」。不适用：列出全部邮件。",
        {"query": _s("query", "搜索关键词"),
         "limit": _i("limit", "返回几封")},
        ["query"],
    ))
    T.append(_tool(
        "read_email",
        "读取某封邮件的完整内容。"
        "适用：「看看这封邮件说了什么」。不适用：列出邮件。",
        {"email_id": _s("email_id", "邮件 ID")},
        ["email_id"],
    ))
    T.append(_tool(
        "send_sms",
        "发送短信。"
        "适用：「发条短信提醒他」。不适用：发邮件。",
        {"phone": _s("phone", "手机号"),
         "message": _s("message", "短信内容")},
        ["phone", "message"],
    ))
    T.append(_tool(
        "send_webhook",
        "向一个 webhook 地址推送消息（钉钉/飞书/企业微信）。"
        "适用：「把这个结果推到群里」。不适用：发邮件。",
        {"url": _s("url", "webhook 地址"),
         "content": _s("content", "消息内容")},
        ["url", "content"],
    ))
    T.append(_tool(
        "create_calendar_event",
        "创建日历日程。"
        "适用：「明天下午 3 点安排个会议」。不适用：发提醒消息。",
        {"title": _s("title", "日程标题"),
         "start": _s("start", "开始时间 YYYY-MM-DD HH:MM"),
         "duration_min": _i("duration_min", "时长（分钟）")},
        ["title", "start"],
    ))

    # ==========================================================
    # 八、知识库类（8 个）
    # ==========================================================
    T.append(_tool(
        "search_knowledge",
        "检索内部知识库文档。"
        "适用：问公司制度、产品文档、内部规范里的内容。"
        "不适用：搜索网页（用 web_search）、搜索代码（用 grep_content）。",
        {"query": _s("query", "检索关键词或自然语言描述"),
         "top_k": _i("top_k", "返回几条，默认 3")},
        ["query"],
    ))
    T.append(_tool(
        "get_doc",
        "按 ID 获取一篇知识库文档的全文。"
        "适用：「把 K12 那篇文档完整给我」。不适用：模糊搜索。",
        {"doc_id": _s("doc_id", "文档 ID，如 K12")},
        ["doc_id"],
    ))
    T.append(_tool(
        "list_docs",
        "列出知识库里所有文档的标题。"
        "适用：「知识库里都有什么」。不适用：搜索具体内容。",
        {"category": _s("category", "分类过滤，可省略")},
        [],
    ))
    T.append(_tool(
        "add_doc",
        "往知识库新增一篇文档。"
        "适用：「把这段内容存进知识库」。不适用：修改已有文档。",
        {"title": _s("title", "文档标题"),
         "content": _s("content", "文档内容"),
         "category": _s("category", "分类")},
        ["title", "content"],
    ))
    T.append(_tool(
        "update_doc",
        "更新知识库里已有文档的内容。"
        "适用：「把 K12 那篇改一下」。不适用：新增文档。",
        {"doc_id": _s("doc_id", "文档 ID"),
         "content": _s("content", "新内容")},
        ["doc_id", "content"],
    ))
    T.append(_tool(
        "wiki_summary",
        "查询维基百科某个词条的摘要。"
        "适用：「什么是量子纠缠」。不适用：内部知识库检索。",
        {"term": _s("term", "词条名称")},
        ["term"],
    ))
    T.append(_tool(
        "translate",
        "翻译文本。"
        "适用：「把这段话翻成英文」。不适用：改写润色。",
        {"text": _s("text", "要翻译的文本"),
         "target_lang": _s("target_lang", "目标语言，如 en、zh、ja")},
        ["text", "target_lang"],
    ))
    T.append(_tool(
        "explain_term",
        "解释一个技术术语的含义。"
        "适用：「什么是 RAG」「解释一下 JWT」。不适用：查网页。",
        {"term": _s("term", "术语名称"),
         "audience": _s("audience", "受众水平：beginner/expert")},
        ["term"],
    ))

    # ==========================================================
    # 九、系统信息类（8 个）
    # ==========================================================
    T.append(_tool(
        "get_cpu_info",
        "查询 CPU 型号、核心数、当前使用率。"
        "适用：「电脑 CPU 占用多少」「什么型号的 CPU」。不适用：内存查询。",
        {},
        [],
    ))
    T.append(_tool(
        "get_memory_info",
        "查询内存总量、已用、可用。"
        "适用：「内存还剩多少」。不适用：CPU 查询、磁盘查询。",
        {},
        [],
    ))
    T.append(_tool(
        "get_disk_info",
        "查询磁盘各分区容量和剩余空间。"
        "适用：「F 盘还剩多少空间」。不适用：内存查询。",
        {"drive": _s("drive", "盘符，如 F，可省略表示全部")},
        [],
    ))
    T.append(_tool(
        "list_processes",
        "列出正在运行的进程，按资源占用排序。"
        "适用：「哪些程序在吃 CPU」。不适用：启动进程。",
        {"sort_by": _s("sort_by", "排序依据：cpu/memory"),
         "limit": _i("limit", "返回几个，默认 10")},
        [],
    ))
    T.append(_tool(
        "get_network_info",
        "查询本机网络配置：IP、网关、DNS。"
        "适用：「我的 IP 是多少」。不适用：外网探测。",
        {},
        [],
    ))
    T.append(_tool(
        "check_port",
        "检查本机某个端口是否被占用、被哪个进程占用。"
        "适用：「8080 端口被谁占了」。不适用：扫描远程主机。",
        {"port": _i("port", "端口号")},
        ["port"],
    ))
    T.append(_tool(
        "get_env_var",
        "读取一个环境变量的值。"
        "适用：「PATH 环境变量是什么」。不适用：修改环境变量。",
        {"name": _s("name", "环境变量名")},
        ["name"],
    ))
    T.append(_tool(
        "run_command",
        "执行一条 shell 命令（危险，需确认）。"
        "适用：前面所有工具都做不到时兜底。不适用：能用专用工具的场景。",
        {"command": _s("command", "要执行的命令"),
         "confirm": _s("confirm", "必须传 yes")},
        ["command", "confirm"],
    ))

    # ==========================================================
    # 十、文本处理类（10 个）
    # ==========================================================
    T.append(_tool(
        "text_stats",
        "统计文本的字数、词数、行数、字符数。"
        "适用：「这段话多少字」。不适用：翻译。",
        {"text": _s("text", "要统计的文本")},
        ["text"],
    ))
    T.append(_tool(
        "extract_json",
        "从一段文本里提取 JSON 对象。"
        "适用：「把这个乱七八糟的响应里的 JSON 抠出来」。不适用：生成 JSON。",
        {"text": _s("text", "包含 JSON 的文本")},
        ["text"],
    ))
    T.append(_tool(
        "format_json",
        "格式化 JSON 字符串（缩进美化）。"
        "适用：「把这个 JSON 整理好看点」。不适用：提取 JSON。",
        {"text": _s("text", "JSON 字符串"),
         "indent": _i("indent", "缩进空格数，默认 2")},
        ["text"],
    ))
    T.append(_tool(
        "regex_match",
        "用正则表达式匹配文本，返回所有匹配项。"
        "适用：「把这个文本里所有邮箱地址找出来」。不适用：简单的包含判断。",
        {"pattern": _s("pattern", "正则表达式"),
         "text": _s("text", "要匹配的文本")},
        ["pattern", "text"],
    ))
    T.append(_tool(
        "text_replace",
        "在文本里做查找替换。"
        "适用：「把所有 A 换成 B」。不适用：正则替换（用 regex_replace）。",
        {"text": _s("text", "原文本"),
         "old": _s("old", "要替换的内容"),
         "new": _s("new", "替换成什么")},
        ["text", "old", "new"],
    ))
    T.append(_tool(
        "regex_replace",
        "用正则表达式做查找替换。"
        "适用：「把所有数字替换成 X」。不适用：普通文本替换。",
        {"text": _s("text", "原文本"),
         "pattern": _s("pattern", "正则表达式"),
         "replacement": _s("replacement", "替换内容")},
        ["text", "pattern", "replacement"],
    ))
    T.append(_tool(
        "split_text",
        "按分隔符切分文本，返回列表。"
        "适用：「按逗号把这段切开」。不适用：按字符数切块。",
        {"text": _s("text", "原文本"),
         "separator": _s("separator", "分隔符")},
        ["text", "separator"],
    ))
    T.append(_tool(
        "chunk_text",
        "把长文本按字符数切成等长块（用于分块存储）。"
        "适用：「把这篇长文切成 500 字一块」。不适用：按段落切。",
        {"text": _s("text", "原文本"),
         "size": _i("size", "每块字符数，默认 500"),
         "overlap": _i("overlap", "重叠字符数，默认 50")},
        ["text"],
    ))
    T.append(_tool(
        "markdown_to_text",
        "把 Markdown 转成纯文本（去掉标记符号）。"
        "适用：「去掉这段的 markdown 格式」。不适用：反向转换。",
        {"markdown": _s("markdown", "Markdown 文本")},
        ["markdown"],
    ))
    T.append(_tool(
        "diff_text",
        "对比两段文本的差异。"
        "适用：「这两版有什么不同」。不适用：单纯文本处理。",
        {"text_a": _s("text_a", "版本 A"),
         "text_b": _s("text_b", "版本 B")},
        ["text_a", "text_b"],
    ))

    # ==========================================================
    # 十一、代码类（8 个）
    # ==========================================================
    T.append(_tool(
        "run_python",
        "执行一段 Python 代码并返回输出。"
        "适用：「跑一下这段代码看结果」。不适用：执行 shell 命令。",
        {"code": _s("code", "Python 代码")},
        ["code"],
    ))
    T.append(_tool(
        "run_javascript",
        "执行一段 JavaScript 代码（Node.js）。"
        "适用：「跑一下这段 JS」。不适用：执行 Python。",
        {"code": _s("code", "JavaScript 代码")},
        ["code"],
    ))
    T.append(_tool(
        "lint_python",
        "检查 Python 代码的语法错误和风格问题。"
        "适用：「看看这段代码有什么问题」。不适用：执行代码。",
        {"code": _s("code", "Python 代码")},
        ["code"],
    ))
    T.append(_tool(
        "format_python",
        "格式化 Python 代码（类似 black）。"
        "适用：「把这段代码排版一下」。不适用：语法检查。",
        {"code": _s("code", "Python 代码")},
        ["code"],
    ))
    T.append(_tool(
        "explain_code",
        "解释一段代码的功能。"
        "适用：「这段代码是干嘛的」。不适用：执行代码。",
        {"code": _s("code", "代码片段"),
         "language": _s("language", "语言，如 python")},
        ["code"],
    ))
    T.append(_tool(
        "find_function",
        "在代码库里查找函数或类的定义位置。"
        "适用：「XXX 函数在哪定义的」。不适用：搜索普通文本。",
        {"name": _s("name", "函数或类名"),
         "root": _s("root", "搜索目录")},
        ["name"],
    ))
    T.append(_tool(
        "run_tests",
        "执行测试文件。"
        "适用：「跑一下测试看看有没有挂」。不适用：执行单段代码。",
        {"path": _s("path", "测试文件或目录")},
        ["path"],
    ))
    T.append(_tool(
        "git_status",
        "查看 git 仓库的当前状态。"
        "适用：「有哪些改动还没提交」。不适用：其他版本控制操作。",
        {"repo": _s("repo", "仓库路径，默认当前目录")},
        [],
    ))

    # ==========================================================
    # 十二、工具/辅助类（8 个）—— 补足 100
    # ==========================================================
    T.append(_tool(
        "base64_encode",
        "把文本编码成 Base64。"
        "适用：「把这段文字转成 base64」。不适用：解码。",
        {"text": _s("text", "原文")},
        ["text"],
    ))
    T.append(_tool(
        "base64_decode",
        "把 Base64 解码成文本。"
        "适用：「解开这个 base64」。不适用：编码。",
        {"text": _s("text", "Base64 字符串")},
        ["text"],
    ))
    T.append(_tool(
        "hash_text",
        "计算文本的哈希值（md5/sha1/sha256）。"
        "适用：「算一下这段的 sha256」。不适用：加解密。",
        {"text": _s("text", "原文"),
         "algorithm": _s("algorithm", "算法：md5/sha1/sha256")},
        ["text"],
    ))
    T.append(_tool(
        "uuid_generate",
        "生成一个 UUID。"
        "适用：「生成一个唯一 ID」。不适用：其他随机数。",
        {"version": _i("version", "UUID 版本，默认 4")},
        [],
    ))
    T.append(_tool(
        "generate_password",
        "生成随机密码。"
        "适用：「生成一个 16 位强密码」。不适用：生成 UUID。",
        {"length": _i("length", "长度，默认 16"),
         "include_symbols": _s("include_symbols", "是否含符号")},
        ["length"],
    ))
    T.append(_tool(
        "qrcode_generate",
        "把文本生成二维码图片。"
        "适用：「把这个链接做成二维码」。不适用：解析二维码。",
        {"text": _s("text", "要编码的内容"),
         "output": _s("output", "输出图片路径")},
        ["text"],
    ))
    T.append(_tool(
        "image_info",
        "获取图片的尺寸、格式、大小。"
        "适用：「这张图多大分辨率」。不适用：看图内容。",
        {"path": _s("path", "图片路径")},
        ["path"],
    ))
    T.append(_tool(
        "compress_zip",
        "把多个文件打包成 zip。"
        "适用：「把这些文件打包」。不适用：解压。",
        {"files": _s("files", "文件列表，逗号分隔"),
         "output": _s("output", "输出 zip 路径")},
        ["files", "output"],
    ))

    return T


def save_library(path):
    """保存工具库到 JSON。"""
    tools = build_tool_library()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(tools, f, ensure_ascii=False, indent=2)
    return len(tools)


if __name__ == "__main__":
    import os
    import sys

    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    tools = build_tool_library()
    print("工具库构建完成")
    print("总数：%d" % len(tools))
    print()

    # 统计各领域
    from collections import Counter
    names = [t["function"]["name"] for t in tools]
    print("前 10 个工具：")
    for n in names[:10]:
        print("  - %s" % n)
    print()

    # 检查重名
    dup = [n for n, c in Counter(names).items() if c > 1]
    if dup:
        print("⚠️ 重名工具：%s" % ", ".join(dup))
    else:
        print("✅ 无重名")

    # 估算 token
    total_chars = len(json.dumps(tools, ensure_ascii=False))
    print()
    print("JSON 总字符：%d" % total_chars)
    print("估算 token：约 %d（按 2.35 字符/token）" % int(total_chars / 2.35))

    # 保存
    out_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "data"))
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, "tools_100.json")
    save_library(out)
    print()
    print("已保存：%s" % out)