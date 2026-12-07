import json
import os

BASE = r"F:\DeepSeekProject\2026-11-27-本地AI训练入门\M3_RAG\结果"

for fname, label in [("rag_compare_qwen05b.json", "0.5B"),
                     ("rag_compare_qwen15b.json", "1.5B")]:
    p = os.path.join(BASE, fname)
    d = json.load(open(p, encoding="utf-8"))
    print("=" * 78)
    print("%s · %s" % (label, d["model"]))
    print("=" * 78)
    for g in d["groups"]:
        print()
        print("[%s]  RAG=%s" % (g["label"], "开" if g["use_rag"] else "关"))
        print("  总分：%d / %d  (%.0f%%)" % (g["total_score"], g["max_score"], g["score_pct"]))
        print("  耗时：%.1f 分钟   平均首字：%.2f 秒" % (
            g["total_time_seconds"] / 60, g["avg_first_token"]))
        print("  分项：")
        print("    %-6s %-8s %-8s %-8s %-8s %-8s" % ("题型", "keyword", "nohalluc", "cite", "length", "total"))
        for t, v in g["by_type"].items():
            print("    %-6s %-8.2f %-8.2f %-8.2f %-8.2f %-8.2f" % (
                t, v["keyword"], v["nohalluc"], v["cite"], v["length"], v["total"]))
    print()