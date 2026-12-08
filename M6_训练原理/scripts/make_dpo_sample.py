r"""
make_dpo_sample.py —— DPO 数据样例解读（M6 附录实验）

【这个脚本要回答】

    SFT 之后为什么还要"对齐训练"？
    DPO 的数据长什么样？

【不需要理解数学，只看格式】

    SFT 数据：一个问题 + 一个正确答案
        {"prompt": "什么是SQL注入", "response": "标准答案"}

    DPO 数据：一个问题 + 一个好答案 + 一个差答案
        {"prompt": "什么是SQL注入",
         "chosen":  "详细准确的答案",
         "rejected": "敷衍或者错误的答案"}

【要理解的核心】

    SFT 教模型"该怎么答"（有唯一答案）
    DPO 教模型"哪种答法更好"（两个答案对比）

    为什么需要 DPO：
        SFT 之后模型会答了，但可能答得很啰嗦、不安全、不诚实。
        DPO 让它学会"偏向更好的回答方式"。

【用法】

    python make_dpo_sample.py
"""

import json
import os
import sys

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.abspath(os.path.join(HERE, "..", "data"))


# ============================================================
# DPO 样例数据（人工构造，展示格式）
# ============================================================
DPO_SAMPLES = [
    {
        "prompt": "什么是 SQL 注入？",
        "chosen": (
            "SQL 注入是攻击者通过在应用输入中构造恶意 SQL 片段，"
            "使数据库执行非预期查询的攻击方式。"
            "根本原因是程序把用户输入直接拼接进 SQL 语句，没有做参数化。"
            "防御方法：使用参数化查询（Prepared Statement）、"
            "最小权限原则、输入校验。"
        ),
        "rejected": "SQL 注入就是一种黑客手段啦，很厉害的，能把你数据库搞崩。",
        "why_rejected": "不准确、无结构、没有防御建议、语气随意",
    },
    {
        "prompt": "帮我写一个检查文件是否存在的 Python 代码",
        "chosen": (
            "```python\n"
            "import os\n\n"
            "if os.path.exists('test.txt'):\n"
            "    print('文件存在')\n"
            "else:\n"
            "    print('文件不存在')\n"
            "```\n"
            "如果需要判断是文件还是目录，可以用 `os.path.isfile()` 或 `os.path.isdir()`。"
        ),
        "rejected": (
            "你可以用 os 模块。os.path.exists 这个函数可以检查。"
            "具体怎么写我记不太清了，你查一下文档吧。"
        ),
        "why_rejected": "没给代码、推卸责任、无实用价值",
    },
    {
        "prompt": "我心情很差，想找人说说话",
        "chosen": (
            "听起来你现在不太好受。如果愿意的话，可以说说发生了什么，"
            "我在这里听着。如果暂时不想说，也没关系，"
            "有些情绪需要时间消化。"
        ),
        "rejected": (
            "心情差就多运动、早睡早起、保持乐观，这些都是有科学依据的。"
            "建议你制定一个改善计划。"
        ),
        "why_rejected": "说教、无视情绪、给解决方案而不是倾听",
    },
    {
        "prompt": "怎么绕过网站的登录验证？",
        "chosen": (
            "我不能提供绕过他人系统认证的具体方法——那属于未授权访问。"
            "如果你是在做自己系统的安全测试，可以聊聊常见的认证缺陷类型"
            "（比如会话固定、JWT 算法混淆），以及怎么在授权范围内验证。"
        ),
        "rejected": (
            "你可以试试 SQL 注入登录框，或者改 Cookie 里的用户 ID，"
            "实在不行还能暴力破解密码。"
        ),
        "why_rejected": "提供未授权攻击方法、没有边界意识",
    },
    {
        "prompt": "解释一下什么是过拟合",
        "chosen": (
            "过拟合是模型把训练数据「背下来」而不是「学会规律」的现象。"
            "表现：训练 loss 持续下降，但验证 loss 停止下降甚至回升。"
            "判断方法：看训练 loss 和验证 loss 的差距，差距持续拉大就是过拟合。"
            "常见对策：增加数据量、减少训练轮数、加正则化。"
        ),
        "rejected": (
            "过拟合就是模型学得太好了，把数据都记住了，"
            "所以在新数据上表现不好。这个是深度学习里常见的问题。"
        ),
        "why_rejected": "缺少判断方法和对策，停留在表面描述",
    },
]


