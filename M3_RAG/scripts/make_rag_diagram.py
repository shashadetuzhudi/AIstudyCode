r"""
make_rag_diagram.py —— 生成 RAG 架构图

用 matplotlib 画一张清晰的架构图，说明：
    - 哪部分是代码（检索层）
    - 哪部分是模型（生成层）
    - 数据怎么流动

输出：M3_RAG\RAG架构图.png
"""

import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Rectangle

# 中文字体
plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.abspath(os.path.join(HERE, "..", "RAG架构图.png"))

# 配色
C_CODE = "#FFF2CC"      # 代码层（黄）
C_CODE_BORDER = "#D6B656"
C_MODEL = "#D5E8D4"     # 模型层（绿）
C_MODEL_BORDER = "#82B366"
C_FLOW = "#1F4E79"
C_TEXT = "#333333"
C_ARROW = "#666666"


def box(ax, x, y, w, h, text, facecolor, edgecolor, fontsize=10, bold=False):
    p = FancyBboxPatch(
        (x, y), w, h,
        boxstyle="round,pad=0.02,rounding_size=0.08",
        facecolor=facecolor, edgecolor=edgecolor, linewidth=1.6,
    )
    ax.add_patch(p)
    ax.text(
        x + w / 2, y + h / 2, text,
        ha="center", va="center", fontsize=fontsize,
        fontweight="bold" if bold else "normal",
        color=C_TEXT, linespacing=1.5,
    )


def arrow(ax, x1, y1, x2, y2, text="", color=C_ARROW, style="-|>", lw=1.8, rad=0.0):
    a = FancyArrowPatch(
        (x1, y1), (x2, y2),
        arrowstyle=style, mutation_scale=16,
        color=color, linewidth=lw,
        connectionstyle="arc3,rad=%s" % rad,
    )
    ax.add_patch(a)
    if text:
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        ax.text(mx, my + 0.12, text, ha="center", va="bottom",
                fontsize=8.5, color="#555555",
                bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="none", alpha=0.85))


