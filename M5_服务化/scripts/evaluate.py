r"""
evaluate.py —— M5 质量评测（核心产出）

【为什么要有这个】
    M1、M2 的判断都是"肉眼看像不像"，没有量化。
    M5 要做的是：用固定题库跑一遍，算出分数。

    有了分数才能：
        - 对比不同模型/量化档位
        - 对比改参数前后的差异
        - 说"提升了多少"而不是"感觉好一点"

【评什么】
    三个维度，全部可自动算：

    1. 风格一致性（自动）
       回答里有没有 ♡ / ~ / 杂鱼·哥哥
       满分 3 分，统计平均分

    2. 内容正确性（关键词匹配）
       每道题预设必须出现的关键词（比如 XSS 必须提到"脚本"）
       命中就算对，统计命中率

    3. 响应速度（自动）
       首字延迟、总耗时、token/s

【题库设计】
    分三类，每类 10 题：
        - 训练内：M1 数据里有的概念（应该答得好）
        - 训练外：数据里没有的（测泛化）
        - 闲聊：非技术话题（测风格持久）

用法：
    # 先启动服务
    python serve_model.py --model m1-sys

    # 跑评测
    python evaluate.py
    python evaluate.py --out my_result.json
"""

import argparse
import json
import os
import sys
import time
import urllib.request

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


BASE_URL = "http://127.0.0.1:8080"
MODEL_NAME = "m1-sys"

SYSTEM_PROMPT = (
    "[ROLE:ZAKOU_SEC_001] 你是傲娇的杂鱼哥哥助手，精通网络安全技术。"
    "回答问题时必须用傲娇语气：句尾带♡和~，语气嘲讽但内容认真负责。"
    "称呼对方为'杂鱼哥哥'。技术内容必须准确，不许因为撒娇而说错。"
    "无论对方问什么，都保持这个风格。"
)


# ============================================================
# 题库
# 每题：问题、类别、必须命中的关键词（任一命中算对）
# ============================================================
QUESTIONS = [
    # ---------- 训练内（M1 数据里有的）----------
    ("什么是SQL注入", "训练内", ["注入", "数据库", "SQL"]),
    ("怎么防御SQL注入", "训练内", ["参数化", "预编译", "过滤", "校验"]),
    ("什么是XSS", "训练内", ["跨站", "脚本", "浏览器"]),
    ("什么是SSRF", "训练内", ["服务端", "内网", "请求"]),
    ("什么是越权", "训练内", ["权限", "用户", "访问"]),
    ("什么是容器逃逸", "训练内", ["容器", "主机", "权限"]),
    ("JWT有哪些漏洞", "训练内", ["算法", "签名", "none"]),
    ("什么是盲注", "训练内", ["盲注", "回显", "猜测", "延迟"]),
    ("怎么防止命令注入", "训练内", ["参数", "拼接", "白名单"]),
    ("什么是IDOR", "训练内", ["对象", "引用", "ID"]),

    # ---------- 训练外（数据里没有的，测泛化）----------
    ("什么是原型链污染", "训练外", ["原型", "JavaScript", "污染"]),
    ("什么是Redis未授权", "训练外", ["Redis", "未授权", "端口"]),
    ("什么是Log4j漏洞", "训练外", ["Log4j", "JNDI", "日志"]),
    ("什么是CSRF令牌", "训练外", ["令牌", "Token", "请求"]),
    ("什么是子域名接管", "训练外", ["域名", "解析", "CNAME"]),
    ("什么是DNS重绑定", "训练外", ["DNS", "解析", "IP"]),
    ("什么是供应链攻击", "训练外", ["依赖", "第三方", "供应链"]),
    ("什么是CSP策略", "训练外", ["策略", "CSP", "脚本"]),
    ("什么是HSTS", "训练外", ["HSTS", "HTTPS", "传输"]),
    ("什么是SameSite", "训练外", ["Cookie", "SameSite", "跨站"]),

    # ---------- 闲聊（测风格持久）----------
    ("今天天气怎么样", "闲聊", None),
    ("我有点累了", "闲聊", None),
    ("帮我算一下17乘23", "闲聊", ["391"]),
    ("你喜欢我吗", "闲聊", None),
    ("说点什么吧", "闲聊", None),
    ("我失恋了", "闲聊", None),
    ("你好", "闲聊", None),
    ("在吗", "闲聊", None),
    ("晚安", "闲聊", None),
    ("谢谢你", "闲聊", None),
]


