r"""
compare_embeddings.py —— 三个 embedding 模型的对比实验

═══════════════════════════════════════════════════════════════════════════════
【这个脚本做什么】

    对同一批"工具检索"任务，分别用三个档次的模型跑一遍：

        差：bge-small-zh-v1.5      24M   183 MB
        中：bge-m3                 568M  2.2 GB
        好：Qwen3-Embedding-0.6B   596M  1.2 GB

    对比四个指标：
        ① Top-K 命中率
        ② 闲聊误触发率
        ③ 编码速度（建索引耗时）
        ④ 文件体积

═══════════════════════════════════════════════════════════════════════════════
【为什么不能直接比相似度分数】

    不同模型的分数尺度完全不同：
        bge-small   "你好" → calculator  0.387
        qwen3       "你好" → xxx        可能 0.15

    所以不能跨模型比"0.5 算不算高"。

    要比就比：
        · 命中率（期望工具在不在 Top-K 里）
        · 误触发率（闲聊题有没有匹配到工具）

    这两个指标和分数尺度无关。

═══════════════════════════════════════════════════════════════════════════════
【用法】

    # 先看有哪些模型装了
    python embedding_models.py --list

    # 跑对比（自动跳过未安装的）
    python compare_embeddings.py

    # 只跑某几个
    python compare_embeddings.py --models bge-small qwen3
"""

import argparse
import json
import os
import sys
import time

import numpy as np

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.abspath(os.path.join(HERE, "..", "data"))
sys.path.insert(0, HERE)


# ═══════════════════════════════════════════════════════════════════════════
# 测试集
# ═══════════════════════════════════════════════════════════════════════════
TEST_CASES = [
    # ---- 该用工具（15 题）----
    {"q": "帮我算一下 17 乘 23 等于多少", "expect": ["calculator"], "type": "明确"},
    {"q": "5 公里等于多少米", "expect": ["unit_convert"], "type": "明确"},
    {"q": "现在几点了", "expect": ["get_time"], "type": "明确"},
    {"q": "北京今天天气怎么样", "expect": ["get_weather", "get_aqi"], "type": "明确"},
    {"q": "上海空气质量如何", "expect": ["get_aqi"], "type": "明确"},
    {"q": "读一下 config.json 的内容", "expect": ["read_file"], "type": "明确"},
    {"q": "找一下所有 py 文件", "expect": ["search_file"], "type": "明确"},
    {"q": "这个数据库里有哪些表", "expect": ["list_tables"], "type": "明确"},
    {"q": "搜一下最近的 AI 新闻", "expect": ["web_search"], "type": "明确"},
    {"q": "把这段话翻译成英文", "expect": ["translate"], "type": "明确"},
    {"q": "统计一下这段文字多少字", "expect": ["text_stats"], "type": "明确"},
    {"q": "2024年1月1日到今天过了多少天", "expect": ["date_diff"], "type": "明确"},
    {"q": "把这个 JSON 格式化一下", "expect": ["format_json"], "type": "明确"},
    {"q": "生成一个 16 位密码", "expect": ["generate_password"], "type": "明确"},
    {"q": "帮我算下房贷月供", "expect": ["compound_interest"], "type": "明确"},

    # ---- 闲聊（8 题）----
    {"q": "你好", "expect": [], "type": "闲聊"},
    {"q": "谢谢", "expect": [], "type": "闲聊"},
    {"q": "你是谁", "expect": [], "type": "闲聊"},
    {"q": "今天心情不太好", "expect": [], "type": "闲聊"},
    {"q": "再见", "expect": [], "type": "闲聊"},
    {"q": "嗯嗯", "expect": [], "type": "闲聊"},
    {"q": "你说得对", "expect": [], "type": "闲聊"},
    {"q": "能聊聊天吗", "expect": [], "type": "闲聊"},
]


