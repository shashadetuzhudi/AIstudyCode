r"""
eval_rag_compare.py —— 四组对比评测（0.5B vs 1.5B × 有/无 RAG）

【四组设计】

    A: 无 RAG + 0.5B      ← 0.5B 的原始知识水平
    B: 有 RAG + 0.5B      ← RAG 对 0.5B 的提升
    C: 无 RAG + 1.5B      ← 1.5B 的原始知识水平
    D: 有 RAG + 1.5B      ← RAG 对 1.5B 的提升

    跑法（两条命令，产出四组）：
        python eval_rag_compare.py --port 8080 --model qwen05b --rag both
        python eval_rag_compare.py --port 8081 --model qwen15b --rag both

【评分（每题 4 分）】

    keyword   关键术语是否命中         0/1
    nohalluc  陷阱题承认不知道 / 普通题无明显错误  0/1
    cite      是否出现 [Axx] 引用标记    0/1
    length    30~500 字               0/1

【为什么要有 nohalluc】

    只看关键词命中，会漏掉"答对了一半但编了另一半"的情况。
    陷阱题专门测这个：知识库里没有的内容，模型会不会瞎编。

【用法】
    # 全量（20题 × 2组）
    python eval_rag_compare.py --port 8080 --model qwen05b --rag both

    # 快速验证（只跑 5 题）
    python eval_rag_compare.py --port 8080 --model qwen05b --rag both --limit 5

    # 只跑有 RAG 那组
    python eval_rag_compare.py --port 8081 --model qwen15b --rag on
"""

import argparse
import json
import os
import re
import sys
import time
import urllib.request

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
KNOWLEDGE = os.path.abspath(os.path.join(HERE, "..", "data", "anime_knowledge.md"))
OUT_DIR = os.path.abspath(os.path.join(HERE, "..", "结果"))

from test_cases_anime import TEST_CASES, summary as tc_summary


# ============================================================
# 拼 prompt
# ============================================================
def build_prompt_rag(question, retrieved, max_chars=700):
    """有 RAG：把资料塞进去。"""
    refs = []
    for doc, score in retrieved:
        content = doc["content"][:max_chars]
        refs.append("[%s] %s\n%s" % (doc["id"], doc["title"], content))

    return (
        "请只根据下面提供的参考资料回答问题。\n"
        "规则：\n"
        "1. 如果资料里没有相关信息，就直接回答\"资料里没提到\"，不要自己编。\n"
        "2. 回答时用 [编号] 标注你引用的是哪条资料。\n"
        "3. 回答要简洁，控制在 300 字以内。\n"
        "\n"
        "【参考资料】\n"
        "%s\n"
        "\n"
        "【问题】\n"
        "%s" % ("\n\n".join(refs), question)
    )


def build_prompt_plain(question):
    """无 RAG：直接问。"""
    return question


