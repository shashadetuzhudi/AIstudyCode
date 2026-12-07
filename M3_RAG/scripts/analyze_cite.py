import json
import os
import re

BASE = r"F:\DeepSeekProject\2026-11-27-本地AI训练入门\M3_RAG\结果"

print("=" * 80)
print("引用标记统计（cite 指标）")
print("=" * 80)
print()

for fname, label in [("rag_compare_qwen05b.json", "0.5B"),
                     ("rag_compare_qwen15b.json", "1.5B")]:
    d = json.load(open(os.path.join(BASE, fname), encoding="utf-8"))
    for g in d["groups"]:
        tag = "有RAG" if g["use_rag"] else "无RAG"
        cited = [r for r in g["details"] if r["scores"]["cite"] == 1]
        print("%s + %-6s  cite=%d/%d" % (label, tag, len(cited), len(g["details"])))
        for r in cited:
            m = re.findall(r"\[A\d+\]", r["reply"])
            print("    %s: %s" % (r["id"], ", ".join(m[:4])))
    print()

print()
print("=" * 80)
print("长度分布（有RAG 组）")
print("=" * 80)
print()
for fname, label in [("rag_compare_qwen05b.json", "0.5B"),
                     ("rag_compare_qwen15b.json", "1.5B")]:
    d = json.load(open(os.path.join(BASE, fname), encoding="utf-8"))
    for g in d["groups"]:
        if not g["use_rag"]:
            continue
        lens = [len(r["reply"].strip()) for r in g["details"]]
        short = sum(1 for x in lens if x < 30)
        normal = sum(1 for x in lens if 30 <= x <= 500)
        long_ = sum(1 for x in lens if x > 500)
        print("%s 有RAG: 平均 %d 字 | <30字 %d题 | 正常 %d题 | >500字 %d题" % (
            label, sum(lens)//len(lens), short, normal, long_))
        print("  最短 %d 字，最长 %d 字" % (min(lens), max(lens)))
    print()

print()
print("=" * 80)
print("陷阱题完整回答对比")
print("=" * 80)
for fname, label in [("rag_compare_qwen05b.json", "0.5B"),
                     ("rag_compare_qwen15b.json", "1.5B")]:
    d = json.load(open(os.path.join(BASE, fname), encoding="utf-8"))
    for g in d["groups"]:
        tag = "有RAG" if g["use_rag"] else "无RAG"
        print()
        print("--- %s + %s ---" % (label, tag))
        for r in g["details"]:
            if r["type"] != "陷阱":
                continue
            print("  [%s] %s" % (r["id"], r["question"]))
            print("      答：%s" % r["reply"][:200].replace("\n", " "))