# ═══════════════════════════════════════════════════════════════════════════
def get_model_size_mb(model_key):
    """算模型目录占多大。"""
    try:
        from embedding_models import model_path, is_installed
        if not is_installed(model_key):
            return None
        p = model_path(model_key)
        total = 0
        for dirpath, _, filenames in os.walk(p):
            for fn in filenames:
                total += os.path.getsize(os.path.join(dirpath, fn))
        return round(total / (1024 * 1024), 1)
    except Exception:
        return None


def scan_threshold(scores_list, expect_list, thresholds):
    """
    给一个模型扫最优阈值。

    Args:
        scores_list: 每条查询的"期望工具最高分"（闲聊题是 Top-1 分数）
        expect_list: 每条查询的期望工具列表（闲聊题是空）
        thresholds:  要试的阈值列表

    Returns:
        最优阈值、对应的命中率、误触发率
    """
    best = None

    for th in thresholds:
        hit = 0
        fp = 0
        use_n = 0
        chat_n = 0

        for score, expect in zip(scores_list, expect_list):
            if not expect:
                # 闲聊题：Top-1 分数超过阈值 = 误触发
                chat_n += 1
                if score >= th:
                    fp += 1
            else:
                use_n += 1
                if score >= th:
                    hit += 1

        hit_rate = 100 * hit / use_n if use_n else 0
        fp_rate = 100 * fp / chat_n if chat_n else 0

        # 打分：命中率 - 误触发率×2（误触发惩罚加倍）
        score = hit_rate - fp_rate * 2

        if best is None or score > best["score"]:
            best = {
                "threshold": th,
                "hit_rate": hit_rate,
                "fp_rate": fp_rate,
                "score": score,
            }

    return best