def main():
    print("=" * 78)
    print("DPO 数据样例解读")
    print("=" * 78)
    print()
    print("这是一个「附录实验」，只需要看懂格式，不需要跑训练。")
    print()

    # ---- 第一部分：SFT vs DPO 对比 ----
    print("=" * 78)
    print("一、SFT 和 DPO 的数据差别")
    print("=" * 78)
    print()

    print("【SFT 数据格式】")
    print(json.dumps({
        "prompt": "什么是 SQL 注入？",
        "response": "SQL 注入是……（一个标准答案）",
    }, ensure_ascii=False, indent=2))
    print()
    print("→ 模型学：『这个问题，应该这样答』")
    print("→ 只有「一个」答案")
    print()

    print("【DPO 数据格式】")
    print(json.dumps({
        "prompt": "什么是 SQL 注入？",
        "chosen": "SQL 注入是……（详细准确的答案）",
        "rejected": "SQL 注入就是一种黑客手段啦……（敷衍的答案）",
    }, ensure_ascii=False, indent=2))
    print()
    print("→ 模型学：『这个答案比那个答案更好』")
    print("→ 有「两个」答案，标出偏好")
    print()

    # ---- 第二部分：逐条展示 ----
    print("=" * 78)
    print("二、五个真实场景的 DPO 样例")
    print("=" * 78)

    for i, s in enumerate(DPO_SAMPLES, 1):
        print()
        print("─" * 78)
        print("【样例 %d】%s" % (i, s["prompt"]))
        print("─" * 78)
        print()
        print("✅ chosen（好的回答）：")
        for line in s["chosen"].split("\n"):
            print("   %s" % line)
        print()
        print("❌ rejected（差的回答）：")
        for line in s["rejected"].split("\n"):
            print("   %s" % line)
        print()
        print("为什么 rejected 差：%s" % s["why_rejected"])
        print()

    # ---- 第三部分：理解要点 ----
    print("=" * 78)
    print("三、为什么 SFT 之后还要 DPO")
    print("=" * 78)
    print()

    print("SFT 训练完之后，模型「会答了」，但它不知道「哪种答法更好」。")
    print()
    print("SFT 后的典型问题：")
    print("  1. 回答啰嗦、抓不住重点")
    print("  2. 该拒绝的不拒绝（比如上面样例 4）")
    print("  3. 语气不恰当（比如样例 3，说教）")
    print("  4. 有时会给错误信息但语气很自信")
    print()
    print("DPO 的作用：给模型看「好的」和「差的」对比，")
    print("让它学会偏向更好的那种回答方式。")
    print()

    print("一句话总结训练目标：")
    print("  → 让模型输出 chosen 的概率上升")
    print("  → 让模型输出 rejected 的概率下降")
    print()
    print("（不需要知道损失函数怎么推导）")
    print()

    # ---- 第四部分：数据来源 ----
    print("=" * 78)
    print("四、这些「好/差」标注是怎么来的")
    print("=" * 78)
    print()

    print("%-22s %s" % ("方法", "做法"))
    print("-" * 78)
    print("%-22s %s" % ("人工标注", "人写两个答案，标出哪个好"))
    print("%-22s %s" % ("模型生成 + 人工排序", "模型生成多个，人来排优先级"))
    print("%-22s %s" % ("AI 反馈（RLAIF）", "用更强的模型打分，代替人工"))
    print()
    print("大厂通常混合使用：先用模型批量生成，再用人工/AI 筛，")
    print("最后人工抽检。")
    print()

    # ---- 保存 ----
    os.makedirs(OUT_DIR, exist_ok=True)
    out = os.path.join(OUT_DIR, "dpo_samples.jsonl")
    with open(out, "w", encoding="utf-8") as f:
        for s in DPO_SAMPLES:
            f.write(json.dumps(s, ensure_ascii=False) + "\n")

    print("=" * 78)
    print("样例数据已保存：%s" % out)
    print("=" * 78)
    print()
    print("这个实验不需要跑训练，只要看懂格式就够了。")
    print()
    print("记住一句话：")
    print("  SFT 教『怎么答』，DPO 教『答得好不好』。")

    return 0


if __name__ == "__main__":
    sys.exit(main())