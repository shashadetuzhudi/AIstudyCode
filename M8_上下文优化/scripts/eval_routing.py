r"""
eval_routing.py —— 工具路由效果评测（M8 下半部分配套）

【这个文件做什么】

    评估"工具检索"的效果：
        - 检索到的工具对不对
        - token 省了多少
        - 闲聊会不会误触发

【评测设计】

    20 道题，分三类：
        明确类（12 题）：该检索到某个具体工具
        多工具类（4 题）：可能需要多个工具
        闲聊类（4 题）：不该检索到任何工具

【测什么策略】

    full     全给 100 个工具（基准）
    top1     检索 Top-1
    top3     检索 Top-3
    top5     检索 Top-5
    top10    检索 Top-10

【指标】

    hit         期望工具是否在检索结果里
    token       实际发出的工具定义 token
    saved       token 节省比例

【用法】

    # 需要 tool_index.py 和 tool_router.py 已实现
    python eval_routing.py --tokens-per-tool 131

    # 或只测向量检索不调模型（快）
    python eval_routing.py --router-only
"""

import argparse
import json
import os
import sys

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.abspath(os.path.join(HERE, ".."))
DATA_DIR = os.path.join(BASE, "data")

sys.path.insert(0, HERE)


# ============================================================
# 题库
# ============================================================
TEST_CASES = [
    # ---- 明确类：该检索到某个具体工具 ----
    {"q": "帮我算一下 17 乘 23 等于多少", "expect": ["calculator"], "type": "明确"},
    {"q": "5 公里等于多少米", "expect": ["unit_convert"], "type": "明确"},
    {"q": "现在几点了", "expect": ["get_time"], "type": "明确"},
    {"q": "2024年1月1日到今天过了多少天", "expect": ["date_diff"], "type": "明确"},
    {"q": "北京今天天气怎么样", "expect": ["get_weather"], "type": "明确"},
    {"q": "上海空气质量如何", "expect": ["get_aqi"], "type": "明确"},
    {"q": "读一下 config.json 的内容", "expect": ["read_file"], "type": "明确"},
    {"q": "找一下所有 py 文件", "expect": ["search_file"], "type": "明确"},
    {"q": "这个数据库里有哪些表", "expect": ["list_tables"], "type": "明确"},
    {"q": "查一下 users 表有多少条记录", "expect": ["sql_query", "count_rows"], "type": "明确"},
    {"q": "搜一下最近的 AI 新闻", "expect": ["web_search"], "type": "明确"},
    {"q": "把这段话翻译成英文", "expect": ["translate"], "type": "明确"},

    # ---- 多工具类：可能需要组合 ----
    {"q": "读取 data.csv，统计里面有多少行", "expect": ["read_file", "text_stats", "count_rows"], "type": "多工具"},
    {"q": "查一下服务器内存还剩多少，然后告诉我现在几点", "expect": ["get_memory_info", "get_time"], "type": "多工具"},
    {"q": "把这个 JSON 格式化一下，然后保存到文件", "expect": ["format_json", "write_file"], "type": "多工具"},
    {"q": "搜索一下所有含 TODO 的文件，把结果写进 report.txt", "expect": ["grep_content", "write_file"], "type": "多工具"},

    # ---- 闲聊类：不该检索到任何工具 ----
    {"q": "你好", "expect": [], "type": "闲聊"},
    {"q": "你是谁", "expect": [], "type": "闲聊"},
    {"q": "谢谢，今天聊得挺开心", "expect": [], "type": "闲聊"},
    {"q": "今天心情不太好", "expect": [], "type": "闲聊"},
]


def load_tools():
    """加载 100 个工具。"""
    path = os.path.join(DATA_DIR, "tools_100.json")
    if not os.path.exists(path):
        print("[错误] 找不到 %s" % path)
        print("先跑：python tool_library.py")
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def count_tools_tokens(tools):
    """估算一组工具定义的 token 数。"""
    return int(len(json.dumps(tools, ensure_ascii=False)) / 2.35)


