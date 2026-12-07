r"""
make_excel_15b_vs_7b.py —— 生成 1.5B vs 7B 横向对比 Excel

列结构（按用户要求）：
    题目 | 1.5B无RAG | 1.5B有RAG | 7B无RAG | 7B有RAG | 资料原文

三个 Sheet：
    逐题对比  —— 20 题，四组回答并排
    汇总      —— 分数统计 + 三模型能力曲线
    引用明细  —— [Axx] 出现位置
"""

import json
import os
import re

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from test_cases_anime import TEST_CASES
from retriever_bm25 import load_and_split

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)
RESULT_DIR = os.path.join(BASE, "结果")
KNOWLEDGE = os.path.join(BASE, "data", "anime_knowledge.md")
OUT_PATH = os.path.join(RESULT_DIR, "M3_1.5B_vs_7B对比.xlsx")

# 只取 1.5B 和 7B
FILES = [
    ("rag_compare_qwen15b.json", "qwen15b"),
    ("rag_compare_qwen70b.json", "qwen7b"),
]
# 0.5B 数据用于曲线图
FILE_05B = ("rag_compare_qwen05b.json", "qwen05b")


# ============================================================
HEADER_FILL = PatternFill("solid", fgColor="2F5597")
HEADER_FONT = Font(color="FFFFFF", bold=True, size=10)
SUB_FILL = PatternFill("solid", fgColor="D9E2F3")
C15 = PatternFill("solid", fgColor="FFF2CC")      # 1.5B 浅黄
C15B = PatternFill("solid", fgColor="FFE699")     # 1.5B有RAG 深黄
C7 = PatternFill("solid", fgColor="D9EAD3")       # 7B 浅绿
C7B = PatternFill("solid", fgColor="B6D7A8")      # 7B有RAG 深绿
DOC_FILL = PatternFill("solid", fgColor="F2F2F2")
THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
WRAP = Alignment(wrap_text=True, vertical="top")
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)

GROUP_FILL = {
    "qwen15b_norag": C15,
    "qwen15b_rag": C15B,
    "qwen7b_norag": C7,
    "qwen7b_rag": C7B,
}


def score_color(v):
    if v >= 4:
        return "C6EFCE"
    if v == 3:
        return "E2EFDA"
    if v == 2:
        return "FFEB9C"
    if v == 1:
        return "FCE4D6"
    return "FFC7CE"


def load_results():
    out = {}
    for fname, key in FILES:
        p = os.path.join(RESULT_DIR, fname)
        if not os.path.exists(p):
            raise SystemExit("找不到：%s" % p)
        d = json.load(open(p, encoding="utf-8"))
        for g in d["groups"]:
            k = "%s_%s" % (key, "rag" if g["use_rag"] else "norag")
            for r in g["details"]:
                out.setdefault(r["id"], {})[k] = r
    return out


def load_all_for_curve():
    """加载三个模型的数据，用于能力曲线。"""
    curve = {}
    for fname, key, label in [
        ("rag_compare_qwen05b.json", "0.5B", "0.5B"),
        ("rag_compare_qwen15b.json", "1.5B", "1.5B"),
        ("rag_compare_qwen70b.json", "7B", "7B"),
    ]:
        p = os.path.join(RESULT_DIR, fname)
        if not os.path.exists(p):
            continue
        d = json.load(open(p, encoding="utf-8"))
        entry = {}
        for g in d["groups"]:
            tag = "rag" if g["use_rag"] else "norag"
            entry[tag] = {
                "score": g["total_score"],
                "pct": g["score_pct"],
                "first": g["avg_first_token"],
                "time": g["total_time_seconds"],
            }
        curve[label] = entry
    return curve


def load_docs():
    return {d["id"]: d for d in load_and_split(KNOWLEDGE)}


