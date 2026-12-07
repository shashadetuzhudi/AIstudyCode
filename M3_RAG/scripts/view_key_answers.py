import json
import os

BASE = r"F:\DeepSeekProject\2026-11-27-本地AI训练入门\M3_RAG\结果"

# 只看几道关键题
TARGET_IDS = ["AD1", "AD4", "AS1", "AT1", "AT2"]

for fname, label in [("rag_compare_qwen05b.json", "0.5B"),
                     ("rag_compare_qwen15b.json", "1.5B")]:
    p = os.path.join(BASE, fname)
    d = json.load(open(p, encoding="utf-8"))
    print("#" * 80)
    print("# %s" % label)
    print("#" * 80)

    for g in d["groups"]:
        tag = "有RAG" if g["use_rag"] else "无RAG"
        print()
        print("=" * 80)
        print("【%s + %s】" % (label, tag))
        print("=" * 80)
        for r in g["details"]:
            if r["id"] not in TARGET_IDS:
                continue
            print()
            print("[%s][%s] %s" % (r["id"], r["type"], r["question"]))
            if g["use_rag"]:
                print("  检索到: %s" % ",".join(r["retrieved"]))
            print("  分数: %d/4   (kw=%d nohalluc=%d cite=%d len=%d)" % (
                r["scores"]["total"], r["scores"]["keyword"],
                r["scores"]["nohalluc"], r["scores"]["cite"], r["scores"]["length"]))
            print("  答：%s" % r["reply"][:280].replace("\n", " "))
        print()