def judge(case, retrieved_names):
    """
    判断检索结果。

    返回：
        hit       期望工具是否命中
        false_pos 闲聊题却检索到工具
        extra     Top-K 里有多少不相关的工具
    """
    expect = set(case["expect"])
    got = set(retrieved_names)

    if not expect:
        # 闲聊题：不该检索到任何工具
        return {
            "hit": len(got) == 0,
            "false_pos": len(got) > 0,
            "matched": [],
            "missed": [],
            "extra": sorted(got),
        }

    matched = expect & got
    missed = expect - got
    extra = got - expect

    return {
        "hit": len(matched) > 0,       # 至少命中一个
        "full_hit": len(missed) == 0,  # 全部命中
        "false_pos": False,
        "matched": sorted(matched),
        "missed": sorted(missed),
        "extra": sorted(extra),
    }


def run_strategy(name, router, tools, top_k, cases):
    """跑一种策略。"""
    print()
    print("=" * 76)
    print("策略：%s" % name)
    print("=" * 76)

    results = []
    sample_tokens = []
    hit_n = 0
    full_hit_n = 0
    false_pos_n = 0
    no_retrieval_n = 0

    for case in cases:
        q = case["q"]

        if top_k is None:
            # 全给
            retrieved = tools
        else:
            try:
                retrieved = router.route(q, top_k=top_k)
            except Exception as e:
                print("  [错误] route() 失败：%s" % e)
                retrieved = []

        names = [t["function"]["name"] for t in retrieved]

        # 【基准策略特殊处理】全给 100 个时：
        #   期望工具必然在里面 → 视为命中
        #   但闲聊题"不该检索到任何工具"，全给策略必然误触发
        if top_k is None:
            if case["type"] == "闲聊":
                j = {
                    "hit": False,
                    "full_hit": False,
                    "false_pos": True,
                    "matched": [],
                    "missed": [],
                    "extra": [],
                }
            else:
                j = {
                    "hit": True,
                    "full_hit": True,
                    "false_pos": False,
                    "matched": case["expect"],
                    "missed": [],
                    "extra": [],
                }
        else:
            j = judge(case, names)

        tok = count_tools_tokens(retrieved) if retrieved else 0
        sample_tokens.append(tok)

        if not names:
            no_retrieval_n += 1

        if j["hit"]:
            hit_n += 1
        if j.get("full_hit"):
            full_hit_n += 1
        if j["false_pos"]:
            false_pos_n += 1

        mark = "✅" if j["hit"] else "❌"

        # 展示时的名字列表（全给时只显示前 4 个）
        if top_k is None:
            show_names = "<全部 100 个>" if case["type"] != "闲聊" else "<全部 100 个（误触发）>"
            extra_str = ""
        else:
            show_names = ",".join(names[:4]) if names else "（无）"
            extra_str = ""
            if j["extra"] and case["type"] != "闲聊":
                extra_str = "  多余:%s" % ",".join(j["extra"][:3])
            if j["missed"]:
                extra_str += "  漏:%s" % ",".join(j["missed"])

        print("  %s [%s] %-32s → %s%s" % (
            mark, case["type"], q[:32], show_names, extra_str,
        ))

        results.append({
            "q": q,
            "type": case["type"],
            "expect": case["expect"],
            "got": names,
            "tokens": tok,
            **j,
        })

    total = len(cases)
    avg_tok = sum(sample_tokens) / total

    print()
    print("  命中率：      %d/%d (%.0f%%)" % (hit_n, total, 100 * hit_n / total))
    print("  全命中率：    %d/%d (%.0f%%)" % (full_hit_n, total, 100 * full_hit_n / total))
    print("  闲聊误触发：  %d/%d" % (
        false_pos_n, sum(1 for c in cases if c["type"] == "闲聊")))
    print("  平均 token：  %.0f" % avg_tok)

    return {
        "name": name,
        "hit_rate": round(100 * hit_n / total, 1),
        "full_hit_rate": round(100 * full_hit_n / total, 1),
        "false_pos": false_pos_n,
        "avg_tokens": round(avg_tok, 0),
        "results": results,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--router-only", action="store_true",
                        help="只测路由，不调模型")
    parser.add_argument("--top-k-list", default="1,3,5,10",
                        help="要测的 Top-K 列表")
    parser.add_argument("--threshold", type=float, default=0.48,
                        help="相似度阈值（闲聊题返回空的依据）")
    args = parser.parse_args()

    print("=" * 76)
    print("工具路由效果评测")
    print("=" * 76)
    print()

    # ---- 加载工具 ----
    tools = load_tools()
    if tools is None:
        return 1

    print("工具库：%d 个工具" % len(tools))
    full_tokens = count_tools_tokens(tools)
    print("全量 token：约 %d" % full_tokens)
    print("题库：%d 题" % len(TEST_CASES))
    print()

    # ---- 尝试加载 router ----
    router = None
    try:
        from tool_index import ToolIndex
        from tool_router import ToolRouter

        idx = ToolIndex()
        vec_path = os.path.join(DATA_DIR, "tool_vectors.npy")
        if not os.path.exists(vec_path):
            print("[提示] 还没有向量索引（%s）" % vec_path)
            print("需要先实现 tool_index.py 并建索引：")
            print("  python tool_index.py --build")
            print()
            print("现在只跑『全给』基准，看 token 规模。")
        else:
            idx.load(vec_path)
            router = ToolRouter(idx, tools, threshold=args.threshold)
            print("路由已就绪（threshold=%.2f）" % args.threshold)
            print()
    except ImportError as e:
        print("[提示] tool_index.py / tool_router.py 还没写：%s" % e)
        print("先完成这两个文件，再跑完整评测。")
        print()
    except Exception as e:
        print("[提示] 路由初始化失败：%s" % e)
        print()

    # ---- 跑策略 ----
    all_results = []

    # 基准：全给
    all_results.append(run_strategy("全给 100 个", None, tools, None, TEST_CASES))

    # 各 Top-K
    if router is not None:
        ks = [int(x) for x in args.top_k_list.split(",")]
        for k in ks:
            all_results.append(run_strategy("检索 Top-%d" % k, router, tools, k, TEST_CASES))

    # ---- 汇总对比 ----
    print()
    print("=" * 76)
    print("对比汇总")
    print("=" * 76)
    print()
    print("%-16s %-12s %-12s %-12s %-10s" % (
        "策略", "命中率", "全命中率", "平均token", "节省"))
    print("-" * 76)

    base_tok = all_results[0]["avg_tokens"] if all_results else 0
    for r in all_results:
        saved = ""
        if base_tok and r["avg_tokens"]:
            saved = "%.0f%%" % (100 * (1 - r["avg_tokens"] / base_tok))
        print("%-16s %-12s %-12s %-12s %-10s" % (
            r["name"],
            "%.0f%%" % r["hit_rate"],
            "%.0f%%" % r["full_hit_rate"],
            "%.0f" % r["avg_tokens"],
            saved,
        ))

    # ---- 保存 ----
    os.makedirs(DATA_DIR, exist_ok=True)
    out = os.path.join(DATA_DIR, "routing_eval.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({
            "tool_count": len(tools),
            "full_tokens": full_tokens,
            "threshold": args.threshold,
            "strategies": all_results,
        }, f, ensure_ascii=False, indent=2)

    print()
    print("结果已保存：%s" % out)
    print()

    # ---- 解读 ----
    print("=" * 76)
    print("怎么读这张表")
    print("=" * 76)
    print()
    print("  · 命中率：期望工具有没有出现在检索结果里")
    print("  · 全命中率：期望的『所有』工具都出现了（多工具题关键）")
    print("  · 平均 token：实际塞进 prompt 的工具定义大小")
    print("  · 节省：相对全给省了多少")
    print()
    print("理想结果：")
    print("  · Top-3 命中率 >= 90%")
    print("  · 平均 token 从 13000 降到 500 以内")
    print("  · 闲聊题零误触发")
    print()

    return 0


if __name__ == "__main__":
    sys.exit(main())