def main():
    fig, ax = plt.subplots(figsize=(13, 10))
    ax.set_xlim(0, 13)
    ax.set_ylim(0, 10)
    ax.axis("off")

    # ===== 标题 =====
    ax.text(6.5, 9.65, "RAG 完整架构与数据流", ha="center", va="center",
            fontsize=19, fontweight="bold", color=C_FLOW)
    ax.text(6.5, 9.3, "黄色 = 你的代码（不产生文字）   绿色 = 模型（产生文字）",
            ha="center", va="center", fontsize=10.5, color="#666666")

    # ===== 分层背景 =====
    # 用户层
    ax.add_patch(Rectangle((0.3, 8.0), 12.4, 0.95, facecolor="#F5F5F5",
                           edgecolor="#CCCCCC", linewidth=1, linestyle="--"))
    ax.text(0.55, 8.75, "用户层", fontsize=9, color="#999999", fontweight="bold")

    # 代码层
    ax.add_patch(Rectangle((0.3, 3.6), 12.4, 4.15, facecolor="#FFFDF5",
                           edgecolor="#D6B656", linewidth=1.2, linestyle="--"))
    ax.text(0.55, 7.5, "你的服务端代码（Python）", fontsize=9,
            color="#B8860B", fontweight="bold")

    # 模型层
    ax.add_patch(Rectangle((0.3, 0.3), 12.4, 3.05, facecolor="#F7FCF5",
                           edgecolor="#82B366", linewidth=1.2, linestyle="--"))
    ax.text(0.55, 3.1, "推理引擎（llama-server）", fontsize=9,
            color="#4A7A3A", fontweight="bold")

    # ===== ① 用户输入 =====
    box(ax, 4.3, 8.15, 4.4, 0.6,
        '① 用户提问："芙莉莲是哪个公司做的？"',
        "#FFFFFF", "#999999", fontsize=11)

    # ===== ② 检索层 =====
    box(ax, 1.0, 5.6, 2.9, 1.1,
        "② BM25 检索\n（纯算法·无模型）\nbigram 分词 → 词频打分",
        C_CODE, C_CODE_BORDER, fontsize=9.5)

    box(ax, 4.3, 5.6, 2.9, 1.1,
        "② bge 向量模型\n（183MB·纯编码）\n文本 → 512维向量",
        C_CODE, C_CODE_BORDER, fontsize=9.5)

    box(ax, 7.6, 5.6, 2.9, 1.1,
        "② 知识库\n20 篇文档\n（已预先向量化）",
        "#FFFFFF", "#D6B656", fontsize=9.5)

    ax.text(10.55, 6.15,
            "原始文件\nanime_knowledge.md\n（20条动漫知识）",
            ha="center", va="center", fontsize=8,
            color="#888888",
            bbox=dict(boxstyle="round,pad=0.3", fc="#F5F5F5",
                      ec="#CCCCCC", alpha=0.9))

    # ===== ③ RRF 融合 =====
    box(ax, 2.6, 4.35, 6.0, 0.85,
        "③ RRF 融合排序\nscore = Σ 1/(60+rank)\n只看排名，不看原始分数 → 取 Top-3",
        C_CODE, C_CODE_BORDER, fontsize=9.5)

    # ===== ④ 拼 prompt =====
    box(ax, 2.6, 3.75, 6.0, 0.42,
        "④ 字符串拼接（纯文本操作，无模型参与）",
        "#FFE699", C_CODE_BORDER, fontsize=9.5, bold=True)

    # ===== prompt 内容展开 =====
    box(ax, 9.0, 3.75, 3.6, 1.5,
        "实际的 prompt（约1300字）\n"
        "──────────────────────\n"
        "【指令】请只根据资料回答\n"
        "【约束】资料没提到就说没提到\n"
        "【格式】用 [编号] 标注引用\n"
        "【参考资料】[A19][A01][A20]...\n"
        "【问题】芙莉莲是哪个公司做的？",
        "#FFFFFF", "#B8860B", fontsize=8.5)

    # ===== ⑤ 生成模型 =====
    box(ax, 2.0, 1.7, 4.2, 1.15,
        "⑤ 生成模型\nQwen2.5 (0.5B / 1.5B / 7B)\n读 1300 字 → 逐 token 生成",
        C_MODEL, C_MODEL_BORDER, fontsize=11, bold=True)

    box(ax, 6.8, 1.7, 2.4, 1.15,
        "角色定位\n────────────────\n摘录 + 组织语言\n（不是自由创作）",
        "#FFFFFF", "#82B366", fontsize=9)

    # ===== ⑥ 返回 =====
    box(ax, 3.4, 0.55, 6.2, 0.68,
        '⑥ 返回用户："根据 [A19]... 由 Madhouse 制作"',
        "#FFFFFF", "#82B366", fontsize=10.5)

    # ===== 箭头 =====
    # 用户 → 检索
    arrow(ax, 5.2, 8.15, 2.9, 6.7)
    arrow(ax, 6.5, 8.15, 5.7, 6.7)
    arrow(ax, 7.8, 8.15, 8.8, 6.7)

    # 检索 → 融合
    arrow(ax, 2.4, 5.6, 3.4, 5.2)
    arrow(ax, 5.7, 5.6, 5.6, 5.2)

    # 融合 → 拼 prompt
    arrow(ax, 5.6, 4.35, 5.6, 4.17)

    # 拼 prompt → 展开说明
    arrow(ax, 8.6, 3.96, 9.0, 4.3, "", color="#B8860B", style="-|>", lw=1.2)

    # prompt → 模型（大箭头，跨层）
    arrow(ax, 5.6, 3.75, 4.1, 2.85, "整段 1300 字送进模型", lw=2.5, color=C_FLOW)

    # 模型 → 返回
    arrow(ax, 4.1, 1.7, 4.8, 1.23)
    arrow(ax, 8.0, 1.7, 7.6, 1.23, "", color="#82B366")

    # ===== 关键标注 =====
    # 代码层的说明
    ax.text(6.5, 7.05,
            "这一整层只做两件事：算相似度、拼字符串          "
            "全程不产生任何一个汉字",
            ha="center", va="center", fontsize=10,
            color="#B8860B", style="italic",
            bbox=dict(boxstyle="round,pad=0.4", fc="#FFF2CC",
                      ec="#D6B656", alpha=0.9))

    # 模型层的说明
    ax.text(6.5, 2.95,
            "只有这个组件会「说话」—— 它不查库，只是照着拼好的 prompt 组织语言",
            ha="center", va="center", fontsize=10,
            color="#4A7A3A", style="italic",
            bbox=dict(boxstyle="round,pad=0.4", fc="#D5E8D4",
                      ec="#82B366", alpha=0.9))

    # 右侧补充说明
    ax.text(10.85, 1.35,
            "实测数据\n"
            "──────────────────\n"
            "检索 Top-3: 94%\n"
            "0.5B 利用: 19%\n"
            "1.5B 利用: 45%\n\n"
            "瓶颈在\n"
            "模型读长文的能力",
            ha="center", va="center", fontsize=8.5,
            color="#555555",
            bbox=dict(boxstyle="round,pad=0.4", fc="#F5F5F5",
                      ec="#CCCCCC"))

    # ===== 底部说明 =====
    ax.text(6.5, 0.08,
            "关键理解：模型不知道「知识库」存在。它只看到一段很长的 prompt。"
            "检索是代码做的，模型只负责「照着资料说人话」。",
            ha="center", va="center", fontsize=10,
            color="#C00000", fontweight="bold")

    plt.tight_layout()
    plt.savefig(OUT, dpi=170, bbox_inches="tight", facecolor="white")
    print("已生成：%s" % OUT)
    print("尺寸：%s" % (os.path.getsize(OUT) / 1024,))

    # 同时存一份 SVG（矢量，放大不糊）
    svg_path = OUT.replace(".png", ".svg")
    plt.savefig(svg_path, format="svg", bbox_inches="tight", facecolor="white")
    print("矢量版：%s" % svg_path)


if __name__ == "__main__":
    main()