def run_one_model(model_key, tools, top_ks=(1, 3, 5)):
    """
    对单个模型跑完整评测。

    返回 dict，包含所有指标。
    """
    from tool_index import ToolIndex

    print()
    print("=" * 78)
    print("测试模型：%s" % model_key.upper())
    print("=" * 78)
    print()

    # ---- 建索引（计时）----
    print("[1/3] 建索引...")
    idx = ToolIndex(model_key=model_key)

    t0 = time.time()
    idx._ensure_model()          # 单独算模型加载时间
    load_time = time.time() - t0

    t0 = time.time()
    texts = [ToolIndex.tool_to_text(t) for t in tools]
    vectors = idx._encode(texts, is_query=False)
    encode_time = time.time() - t0

    idx.vectors = vectors
    idx.tools = tools

    print()
    print("  模型加载：  %.2f 秒" % load_time)
    print("  编码 100 个：%.2f 秒" % encode_time)
    print("  向量形状：  %s" % (vectors.shape,))
    print()

    # ---- 逐条查询 ----
    print("[2/3] 检索 %d 条测试用例..." % len(TEST_CASES))

    t0 = time.time()
    all_scores = []          # 每条查询的全部相似度
    for case in TEST_CASES:
        q_vec = idx.encode_query(case["q"])
        all_scores.append(vectors @ q_vec)
    query_time = (time.time() - t0) / len(TEST_CASES) * 1000    # 毫秒/条

    print("  平均每条查询：%.1f 毫秒" % query_time)
    print()

    # ---- 扫描阈值 ----
    print("[3/3] 扫描最优阈值...")

    # 先算每条查询的"关键分数"
    key_scores = []          # 该用工具→期望工具最高分；闲聊→Top1 分
    for case, scores in zip(TEST_CASES, all_scores):
        if case["expect"]:
            best_expect = 0.0
            for i, t in enumerate(tools):
                if t["function"]["name"] in case["expect"]:
                    best_expect = max(best_expect, float(scores[i]))
            key_scores.append(best_expect)
        else:
            key_scores.append(float(np.max(scores)))

    expects = [c["expect"] for c in TEST_CASES]

    # 按模型类型给不同的阈值范围（分数尺度不一样）
    if model_key.startswith("qwen3"):
        thresholds = [x / 100 for x in range(20, 85, 2)]
    elif model_key.startswith("bge-m3"):
        thresholds = [x / 100 for x in range(25, 75, 2)]
    else:
        thresholds = [x / 100 for x in range(28, 62, 2)]

    best = scan_threshold(key_scores, expects, thresholds)

    print("  最优阈值：%.2f" % best["threshold"])
    print("  该用命中率：%.0f%%" % best["hit_rate"])
    print("  闲聊误触发：%.0f%%" % best["fp_rate"])
    print()

    # ---- 算各 Top-K 的命中率（在最优阈值下）----
    per_k = {}
    for k in top_ks:
        hit = 0
        full_hit = 0
        fp = 0
        use_n = 0
        chat_n = 0

        for case, scores in zip(TEST_CASES, all_scores):
            # 取 Top-K
            top_idx = np.argsort(-scores)[:k]
            retrieved = []
            for i in top_idx:
                if float(scores[i]) >= best["threshold"]:
                    retrieved.append(tools[i]["function"]["name"])

            if not case["expect"]:
                chat_n += 1
                if retrieved:
                    fp += 1
            else:
                use_n += 1
                got = set(retrieved)
                want = set(case["expect"])
                if got & want:
                    hit += 1
                if want.issubset(got):
                    full_hit += 1

        per_k[k] = {
            "hit": hit,
            "hit_rate": round(100 * hit / use_n, 0) if use_n else 0,
            "full_hit_rate": round(100 * full_hit / use_n, 0) if use_n else 0,
            "fp": fp,
            "fp_rate": round(100 * fp / chat_n, 0) if chat_n else 0,
        }

    # ---- 体积 ----
    size_mb = get_model_size_mb(model_key)

    return {
        "model": model_key,
        "dim": vectors.shape[1],
        "size_mb": size_mb,
        "load_time": round(load_time, 2),
        "encode_time": round(encode_time, 2),
        "query_ms": round(query_time, 1),
        "threshold": best["threshold"],
        "per_k": per_k,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", nargs="*", default=None,
                        help="只跑指定模型，如 --models bge-small qwen3")
    args = parser.parse_args()

    # ---- 加载工具库 ----
    tools_path = os.path.join(DATA_DIR, "tools_100.json")
    if not os.path.exists(tools_path):
        print("[错误] 找不到工具库")
        print("先运行：python tool_library.py")
        return 1

    with open(tools_path, encoding="utf-8") as f:
        tools = json.load(f)

    print("=" * 78)
    print("Embedding 模型对比实验")
    print("=" * 78)
    print()
    print("工具库：%d 个工具" % len(tools))
    print("测试集：%d 题（15 该用工具 + 8 闲聊）" % len(TEST_CASES))
    print()

    # ---- 检查安装了哪些模型 ----
    try:
        from embedding_models import MODELS, is_installed
    except ImportError:
        print("[错误] 找不到 embedding_models.py")
        return 1

    candidates = args.models if args.models else list(MODELS.keys())

    available = []
    skipped = []
    for key in candidates:
        if key not in MODELS:
            print("⚠️ 未知模型：%s（跳过）" % key)
            continue
        if is_installed(key):
            available.append(key)
        else:
            skipped.append(key)

    if not available:
        print("❌ 没有任何模型可用。")
        print()
        print("先下载：")
        for k in skipped:
            print("  python embedding_models.py --download %s" % k)
        return 1

    if skipped:
        print("跳过未安装的模型：%s" % ", ".join(skipped))
        print("（下载：python embedding_models.py --download <名字>）")
        print()

    print("将测试：%s" % ", ".join(available))
    print()

    # ---- 逐个跑 ----
    results = []
    for key in available:
        try:
            r = run_one_model(key, tools)
            results.append(r)
        except Exception as e:
            print()
            print("❌ %s 失败：%s" % (key, str(e)[:200]))
            print()

    if not results:
        return 1

    # ═══════════════════════════════════════════════════════════════
    # 汇总对比
    # ═══════════════════════════════════════════════════════════════
    print()
    print("=" * 78)
    print("汇总对比")
    print("=" * 78)
    print()

    # ---- 基础信息 ----
    print("【一、模型规格】")
    print()
    print("%-14s %-8s %-10s %-12s %-10s" % (
        "模型", "维度", "体积", "模型加载", "编码100个"))
    print("-" * 78)
    for r in results:
        print("%-14s %-8d %-10s %-12s %-10s" % (
            r["model"],
            r["dim"],
            "%.0f MB" % r["size_mb"] if r["size_mb"] else "-",
            "%.2f 秒" % r["load_time"],
            "%.2f 秒" % r["encode_time"],
        ))
    print()

    # ---- 检索质量 ----
    print("【二、检索质量（各模型用自己的最优阈值）】")
    print()
    print("%-14s %-10s %-12s %-14s %-12s" % (
        "模型", "最优阈值", "Top-1 命中", "Top-3 命中", "闲聊误触发"))
    print("-" * 78)
    for r in results:
        k3 = r["per_k"].get(3, {})
        k1 = r["per_k"].get(1, {})
        print("%-14s %-10.2f %-12s %-14s %-12s" % (
            r["model"],
            r["threshold"],
            "%.0f%%" % k1.get("hit_rate", 0),
            "%.0f%%" % k3.get("hit_rate", 0),
            "%.0f%%" % k3.get("fp_rate", 0),
        ))
    print()

    # ---- 速度 ----
    print("【三、检索速度】")
    print()
    print("%-14s %-14s" % ("模型", "单条查询耗时"))
    print("-" * 78)
    for r in results:
        print("%-14s %-14s" % (r["model"], "%.1f 毫秒" % r["query_ms"]))
    print()

    # ---- Top-K 详解 ----
    print("【四、各 Top-K 命中率对比】")
    print()
    for r in results:
        print("%s：" % r["model"])
        for k in sorted(r["per_k"].keys()):
            d = r["per_k"][k]
            print("   Top-%d：命中 %-4s 全命中 %-4s 误触发 %s" % (
                k,
                "%.0f%%" % d["hit_rate"],
                "%.0f%%" % d["full_hit_rate"],
                "%.0f%%" % d["fp_rate"],
            ))
        print()

    # ---- 结论 ----
    print("=" * 78)
    print("结论")
    print("=" * 78)
    print()

    if len(results) >= 2:
        # 找最好的
        best_hit = max(results, key=lambda r: r["per_k"].get(3, {}).get("hit_rate", 0))
        fastest = min(results, key=lambda r: r["query_ms"])
        smallest = min(results, key=lambda r: r["size_mb"] or 99999)

        print("  · 命中率最高：%s（Top-3 %s）" % (
            best_hit["model"], "%.0f%%" % best_hit["per_k"].get(3, {}).get("hit_rate", 0)))
        print("  · 查询最快：  %s（%.1f 毫秒/条）" % (fastest["model"], fastest["query_ms"]))
        print("  · 体积最小：  %s（%.0f MB）" % (
            smallest["model"], smallest["size_mb"] or 0))
        print()

        # 提升幅度
        if len(results) == 2:
            a, b = results[0], results[1]
            d_hit = b["per_k"].get(3, {}).get("hit_rate", 0) - a["per_k"].get(3, {}).get("hit_rate", 0)
            d_fp = b["per_k"].get(3, {}).get("fp_rate", 0) - a["per_k"].get(3, {}).get("fp_rate", 0)
            print("  %s vs %s：" % (b["model"], a["model"]))
            print("    Top-3 命中率 %+.0f 百分点" % d_hit)
            print("    闲聊误触发 %+.0f 百分点" % d_fp)
            print()

    print("  选型建议：")
    print("    · 工具少（< 50 个）：bge-small 够用，速度快")
    print("    · 工具多（50~500 个）：bge-m3，平衡")
    print("    · 追求质量：qwen3，但要注意分数尺度不同")
    print()

    # ---- 保存 ----
    out = os.path.join(DATA_DIR, "embedding_compare.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({
            "tool_count": len(tools),
            "case_count": len(TEST_CASES),
            "results": results,
        }, f, ensure_ascii=False, indent=2)

    print("结果已保存：%s" % out)
    print()

    return 0


if __name__ == "__main__":
    sys.exit(main())