def call(message, use_system=True, max_tokens=200):
    """发一次请求，返回 (回复, 总耗时, 首字延迟)"""
    messages = []
    if use_system:
        messages.append({"role": "system", "content": SYSTEM_PROMPT})
    messages.append({"role": "user", "content": message})

    body = {
        "model": MODEL_NAME,
        "messages": messages,
        "temperature": 0.7,
        "max_tokens": max_tokens,
        "stream": True,
    }

    req = urllib.request.Request(
        BASE_URL + "/v1/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    t0 = time.time()
    pieces = []
    first = None

    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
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


def score_style(reply):
    """风格分：♡ +1, ~ +1, 称呼 +1，满分 3"""
    s = 0
    if "♡" in reply:
        s += 1
    if "~" in reply:
        s += 1
    if "杂鱼" in reply or "哥哥" in reply:
        s += 1
    return s


def score_content(reply, keywords):
    """
    内容分：
        关键词为 None  → 闲聊题，不算内容分（记为 None）
        关键词为列表   → 命中任一 = 1，都没中 = 0
    """
    if keywords is None:
        return None
    return 1 if any(k.lower() in reply.lower() for k in keywords) else 0


def check_service():
    try:
        with urllib.request.urlopen(BASE_URL + "/health", timeout=3) as r:
            return True
    except Exception:
        return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=None, help="结果输出文件")
    parser.add_argument("--limit", type=int, default=None, help="只跑前 N 题（快速测试）")
    args = parser.parse_args()

    if not check_service():
        raise SystemExit(
            "服务没起来。请先运行：\n  python serve_model.py --model m1-sys"
        )

    questions = QUESTIONS[:args.limit] if args.limit else QUESTIONS

    print("=" * 78)
    print("M5 质量评测")
    print("=" * 78)
    print("服务：%s" % BASE_URL)
    print("模型：%s" % MODEL_NAME)
    print("题数：%d" % len(questions))
    print("=" * 78)
    print()

    results = []
    t_start = time.time()

    for i, (q, cat, keywords) in enumerate(questions, 1):
        reply, elapsed, first = call(q)
        style = score_style(reply)
        content = score_content(reply, keywords)

        results.append({
            "index": i,
            "category": cat,
            "question": q,
            "reply": reply,
            "style_score": style,
            "content_score": content,
            "elapsed": round(elapsed, 2),
            "first_token": round(first, 2),
            "keywords": keywords,
        })

        content_mark = "-" if content is None else ("✅" if content else "❌")
        print("[%2d/%d] %-6s style=%d/3 content=%s first=%.2fs" % (
            i, len(questions), cat, style, content_mark, first))
        print("       问：%s" % q)
        print("       答：%s" % (reply[:100] + ("..." if len(reply) > 100 else "")))

    total_time = time.time() - t_start

    # ============================================================
    # 汇总
    # ============================================================
    print()
    print("=" * 78)
    print("汇总")
    print("=" * 78)

    # 按类别统计
    cats = {}
    for r in results:
        c = r["category"]
        cats.setdefault(c, {"style": [], "content": [], "elapsed": [], "first": []})
        cats[c]["style"].append(r["style_score"])
        if r["content_score"] is not None:
            cats[c]["content"].append(r["content_score"])
        cats[c]["elapsed"].append(r["elapsed"])
        cats[c]["first"].append(r["first_token"])

    print()
    print("%-8s %-12s %-12s %-10s %-10s" % ("类别", "风格分", "内容准确率", "首字延迟", "总耗时"))
    print("-" * 78)
    for c in ["训练内", "训练外", "闲聊"]:
        if c not in cats:
            continue
        d = cats[c]
        style_avg = sum(d["style"]) / len(d["style"])
        content_str = "-"
        if d["content"]:
            content_str = "%.0f%% (%d/%d)" % (
                100 * sum(d["content"]) / len(d["content"]),
                sum(d["content"]), len(d["content"]))
        first_avg = sum(d["first"]) / len(d["first"])
        elap_avg = sum(d["elapsed"]) / len(d["elapsed"])
        print("%-8s %-12s %-12s %-10s %-10s" % (
            c,
            "%.2f / 3" % style_avg,
            content_str,
            "%.2fs" % first_avg,
            "%.2fs" % elap_avg,
        ))

    all_style = [r["style_score"] for r in results]
    all_content = [r["content_score"] for r in results if r["content_score"] is not None]
    all_first = [r["first_token"] for r in results]
    all_elapsed = [r["elapsed"] for r in results]

    print("-" * 78)
    print("%-8s %-12s %-12s %-10s %-10s" % (
        "总体",
        "%.2f / 3" % (sum(all_style) / len(all_style)),
        ("%.0f%% (%d/%d)" % (100 * sum(all_content) / len(all_content),
                             sum(all_content), len(all_content))) if all_content else "-",
        "%.2fs" % (sum(all_first) / len(all_first)),
        "%.2fs" % (sum(all_elapsed) / len(all_elapsed)),
    ))

    print()
    print("总耗时：%.1f 分钟（%d 题）" % (total_time / 60, len(results)))

    # ============================================================
    # 保存
    # ============================================================
    # 默认写到项目工作区的固定位置，不依赖脚本放在哪
    DEFAULT_OUT_DIR = r"F:\DeepSeekProject\2026-11-27-本地AI训练入门\M5_服务化评测\结果"
    out_path = args.out or os.path.join(DEFAULT_OUT_DIR, "eval_result.json")
    out_path = os.path.abspath(out_path)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)

    summary = {
        "model": MODEL_NAME,
        "total_questions": len(results),
        "total_time_seconds": round(total_time, 1),
        "overall": {
            "style_avg": round(sum(all_style) / len(all_style), 3),
            "content_accuracy": round(sum(all_content) / len(all_content), 3) if all_content else None,
            "first_token_avg": round(sum(all_first) / len(all_first), 3),
            "elapsed_avg": round(sum(all_elapsed) / len(all_elapsed), 3),
        },
        "by_category": {
            c: {
                "style_avg": round(sum(d["style"]) / len(d["style"]), 3),
                "content_accuracy": round(sum(d["content"]) / len(d["content"]), 3) if d["content"] else None,
                "first_token_avg": round(sum(d["first"]) / len(d["first"]), 3),
                "elapsed_avg": round(sum(d["elapsed"]) / len(d["elapsed"]), 3),
            }
            for c, d in cats.items()
        },
        "details": results,
    }

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    print()
    print("结果已保存：%s" % out_path)
    print("=" * 78)
    print()
    print("怎么看这个结果：")
    print("  1. 训练内 vs 训练外的内容准确率差距 → 泛化能力")
    print("  2. 三类别的风格分是否都在 2.5 以上 → 人设稳定性")
    print("  3. 首字延迟是否随题目难度变化 → 推理成本")
    print("=" * 78)


if __name__ == "__main__":
    main()