# ============================================================
def build_detail_sheet(wb, results, docs):
    ws = wb.active
    ws.title = "逐题对比"

    headers = [
        ("序号", 6),
        ("题型", 8),
        ("问题", 36),
        ("应来自", 9),
        ("检索到", 12),
        ("1.5B 无RAG 回答", 48),
        ("分", 5),
        ("1.5B 有RAG 回答", 48),
        ("分", 5),
        ("7B 无RAG 回答", 48),
        ("分", 5),
        ("7B 有RAG 回答", 48),
        ("分", 5),
        ("资料原文", 60),
    ]

    # 第1行：分组
    ws.cell(row=1, column=1, value="题目信息")
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=5)
    for title, c1, c2, fill in [
        ("1.5B + 无RAG", 6, 7, C15),
        ("1.5B + 有RAG", 8, 9, C15B),
        ("7B + 无RAG", 10, 11, C7),
        ("7B + 有RAG", 12, 13, C7B),
    ]:
        cell = ws.cell(row=1, column=c1, value=title)
        ws.merge_cells(start_row=1, start_column=c1, end_row=1, end_column=c2)

    ws.cell(row=1, column=14, value="参考资料")
    for c in range(1, 15):
        cell = ws.cell(row=1, column=c)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = CENTER
        cell.border = BORDER

    # 第2行：列名
    for i, (h, _) in enumerate(headers, 1):
        if i == 14:
            continue
        cell = ws.cell(row=2, column=i, value=h)
        cell.fill = SUB_FILL
        cell.font = Font(bold=True, size=9)
        cell.alignment = CENTER
        cell.border = BORDER
    c14 = ws.cell(row=2, column=14)
    c14.fill = SUB_FILL
    c14.border = BORDER
    ws.merge_cells(start_row=1, start_column=14, end_row=2, end_column=14)

    for i, (_, w) in enumerate(headers, 1):
        ws.column_dimensions[get_column_letter(i)].width = w

    # 数据
    row = 3
    for idx, case in enumerate(TEST_CASES, 1):
        qid = case["id"]
        r = results.get(qid, {})

        ws.cell(row=row, column=1, value=idx)
        ws.cell(row=row, column=2, value=case["type"])
        ws.cell(row=row, column=3, value=case["q"])
        ws.cell(row=row, column=4, value=",".join(case["gold"]) or "（无·应说不知道）")

        retrieved = ""
        for k in ["qwen15b_rag", "qwen7b_rag"]:
            if k in r and r[k].get("retrieved"):
                retrieved = ",".join(r[k]["retrieved"])
                break
        ws.cell(row=row, column=5, value=retrieved)

        for col_base, key in [(6, "qwen15b_norag"), (8, "qwen15b_rag"),
                              (10, "qwen7b_norag"), (12, "qwen7b_rag")]:
            if key in r:
                reply = r[key]["reply"]
                score = r[key]["scores"]["total"]
                ws.cell(row=row, column=col_base, value=reply)
                sc = ws.cell(row=row, column=col_base + 1, value=score)
                sc.fill = PatternFill("solid", fgColor=score_color(score))
            else:
                ws.cell(row=row, column=col_base, value="（无数据）")
                ws.cell(row=row, column=col_base + 1, value="-")

        if case["gold"]:
            parts = []
            for gid in case["gold"]:
                if gid in docs:
                    d = docs[gid]
                    parts.append("[%s] %s\n%s" % (gid, d["title"], d["content"][:600]))
            doc_text = "\n\n".join(parts)
        else:
            doc_text = "（知识库中无此内容 —— 陷阱题）"
        ws.cell(row=row, column=14, value=doc_text)

        for c in range(1, 15):
            cell = ws.cell(row=row, column=c)
            cell.border = BORDER
            cell.alignment = CENTER if c in (1, 2, 4, 7, 9, 11, 13) else WRAP

        for col_base, key in [(6, "qwen15b_norag"), (8, "qwen15b_rag"),
                              (10, "qwen7b_norag"), (12, "qwen7b_rag")]:
            ws.cell(row=row, column=col_base).fill = GROUP_FILL[key]
        ws.cell(row=row, column=14).fill = DOC_FILL

        max_len = max((len(r[k]["reply"]) if k in r else 0) for k in r) if r else 0
        ws.row_dimensions[row].height = min(max(60, max_len // 40 * 15), 300)

        row += 1

    ws.freeze_panes = "D3"
    ws.auto_filter.ref = "A2:N%d" % (row - 1)


# ============================================================
def build_summary_sheet(wb, results, curve):
    ws = wb.create_sheet("汇总")

    ws["A1"] = "M3 RAG 实验 · 1.5B vs 7B 汇总"
    ws["A1"].font = Font(bold=True, size=14)
    ws.merge_cells("A1:G1")

    ws["A2"] = "语料：20 条动漫知识 | 题库：20 题 | 检索：hybrid Top-3（两组相同）| 不传 system"
    ws["A2"].font = Font(size=9, color="666666")
    ws.merge_cells("A2:G2")

    # ---- 总分 ----
    ws["A4"] = "一、总分对比"
    ws["A4"].font = Font(bold=True, size=12)

    head = ["组别", "总分", "满分", "百分比", "耗时(分)", "首字延迟(s)", "题数"]
    for i, h in enumerate(head, 1):
        c = ws.cell(row=5, column=i, value=h)
        c.fill = HEADER_FILL
        c.font = HEADER_FONT
        c.alignment = CENTER
        c.border = BORDER

    groups_meta = [
        ("1.5B 无RAG", "qwen15b_norag"),
        ("1.5B 有RAG", "qwen15b_rag"),
        ("7B 无RAG", "qwen7b_norag"),
        ("7B 有RAG", "qwen7b_rag"),
    ]

    r = 6
    for label, key in groups_meta:
        items = [v[key] for v in results.values() if key in v]
        if not items:
            continue
        total = sum(x["scores"]["total"] for x in items)
        maxs = len(items) * 4
        gen = sum(x["gen_time"] for x in items)
        ft = sum(x["first_token"] for x in items) / len(items)

        ws.cell(row=r, column=1, value=label).fill = GROUP_FILL[key]
        ws.cell(row=r, column=2, value=total)
        ws.cell(row=r, column=3, value=maxs)
        ws.cell(row=r, column=4, value="%.0f%%" % (100 * total / maxs))
        ws.cell(row=r, column=5, value=round(gen / 60, 1))
        ws.cell(row=r, column=6, value=round(ft, 2))
        ws.cell(row=r, column=7, value=len(items))
        for c in range(1, 8):
            ws.cell(row=r, column=c).border = BORDER
            ws.cell(row=r, column=c).alignment = CENTER
        r += 1

    # ---- 分项 ----
    r += 2
    ws.cell(row=r, column=1, value="二、分项得分（每题平均，满分 4）").font = Font(bold=True, size=12)
    r += 1

    head2 = ["组别", "题型", "keyword", "nohalluc", "cite", "length", "total"]
    for i, h in enumerate(head2, 1):
        c = ws.cell(row=r, column=i, value=h)
        c.fill = HEADER_FILL
        c.font = HEADER_FONT
        c.alignment = CENTER
        c.border = BORDER
    r += 1

    for label, key in groups_meta:
        items = [v[key] for v in results.values() if key in v]
        if not items:
            continue
        for t in ["直接", "同义", "组合", "陷阱"]:
            sub = [x for x in items if x["type"] == t]
            if not sub:
                continue
            vals = {k: sum(x["scores"][k] for x in sub) / len(sub)
                    for k in ["keyword", "nohalluc", "cite", "length", "total"]}
            ws.cell(row=r, column=1, value=label).fill = GROUP_FILL[key]
            ws.cell(row=r, column=2, value=t)
            for i, k in enumerate(["keyword", "nohalluc", "cite", "length", "total"], 3):
                cell = ws.cell(row=r, column=i, value=round(vals[k], 2))
                if k == "total":
                    cell.font = Font(bold=True)
            for c in range(1, 8):
                ws.cell(row=r, column=c).border = BORDER
                ws.cell(row=r, column=c).alignment = CENTER
            r += 1

    # ---- 三模型曲线 ----
    r += 2
    ws.cell(row=r, column=1, value="三、三个模型的能力曲线（含 0.5B 参考）").font = Font(bold=True, size=12)
    r += 1

    head3 = ["模型", "无RAG", "有RAG", "RAG增益", "首字(无RAG)", "首字(有RAG)"]
    for i, h in enumerate(head3, 1):
        c = ws.cell(row=r, column=i, value=h)
        c.fill = HEADER_FILL
        c.font = HEADER_FONT
        c.alignment = CENTER
        c.border = BORDER
    r += 1

    for label in ["0.5B", "1.5B", "7B"]:
        if label not in curve:
            continue
        e = curve[label]
        norag = e.get("norag", {})
        rag = e.get("rag", {})
        gain = rag.get("score", 0) - norag.get("score", 0)
        ws.cell(row=r, column=1, value=label).font = Font(bold=True)
        ws.cell(row=r, column=2, value="%d%%" % norag.get("pct", 0))
        ws.cell(row=r, column=3, value="%d%%" % rag.get("pct", 0))
        gc = ws.cell(row=r, column=4, value="%+d 分" % gain)
        if gain > 0:
            gc.fill = PatternFill("solid", fgColor="C6EFCE")
        elif gain < 0:
            gc.fill = PatternFill("solid", fgColor="FFC7CE")
        ws.cell(row=r, column=5, value=round(norag.get("first", 0), 2))
        ws.cell(row=r, column=6, value=round(rag.get("first", 0), 2))
        for c in range(1, 7):
            ws.cell(row=r, column=c).border = BORDER
            ws.cell(row=r, column=c).alignment = CENTER
        r += 1

    # ---- 关键结论 ----
    r += 2
    ws.cell(row=r, column=1, value="四、关键结论").font = Font(bold=True, size=12)
    r += 1

    conclusions = [
        ("1.5B + RAG", "45%，与无RAG基本持平（46%）——RAG 没有带来增益"),
        ("7B + RAG", "89%，比无RAG（54%）提升 35 分 —— RAG 真正生效"),
        ("cite 指标", "1.5B: 0.10  |  7B: 0.75  |  差距 +0.65（最硬的证据）"),
        ("nohalluc 指标", "7B 是 1.00 —— 一题都没胡编"),
        ("能力分界线", "RAG 的门槛在 1.5B 和 7B 之间"),
        ("速度代价", "7B+RAG 首字延迟 16.21 秒（1.5B 只有 3.44 秒）"),
        ("最关键的一题", "AT1 陷阱题：7B 说『资料里没提到』，无RAG时编出 Fender Stratocaster"),
    ]
    for k, v in conclusions:
        ws.cell(row=r, column=1, value=k).font = Font(bold=True)
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
        ws.cell(row=r, column=3, value=v)
        ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=7)
        ws.cell(row=r, column=3).alignment = WRAP
        r += 1

    for col, w in [("A", 20), ("B", 10), ("C", 12), ("D", 12),
                   ("E", 14), ("F", 14), ("G", 60)]:
        ws.column_dimensions[col].width = w


# ============================================================
def build_cite_sheet(wb, results):
    ws = wb.create_sheet("引用明细")

    ws["A1"] = "引用标记明细（[Axx] 出现位置）"
    ws["A1"].font = Font(bold=True, size=13)
    ws.merge_cells("A1:F1")

    ws["A2"] = "prompt 要求『用 [编号] 标注引用』。7B 大量做到，1.5B 几乎做不到 —— 这是『真的读了资料』的铁证"
    ws["A2"].font = Font(size=9, color="666666")
    ws.merge_cells("A2:F2")

    head = ["组别", "题号", "题型", "问题", "出现的引用", "分数"]
    for i, h in enumerate(head, 1):
        c = ws.cell(row=4, column=i, value=h)
        c.fill = HEADER_FILL
        c.font = HEADER_FONT
        c.alignment = CENTER
        c.border = BORDER

    r = 5
    counts = {}
    for label, key in [("1.5B 无RAG", "qwen15b_norag"), ("1.5B 有RAG", "qwen15b_rag"),
                       ("7B 无RAG", "qwen7b_norag"), ("7B 有RAG", "qwen7b_rag")]:
        n = 0
        for qid in [c["id"] for c in TEST_CASES]:
            grp = results.get(qid, {})
            if key not in grp:
                continue
            reply = grp[key]["reply"]
            cites = re.findall(r"\[A\d+\]", reply)
            # 排除模型自己瞎写的 [编号]
            cites = [x for x in cites if re.match(r"\[A\d{2}\]", x)]
            if not cites:
                continue
            n += 1
            ws.cell(row=r, column=1, value=label).fill = GROUP_FILL[key]
            ws.cell(row=r, column=2, value=qid)
            ws.cell(row=r, column=3, value=grp[key]["type"])
            ws.cell(row=r, column=4, value=grp[key]["question"])
            ws.cell(row=r, column=5, value=", ".join(sorted(set(cites))))
            ws.cell(row=r, column=6, value=grp[key]["scores"]["total"])
            for c in range(1, 7):
                ws.cell(row=r, column=c).border = BORDER
                ws.cell(row=r, column=c).alignment = WRAP if c == 4 else CENTER
            r += 1
        counts[label] = n

    r += 1
    ws.cell(row=r, column=1, value="统计").font = Font(bold=True)
    r += 1
    for label in ["1.5B 无RAG", "1.5B 有RAG", "7B 无RAG", "7B 有RAG"]:
        ws.cell(row=r, column=1, value=label)
        ws.cell(row=r, column=2, value="%d / 20 题" % counts.get(label, 0))
        r += 1

    for col, w in [("A", 16), ("B", 8), ("C", 8), ("D", 52), ("E", 20), ("F", 8)]:
        ws.column_dimensions[col].width = w


# ============================================================
def main():
    print("读取数据...")
    results = load_results()
    docs = load_docs()
    curve = load_all_for_curve()
    print("  题目：%d" % len(results))
    print("  模型曲线：%s" % ", ".join(curve.keys()))

    wb = Workbook()
    print("生成 Sheet1...")
    build_detail_sheet(wb, results, docs)
    print("生成 Sheet2...")
    build_summary_sheet(wb, results, curve)
    print("生成 Sheet3...")
    build_cite_sheet(wb, results)

    wb.save(OUT_PATH)

    print()
    print("=" * 60)
    print("✅ 完成：%s" % OUT_PATH)
    print("   大小：%.1f KB" % (os.path.getsize(OUT_PATH) / 1024))
    print("=" * 60)
    print()
    print("Sheet1 逐题对比：20 题 × 1.5B/7B 四组 + 资料原文")
    print("Sheet2 汇总：总分 + 分项 + 三模型曲线 + 结论")
    print("Sheet3 引用明细：[Axx] 出现位置")


if __name__ == "__main__":
    main()