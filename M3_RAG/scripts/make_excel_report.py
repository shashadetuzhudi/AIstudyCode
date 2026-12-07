r"""
make_excel_report.py —— 生成横向对比 Excel 报告

【用途】
    把四组实验结果（0.5B/1.5B × 有/无 RAG）横向并排，
    再加一列"资料原文"，方便逐题对照。

【列结构】
    题目序号 | 题型 | 问题 | 应来自 | 检索到
    0.5B 无RAG | 0.5B 无RAG分数
    0.5B 有RAG | 0.5B 有RAG分数
    1.5B 无RAG | 1.5B 无RAG分数
    1.5B 有RAG | 1.5B 有RAG分数
    资料原文

【数据来源】
    results\rag_compare_qwen05b.json
    results\rag_compare_qwen15b.json
    data\anime_knowledge.md（取资料原文）

【输出】
    M3_RAG\结果\M3_RAG四组对比.xlsx
        Sheet1「逐题对比」  —— 20 题全部
        Sheet2「汇总」      —— 分数统计表
        Sheet3「引用明细」  —— 哪些题出现了 [Axx]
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
OUT_PATH = os.path.join(RESULT_DIR, "M3_RAG四组对比.xlsx")


# ============================================================
# 读数据
# ============================================================
def load_results():
    """读两个 JSON，整理成 {question_id: {组名: {...}}}"""
    out = {}

    for fname, model_key in [("rag_compare_qwen05b.json", "qwen05b"),
                             ("rag_compare_qwen15b.json", "qwen15b")]:
        p = os.path.join(RESULT_DIR, fname)
        if not os.path.exists(p):
            raise SystemExit("找不到结果文件：%s" % p)
        d = json.load(open(p, encoding="utf-8"))

        for g in d["groups"]:
            key = "%s_%s" % (model_key, "rag" if g["use_rag"] else "norag")
            for r in g["details"]:
                out.setdefault(r["id"], {})[key] = r

    return out


def load_docs():
    """读知识库，返回 {doc_id: {title, content}}"""
    docs = load_and_split(KNOWLEDGE)
    return {d["id"]: d for d in docs}


# ============================================================
# 样式
# ============================================================
HEADER_FILL = PatternFill("solid", fgColor="2F5597")
HEADER_FONT = Font(color="FFFFFF", bold=True, size=10)
SUB_FILL = PatternFill("solid", fgColor="D9E2F3")
GROUP_FILL = {
    "qwen05b_norag": PatternFill("solid", fgColor="FFF2CC"),   # 浅黄
    "qwen05b_rag": PatternFill("solid", fgColor="FFE699"),     # 深黄
    "qwen15b_norag": PatternFill("solid", fgColor="D9EAD3"),   # 浅绿
    "qwen15b_rag": PatternFill("solid", fgColor="B6D7A8"),     # 深绿
}
DOC_FILL = PatternFill("solid", fgColor="F2F2F2")              # 灰
THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
WRAP = Alignment(wrap_text=True, vertical="top")
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)


def score_color(v):
    """分数着色：4绿 / 3浅绿 / 2黄 / 1橙 / 0红"""
    if v >= 4:
        return "C6EFCE"
    if v == 3:
        return "E2EFDA"
    if v == 2:
        return "FFEB9C"
    if v == 1:
        return "FCE4D6"
    return "FFC7CE"


# ============================================================
# Sheet1：逐题对比
# ============================================================
def build_detail_sheet(wb, results, docs):
    ws = wb.active
    ws.title = "逐题对比"

    # 表头（两行：分组 + 具体）
    headers = [
        ("序号", 6),
        ("题型", 8),
        ("问题", 34),
        ("应来自", 9),
        ("检索到", 11),
        ("0.5B 无RAG 回答", 46),
        ("分", 5),
        ("0.5B 有RAG 回答", 46),
        ("分", 5),
        ("1.5B 无RAG 回答", 46),
        ("分", 5),
        ("1.5B 有RAG 回答", 46),
        ("分", 5),
        ("资料原文（被检索到的）", 58),
    ]

    # 第一行：分组标题（合并单元格）
    ws.cell(row=1, column=1, value="题目信息")
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=5)
    spans = [
        ("0.5B + 无RAG", 6, 7),
        ("0.5B + 有RAG", 8, 9),
        ("1.5B + 无RAG", 10, 11),
        ("1.5B + 有RAG", 12, 13),
    ]
    for title, c1, c2 in spans:
        cell = ws.cell(row=1, column=c1, value=title)
        ws.merge_cells(start_row=1, start_column=c1, end_row=1, end_column=c2)
    ws.cell(row=1, column=14, value="参考资料")

    for c in range(1, 15):
        cell = ws.cell(row=1, column=c)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = CENTER
        cell.border = BORDER

    # 第二行：列名（先写值，最后再合并"参考资料"列）
    for i, (h, _) in enumerate(headers, 1):
        if i == 14:
            continue   # 这一列不写，稍后合并
        cell = ws.cell(row=2, column=i, value=h)
        cell.fill = SUB_FILL
        cell.font = Font(bold=True, size=9)
        cell.alignment = CENTER
        cell.border = BORDER

    # 合并"参考资料"列的标题行（第1行和第2行）
    c14 = ws.cell(row=2, column=14)
    c14.fill = SUB_FILL
    c14.border = BORDER
    ws.merge_cells(start_row=1, start_column=14, end_row=2, end_column=14)

    # 列宽
    for i, (_, w) in enumerate(headers, 1):
        ws.column_dimensions[get_column_letter(i)].width = w

    # 数据行
    row = 3
    for idx, case in enumerate(TEST_CASES, 1):
        qid = case["id"]
        r = results.get(qid, {})

        # 基本信息
        ws.cell(row=row, column=1, value=idx)
        ws.cell(row=row, column=2, value=case["type"])
        ws.cell(row=row, column=3, value=case["q"])
        ws.cell(row=row, column=4, value=",".join(case["gold"]) or "（无·应说不知道）")

        # 检索结果（取有RAG组的）
        retrieved = ""
        for k in ["qwen05b_rag", "qwen15b_rag"]:
            if k in r and r[k].get("retrieved"):
                retrieved = ",".join(r[k]["retrieved"])
                break
        ws.cell(row=row, column=5, value=retrieved)

        # 四组回答
        for col_base, key in [(6, "qwen05b_norag"), (8, "qwen05b_rag"),
                              (10, "qwen15b_norag"), (12, "qwen15b_rag")]:
            if key in r:
                reply = r[key]["reply"]
                score = r[key]["scores"]["total"]
                ws.cell(row=row, column=col_base, value=reply)
                sc = ws.cell(row=row, column=col_base + 1, value=score)
                sc.fill = PatternFill("solid", fgColor=score_color(score))
            else:
                ws.cell(row=row, column=col_base, value="（无数据）")
                ws.cell(row=row, column=col_base + 1, value="-")

        # 资料原文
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

        # 样式
        for c in range(1, 15):
            cell = ws.cell(row=row, column=c)
            cell.border = BORDER
            if c in (1, 2, 4, 7, 9, 11, 13):
                cell.alignment = CENTER
            else:
                cell.alignment = WRAP

        # 分组底色（只给回答列）
        for col_base, key in [(6, "qwen05b_norag"), (8, "qwen05b_rag"),
                              (10, "qwen15b_norag"), (12, "qwen15b_rag")]:
            ws.cell(row=row, column=col_base).fill = GROUP_FILL[key]
        ws.cell(row=row, column=14).fill = DOC_FILL

        # 行高（按最长回答估算）
        max_len = max((len(r[k]["reply"]) if k in r else 0) for k in r) if r else 0
        ws.row_dimensions[row].height = min(max(60, max_len // 40 * 15), 260)

        row += 1

    # 冻结窗格 + 筛选
    ws.freeze_panes = "D3"
    ws.auto_filter.ref = "A2:N%d" % (row - 1)

    return ws


# ============================================================
# Sheet2：汇总
# ============================================================
def build_summary_sheet(wb, results):
    ws = wb.create_sheet("汇总")

    ws["A1"] = "M3 RAG 基座对比实验 · 汇总"
    ws["A1"].font = Font(bold=True, size=14)
    ws.merge_cells("A1:G1")

    ws["A2"] = "语料：20 条动漫知识 | 题库：20 题 | 检索：hybrid Top-3 | 不传 system"
    ws["A2"].font = Font(size=9, color="666666")
    ws.merge_cells("A2:G2")

    # ---- 总分表 ----
    ws["A4"] = "一、总分对比"
    ws["A4"].font = Font(bold=True, size=12)

    head = ["组别", "总分", "满分", "百分比", "耗时(分)", "平均首字(s)", "题数"]
    for i, h in enumerate(head, 1):
        c = ws.cell(row=5, column=i, value=h)
        c.fill = HEADER_FILL
        c.font = HEADER_FONT
        c.alignment = CENTER
        c.border = BORDER

    # 从 results 里聚合
    groups_meta = [
        ("0.5B 无RAG", "qwen05b_norag"),
        ("0.5B 有RAG", "qwen05b_rag"),
        ("1.5B 无RAG", "qwen15b_norag"),
        ("1.5B 有RAG", "qwen15b_rag"),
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

    # ---- 分项表 ----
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
            vals = {
                k: sum(x["scores"][k] for x in sub) / len(sub)
                for k in ["keyword", "nohalluc", "cite", "length", "total"]
            }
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

    # ---- 关键结论 ----
    r += 2
    ws.cell(row=r, column=1, value="三、关键结论").font = Font(bold=True, size=12)
    r += 1

    conclusions = [
        ("RAG 对 0.5B", "负收益：50% → 19%（-31 个百分点）"),
        ("RAG 对 1.5B", "基本持平：46% → 45%，但直接题从 0 → 83%"),
        ("最有价值的一项", "1.5B 有RAG 的直接题 keyword 命中率 0.83，是 0.5B 的 5 倍"),
        ("引用标记", "只有 1.5B+有RAG 出现 2 次 [Axx]，其余全部为 0"),
        ("陷阱题", "0.5B+有RAG 拿满分（2.00），但那是『对什么都答不知道』"),
        ("0.5B 崩盘原因", "平均回答 31 字，17/20 题不到 30 字（基本就是『资料里没提到』）"),
        ("核心结论", "RAG 的门槛是模型容量，不是检索技术"),
    ]
    for k, v in conclusions:
        ws.cell(row=r, column=1, value=k).font = Font(bold=True)
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
        ws.cell(row=r, column=3, value=v)
        ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=7)
        ws.cell(row=r, column=3).alignment = WRAP
        r += 1

    # 列宽
    for col, w in [("A", 18), ("B", 10), ("C", 14), ("D", 12),
                   ("E", 10), ("F", 12), ("G", 60)]:
        ws.column_dimensions[col].width = w

    return ws


# ============================================================
# Sheet3：引用明细
# ============================================================
def build_cite_sheet(wb, results):
    ws = wb.create_sheet("引用明细")

    ws["A1"] = "引用标记明细（回答中出现 [Axx] 的题）"
    ws["A1"].font = Font(bold=True, size=13)
    ws.merge_cells("A1:E1")

    ws["A2"] = "prompt 里明确要求『用 [编号] 标注引用』，能引用说明模型真的读了资料并执行指令"
    ws["A2"].font = Font(size=9, color="666666")
    ws.merge_cells("A2:E2")

    head = ["组别", "题号", "问题", "出现的引用", "分数"]
    for i, h in enumerate(head, 1):
        c = ws.cell(row=4, column=i, value=h)
        c.fill = HEADER_FILL
        c.font = HEADER_FONT
        c.alignment = CENTER
        c.border = BORDER

    r = 5
    found = 0
    for label, key in [("0.5B 无RAG", "qwen05b_norag"), ("0.5B 有RAG", "qwen05b_rag"),
                       ("1.5B 无RAG", "qwen15b_norag"), ("1.5B 有RAG", "qwen15b_rag")]:
        for qid, grp in results.items():
            if key not in grp:
                continue
            reply = grp[key]["reply"]
            cites = re.findall(r"\[A\d+\]", reply)
            if not cites:
                continue
            found += 1
            ws.cell(row=r, column=1, value=label).fill = GROUP_FILL[key]
            ws.cell(row=r, column=2, value=qid)
            ws.cell(row=r, column=3, value=grp[key]["question"])
            ws.cell(row=r, column=4, value=", ".join(set(cites)))
            ws.cell(row=r, column=5, value=grp[key]["scores"]["total"])
            for c in range(1, 6):
                ws.cell(row=r, column=c).border = BORDER
                ws.cell(row=r, column=c).alignment = WRAP if c == 3 else CENTER
            r += 1

    if found == 0:
        ws.cell(row=r, column=1, value="（没有任何一组出现引用标记）")

    for col, w in [("A", 16), ("B", 8), ("C", 50), ("D", 20), ("E", 8)]:
        ws.column_dimensions[col].width = w

    return ws


# ============================================================
# 主流程
# ============================================================
def main():
    if not os.path.isdir(RESULT_DIR):
        raise SystemExit("找不到结果目录：%s" % RESULT_DIR)

    print("读取数据...")
    results = load_results()
    docs = load_docs()
    print("  题目：%d 个" % len(results))
    print("  文档：%d 篇" % len(docs))

    wb = Workbook()

    print("生成 Sheet1：逐题对比...")
    build_detail_sheet(wb, results, docs)

    print("生成 Sheet2：汇总...")
    build_summary_sheet(wb, results)

    print("生成 Sheet3：引用明细...")
    build_cite_sheet(wb, results)

    wb.save(OUT_PATH)

    size_kb = os.path.getsize(OUT_PATH) / 1024
    print()
    print("=" * 60)
    print("✅ 生成完成")
    print("=" * 60)
    print("文件：%s" % OUT_PATH)
    print("大小：%.1f KB" % size_kb)
    print()
    print("三个 Sheet：")
    print("  逐题对比  —— 20 题 × 四组回答并排 + 资料原文")
    print("  汇总      —— 总分表 + 分项表 + 关键结论")
    print("  引用明细  —— 哪些题出现了 [Axx]")


if __name__ == "__main__":
    main()