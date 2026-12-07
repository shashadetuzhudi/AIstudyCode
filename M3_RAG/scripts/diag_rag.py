"""
diag_rag.py —— 诊断：为什么 RAG 检索对了但回答不对

【怀疑】
    prompt 太长（1400 字），0.5B 模型的注意力被冲散，
    看不到中间的参考资料。

【怎么验证】
    做长度对比实验：
        ① 不用 RAG（对照组，prompt ~20 字）
        ② 只用 1 篇资料（prompt ~400 字）
        ③ 用 3 篇资料（prompt ~1400 字）

    如果 ② 明显好于 ③，说明是"prompt 太长"导致的。

【另一个怀疑】
    傲娇风格的训练数据让模型"过度关注语气"，
    导致长 prompt 里的实质内容被忽略。

    验证方法：用 --no-system 跑一次，看内容有没有改善。
"""

import argparse
import json
import os
import sys
import urllib.request

from retriever_hybrid import HybridRetriever
from rag_pipeline import (
    KNOWLEDGE, SYSTEM_PROMPT, BASE_URL, MODEL_NAME,
    build_rag_prompt, call_model, answer,
)

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


# 用基线测试里答错的那几个概念
QUESTIONS = [
    ("什么是原型链污染", "K01", ["__proto__", "原型", "Object"]),
    ("什么是Log4j漏洞", "K02", ["JNDI", "LDAP"]),
    ("什么是子域名接管", "K04", ["CNAME", "接管"]),
]


def check_keywords(reply, keywords):
    return any(k.lower() in reply.lower() for k in keywords)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-system", action="store_true",
                        help="不传 system，验证是不是风格干扰")
    args = parser.parse_args()

    print("=" * 78)
    print("RAG 诊断实验")
    print("=" * 78)
    print("system：%s" % ("不传" if args.no_system else "传"))
    print()

    r = HybridRetriever(KNOWLEDGE)

    for q, gold, keywords in QUESTIONS:
        print("=" * 78)
        print("问题：%s" % q)
        print("期望资料：%s | 关键词：%s" % (gold, ", ".join(keywords)))
        print("=" * 78)
        print()

        # 检索
        retrieved = r.search(q, top_k=3)
        print("检索结果：")
        for i, (d, s) in enumerate(retrieved, 1):
            mark = "✅" if d["id"] == gold else "  "
            print("  %s %d. %s (%s) score=%.4f" % (mark, i, d["id"], d["title"][:24], s))
        print()

        # ---- 实验组 ----
        experiments = [
            ("① 无 RAG", q),
            ("② 只用 1 篇资料", build_rag_prompt(q, retrieved[:1])),
            ("③ 用 3 篇资料", build_rag_prompt(q, retrieved[:3])),
        ]

        for name, prompt in experiments:
            reply, elapsed, first = call_model(prompt, use_system=not args.no_system)
            hit = check_keywords(reply, keywords)
            mark = "✅" if hit else "❌"
            print("%s [%s] prompt %d 字" % (mark, name, len(prompt)))
            print("    答：%s" % reply[:150])
            print("    [%.2f 秒]" % elapsed)
            print()

        print("-" * 78)
        print()


if __name__ == "__main__":
    main()