r"""
chat_cli.py —— 交互式多轮对话（手动测试用）

用法：
    # 用 M1 的 C 组模型（训练带 system，推理带 system）—— 推荐
    python chat_cli.py --model sys --system on

    # 用 A 组风格（训练不带 system，推理不带）
    python chat_cli.py --model nosys --system off

    # 自定义上下文长度
    python chat_cli.py --model sys --system on --max-context 1024

交互命令：
    /exit     退出
    /reset    清空历史，重新开始
    /stats    查看当前会话统计
    /history  打印完整历史
    /help     查看命令
"""

import argparse
import os
import sys

from chat_session import ChatSession

BASE_DIR = r"F:\AI\lora-lab"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=["sys", "nosys"], required=True,
                        help="sys=用带system训练的模型；nosys=不带")
    parser.add_argument("--system", dest="use_system", choices=["on", "off"], default="on",
                        help="on=推理时带system；off=不带")
    parser.add_argument("--max-context", type=int, default=2048,
                        help="上下文最大 token 数，超过自动截断历史")
    parser.add_argument("--threads", type=int, default=6, help="CPU 线程数")
    parser.add_argument("--max-new-tokens", type=int, default=160, help="单次回复最大 token")
    args = parser.parse_args()

    model_path = os.path.join(
        BASE_DIR, "merged-m1-sys" if args.model == "sys" else "merged-m1-nosys"
    )
    if not os.path.exists(model_path):
        raise SystemExit("模型不存在：%s\n请先跑完 M1 实验。" % model_path)

    use_system = args.use_system == "on"

    print("=" * 70)
    print("M2 多轮对话 · 交互模式")
    print("=" * 70)
    print("模型：%s" % ("带system训练" if args.model == "sys" else "不带system训练"))
    print("推理：%s" % ("带system" if use_system else "不带system"))
    print("上下文上限：%d token" % args.max_context)
    print("=" * 70)
    print("命令：/exit 退出 | /reset 清空历史 | /stats 统计 | /history 历史")
    print("=" * 70)
    print()

    session = ChatSession(
        model_path=model_path,
        use_system=use_system,
        max_context_tokens=args.max_context,
        num_threads=args.threads,
        max_new_tokens=args.max_new_tokens,
    )

    turn = 0
    while True:
        try:
            user_input = input("你> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再见。")
            break

        if not user_input:
            continue

        # 命令处理
        cmd = user_input.lower()
        if cmd in ("/exit", "/quit", "exit", "quit"):
            print("再见。")
            break
        if cmd == "/reset":
            session.reset()
            turn = 0
            continue
        if cmd == "/stats":
            s = session.stats()
            print()
            print("--- 会话统计 ---")
            for k, v in s.items():
                print("  %-24s %s" % (k, v))
            print()
            continue
        if cmd == "/history":
            print()
            print("--- 完整历史 ---")
            for i, m in enumerate(session.history):
                role = "你" if m["role"] == "user" else "AI"
                print("[%d] %s: %s" % (i + 1, role, m["content"]))
                print()
            continue
        if cmd == "/help":
            print("命令：/exit 退出 | /reset 清空 | /stats 统计 | /history 历史")
            continue

        # 正常对话
        turn += 1
        result = session.chat(user_input)

        print()
        print("AI> %s" % result["reply"])
        print("    [第 %d 轮 | 生成 %d token | %.1f 秒 | 上下文 %d 条 | %s]" % (
            turn,
            result["tokens"],
            result["elapsed"],
            result["history_len"],
            "已截断历史" if result["trimmed"] else "未截断",
        ))
        print()

    # 退出时打印总结
    s = session.stats()
    print()
    print("=" * 70)
    print("会话总结")
    print("=" * 70)
    for k, v in s.items():
        print("  %-24s %s" % (k, v))
    print("=" * 70)


if __name__ == "__main__":
    main()