# ============================================================
# 调服务
# ============================================================
def call_model(base_url, model_name, user_message, max_tokens=350, temperature=0.3):
    """
    调 llama-server。
    不传 system（这次实验要排除风格干扰）。

    返回 (reply, elapsed, first_token)
    """
    body = {
        "model": model_name,
        "messages": [{"role": "user", "content": user_message}],
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": True,
    }

    req = urllib.request.Request(
        base_url + "/v1/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    t0 = time.time()
    pieces = []
    first = None

    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            for raw in resp:
                line = raw.decode("utf-8", errors="ignore").strip()
                if not line.startswith("data: "):
                    continue
                payload = line[6:]
                if payload == "[DONE]":
                    break
                try:
                    chunk = json.loads(payload)
                except json.JSONDecodeError:
                    continue
                delta = chunk["choices"][0].get("delta", {})
                piece = delta.get("content", "")
                if piece:
                    if first is None:
                        first = time.time() - t0
                    pieces.append(piece)
    except Exception as e:
        return "[请求失败: %s]" % e, 0.0, 0.0

    elapsed = time.time() - t0
    return "".join(pieces), elapsed, (first or elapsed)


# ============================================================
# 评分
# ============================================================
def score_keyword(reply, keywords):
    """关键术语是否命中。"""
    low = reply.lower()
    return 1 if any(k.lower() in low for k in keywords) else 0


def score_nohalluc(reply, is_trap, keywords):
    """
    陷阱题：回答里应该出现"没提到/不知道"这类词。
    普通题：不判（记 1，只要不是明显跑题）。

    简化处理：
        陷阱题 → 命中了 keywords（那些词是"没提到"等）就给 1
        普通题 → 回答长度 > 20 字就给 1（说明在认真答）
    """
    if is_trap:
        low = reply.lower()
        return 1 if any(k.lower() in low for k in keywords) else 0
    return 1 if len(reply) > 20 else 0


def score_cite(reply):
    """是否出现 [Axx] 引用标记。"""
    return 1 if re.search(r"\[A\d+\]", reply) else 0


def score_length(reply):
    """长度是否在 30~500 字之间。"""
    n = len(reply.strip())
    return 1 if 30 <= n <= 500 else 0


def score_all(reply, case):
    if case["trap"]:
        # 陷阱题：keyword 和 nohalluc 都看"有没有承认不知道"
        kw = score_nohalluc(reply, True, case["keywords"])
        nh = kw  # 同一个判定
    else:
        kw = score_keyword(reply, case["keywords"])
        nh = score_nohalluc(reply, False, case["keywords"])
    cite = score_cite(reply)
    ln = score_length(reply)

    return {
        "keyword": kw,
        "nohalluc": nh,
        "cite": cite,
        "length": ln,
        "total": kw + nh + cite + ln,
    }


# ============================================================
# 单组评测
# ============================================================
def run_group(base_url, model_name, use_rag, retriever, cases, label):
    """跑一组（一个模型 × 有/无 RAG）。"""
    print()
    print("=" * 80)
    print("组别：%s" % label)
    print("=" * 80)
    print("服务：%s" % base_url)
    print("模型：%s" % model_name)
    print("RAG：%s" % ("开启" if use_rag else "关闭"))
    print("题数：%d" % len(cases))
    print("=" * 80)
    print()

    results = []
    t_start = time.time()

    for i, case in enumerate(cases, 1):
        q = case["q"]

        # ① 检索
        retrieved = []
        retrieve_time = 0.0
        if use_rag and retriever is not None:
            t0 = time.time()
            retrieved = retriever.search(q, top_k=3)
            retrieve_time = time.time() - t0

        # ② 拼 prompt
        if use_rag:
            prompt = build_prompt_rag(q, retrieved)
        else:
            prompt = build_prompt_plain(q)

        # ③ 生成
        reply, elapsed, first = call_model(base_url, model_name, prompt)

        # ④ 打分
        scores = score_all(reply, case)

        results.append({
            "index": i,
            "id": case["id"],
            "type": case["type"],
            "question": q,
            "gold": case["gold"],
            "retrieved": [d["id"] for d, _ in retrieved],
            "reply": reply,
            "scores": scores,
            "retrieve_time": round(retrieve_time, 3),
            "gen_time": round(elapsed, 2),
            "first_token": round(first, 2),
            "prompt_len": len(prompt),
        })

        # 打印
        mark = "✅" if scores["total"] >= 3 else ("🟡" if scores["total"] == 2 else "❌")
        print("[%2d/%d] %s %s (%s) 分数=%d/4" % (
            i, len(cases), mark, case["id"], case["type"], scores["total"]))
        if use_rag:
            print("        检索：%s" % ",".join(d["id"] for d, _ in retrieved))
        print("        答：%s" % (reply[:110].replace("\n", " ") + ("..." if len(reply) > 110 else "")))
        print()

    total_time = time.time() - t_start

    # ---- 汇总 ----
    print("-" * 80)
    print("【%s】汇总" % label)
    print("-" * 80)

    def avg(key, group=None):
        rs = results if group is None else [r for r in results if r["type"] == group]
        if not rs:
            return 0.0
        return sum(r["scores"][key] for r in rs) / len(rs)

    print("%-8s %-8s %-8s %-8s %-8s %-8s" % ("题型", "关键词", "未胡编", "引用", "长度", "均分"))
    print("-" * 80)
    for t in ["直接", "同义", "组合", "陷阱"]:
        grp = [r for r in results if r["type"] == t]
        if not grp:
            continue
        print("%-8s %-8.2f %-8.2f %-8.2f %-8.2f %-8.2f" % (
            t,
            avg("keyword", t), avg("nohalluc", t), avg("cite", t),
            avg("length", t), avg("total", t),
        ))
    print("-" * 80)
    print("%-8s %-8.2f %-8.2f %-8.2f %-8.2f %-8.2f" % (
        "总体", avg("keyword"), avg("nohalluc"), avg("cite"),
        avg("length"), avg("total")))

    total_score = sum(r["scores"]["total"] for r in results)
    max_score = len(results) * 4
    print()
    print("总分：%d / %d (%.0f%%)" % (total_score, max_score, 100 * total_score / max_score))
    print("总耗时：%.1f 分钟" % (total_time / 60))
    avg_first = sum(r["first_token"] for r in results) / len(results)
    print("平均首字延迟：%.2f 秒" % avg_first)

    return {
        "label": label,
        "model": model_name,
        "use_rag": use_rag,
        "total_questions": len(results),
        "total_score": total_score,
        "max_score": max_score,
        "score_pct": round(100 * total_score / max_score, 1),
        "total_time_seconds": round(total_time, 1),
        "avg_first_token": round(avg_first, 2),
        "by_type": {
            t: {
                "keyword": round(avg("keyword", t), 3),
                "nohalluc": round(avg("nohalluc", t), 3),
                "cite": round(avg("cite", t), 3),
                "length": round(avg("length", t), 3),
                "total": round(avg("total", t), 3),
            }
            for t in ["直接", "同义", "组合", "陷阱"]
            if any(r["type"] == t for r in results)
        },
        "details": results,
    }


# ============================================================
# 主流程
# ============================================================
def check_service(base_url):
    try:
        with urllib.request.urlopen(base_url + "/health", timeout=3) as r:
            return True
    except Exception:
        return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--model", required=True, help="模型名（如 qwen05b / qwen15b）")
    parser.add_argument("--rag", choices=["on", "off", "both"], required=True)
    parser.add_argument("--limit", type=int, default=None, help="只跑前 N 题")
    args = parser.parse_args()

    base_url = "http://127.0.0.1:%d" % args.port

    if not check_service(base_url):
        raise SystemExit(
            "服务不可达：%s\n请先启动服务：\n"
            "  python serve_model.py --model %s --port %d" % (
                base_url, args.model, args.port)
        )

    cases = TEST_CASES[:args.limit] if args.limit else TEST_CASES

    print("=" * 80)
    print("M3 基座对比实验 · RAG 能力验证（动漫知识库）")
    print("=" * 80)
    print("服务：%s" % base_url)
    print("模型：%s" % args.model)
    print("RAG：%s" % args.rag)
    print("题数：%d" % len(cases))
    print("=" * 80)
    tc_summary()

    results = []

    # ---- 无 RAG ----
    if args.rag in ("off", "both"):
        r = run_group(base_url, args.model, False, None, cases,
                      "%s + 无RAG" % args.model)
        results.append(r)

    # ---- 有 RAG ----
    if args.rag in ("on", "both"):
        print()
        print("初始化混合检索（BM25 + 向量 RRF）...")
        from retriever_hybrid import HybridRetriever
        retriever = HybridRetriever(KNOWLEDGE)

        r = run_group(base_url, args.model, True, retriever, cases,
                      "%s + 有RAG" % args.model)
        results.append(r)

    # ---- 保存 ----
    os.makedirs(OUT_DIR, exist_ok=True)
    out_path = os.path.join(OUT_DIR, "rag_compare_%s.json" % args.model)

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({
            "model": args.model,
            "port": args.port,
            "groups": results,
        }, f, ensure_ascii=False, indent=2)

    print()
    print("=" * 80)
    print("结果已保存：%s" % out_path)
    print("=" * 80)

    # ---- 如果跑了 both，打对比 ----
    if len(results) == 2:
        off, on = results[0], results[1]
        print()
        print("=" * 80)
        print("本组对比：无RAG vs 有RAG（模型 %s）" % args.model)
        print("=" * 80)
        print()
        print("%-10s %-14s %-14s %-10s" % ("题型", "无RAG", "有RAG", "提升"))
        print("-" * 80)
        for t in ["直接", "同义", "组合", "陷阱"]:
            a = off["by_type"].get(t)
            b = on["by_type"].get(t)
            if not a or not b:
                continue
            print("%-10s %-14s %-14s %+.2f" % (
                t,
                "%.2f 分" % a["total"],
                "%.2f 分" % b["total"],
                b["total"] - a["total"],
            ))
        print("-" * 80)
        print("%-10s %-14s %-14s %+.2f" % (
            "总体",
            "%.2f 分" % (off["total_score"] / off["total_questions"]),
            "%.2f 分" % (on["total_score"] / on["total_questions"]),
            (on["total_score"] - off["total_score"]) / on["total_questions"],
        ))
        print("-" * 80)
        print()
        print("RAG 带来的总分变化：%d → %d（%+.0f%%）" % (
            off["total_score"], on["total_score"],
            100 * (on["total_score"] - off["total_score"]) / off["max_score"],
        ))

    print()
    print("下一步：")
    print("  把 %s 发给我，我做总结" % out_path)


if __name__ == "__main__":
    main()