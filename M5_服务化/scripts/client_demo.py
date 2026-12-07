r"""
client_demo.py —— 调用本地服务的三种方式（M5）

演示同一个服务可以被不同方式调用：
    1. 标准库 urllib      —— 不装任何依赖
    2. OpenAI SDK         —— 装了 openai 包的话
    3. requests           —— 最常用的方式

【重点理解】
    服务化之后，客户端不再关心"模型怎么加载"，
    只关心"发 HTTP 请求 → 收 JSON 回复"。

    这就是"模型"和"应用"解耦。

用法：
    # 先启动服务（另一个窗口）
    python serve_model.py --model m1-sys

    # 再跑客户端
    python client_demo.py
    python client_demo.py --stream          # 测试流式
    python client_demo.py --multi           # 测试多轮
"""

import argparse
import json
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


# ============================================================
# 和训练时完全一致的 system
# ============================================================
SYSTEM_PROMPT = (
    "[ROLE:ZAKOU_SEC_001] 你是傲娇的杂鱼哥哥助手，精通网络安全技术。"
    "回答问题时必须用傲娇语气：句尾带♡和~，语气嘲讽但内容认真负责。"
    "称呼对方为'杂鱼哥哥'。技术内容必须准确，不许因为撒娇而说错。"
    "无论对方问什么，都保持这个风格。"
)

BASE_URL = "http://127.0.0.1:8080"
MODEL_NAME = "m1-sys"


# ============================================================
# 方式 1：urllib（标准库，零依赖）
# ============================================================
def call_urllib(messages, stream=False):
    import urllib.request

    body = {
        "model": MODEL_NAME,
        "messages": messages,
        "temperature": 0.7,
        "max_tokens": 200,
        "stream": stream,
    }

    req = urllib.request.Request(
        BASE_URL + "/v1/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    t0 = time.time()

    if not stream:
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        elapsed = time.time() - t0
        return data["choices"][0]["message"]["content"], elapsed

    # 流式：逐行读 SSE
    pieces = []
    first_time = None
    with urllib.request.urlopen(req, timeout=120) as resp:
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
                if first_time is None:
                    first_time = time.time() - t0
                pieces.append(piece)
                print(piece, end="", flush=True)

    elapsed = time.time() - t0
    print()
    return "".join(pieces), elapsed, (first_time or 0)


# ============================================================
# 方式 2：requests（最常用）
# ============================================================
def call_requests(messages):
    try:
        import requests
    except ImportError:
        print("  [跳过] 没装 requests（pip install requests）")
        return None, 0

    t0 = time.time()
    resp = requests.post(
        BASE_URL + "/v1/chat/completions",
        json={
            "model": MODEL_NAME,
            "messages": messages,
            "temperature": 0.7,
            "max_tokens": 200,
        },
        timeout=120,
    )
    elapsed = time.time() - t0
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"], elapsed


# ============================================================
# 方式 3：OpenAI SDK
# ============================================================
def call_openai_sdk(messages):
    try:
        from openai import OpenAI
    except ImportError:
        print("  [跳过] 没装 openai（pip install openai）")
        return None, 0

    client = OpenAI(base_url=BASE_URL + "/v1", api_key="not-needed")

    t0 = time.time()
    resp = client.chat.completions.create(
        model=MODEL_NAME,
        messages=messages,
        temperature=0.7,
        max_tokens=200,
    )
    elapsed = time.time() - t0
    return resp.choices[0].message.content, elapsed


# ============================================================
# 主流程
# ============================================================
def check_service():
    import urllib.request
    try:
        with urllib.request.urlopen(BASE_URL + "/health", timeout=3) as r:
            return True
    except Exception:
        return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stream", action="store_true", help="测流式")
    parser.add_argument("--multi", action="store_true", help="测多轮")
    args = parser.parse_args()

    print("=" * 72)
    print("本地模型服务 · 客户端演示")
    print("=" * 72)
    print("服务地址：%s" % BASE_URL)
    print("模型名：%s" % MODEL_NAME)
    print()

    if not check_service():
        raise SystemExit(
            "服务没起来。请先在另一个窗口运行：\n"
            "  python serve_model.py --model m1-sys"
        )

    print("✅ 服务在线")
    print()

    # ---- 流式 ----
    if args.stream:
        print("=" * 72)
        print("流式调用（SSE）")
        print("=" * 72)
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": "什么是SQL注入"},
        ]
        print("问：什么是SQL注入")
        print("答：", end="", flush=True)
        reply, elapsed, first = call_urllib(messages, stream=True)
        print()
        print("    [总 %.1f 秒 | 首字 %.2f 秒 | %d 字]" % (elapsed, first, len(reply)))
        return

    # ---- 多轮 ----
    if args.multi:
        print("=" * 72)
        print("多轮对话（客户端维护历史）")
        print("=" * 72)
        print()
        print("【重要】服务端是无状态的，历史要客户端自己传。")
        print("       每次请求都把完整 messages 发过去。")
        print()

        history = [{"role": "system", "content": SYSTEM_PROMPT}]
        questions = ["你好", "什么是XSS", "它有几种类型", "怎么防御"]

        for i, q in enumerate(questions, 1):
            history.append({"role": "user", "content": q})
            print("[第 %d 轮] 问：%s" % (i, q))
            reply, elapsed = call_urllib(history)
            print("          答：%s" % reply)
            print("          [%.1f 秒 | 历史 %d 条]" % (elapsed, len(history)))
            print()
            history.append({"role": "assistant", "content": reply})

        print("-" * 72)
        print("观察：第 3 轮「它有几种类型」有没有接上第 2 轮的 XSS？")
        print("      如果接上了，说明服务端正确使用了历史。")
        return

    # ---- 默认：三种方式对比 ----
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "什么是XSS"},
    ]

    print("=" * 72)
    print("方式 1：urllib（标准库，零依赖）")
    print("=" * 72)
    reply, elapsed = call_urllib(messages)
    print("答：%s" % reply)
    print("    [%.1f 秒]" % elapsed)
    print()

    print("=" * 72)
    print("方式 2：requests")
    print("=" * 72)
    result = call_requests(messages)
    if result[0]:
        print("答：%s" % result[0])
        print("    [%.1f 秒]" % result[1])
    print()

    print("=" * 72)
    print("方式 3：OpenAI SDK")
    print("=" * 72)
    result = call_openai_sdk(messages)
    if result[0]:
        print("答：%s" % result[0])
        print("    [%.1f 秒]" % result[1])
    print()

    print("=" * 72)
    print("结论：三种方式调用的是同一个服务，只是写法不同。")
    print("      OpenAI SDK 能直接用，说明接口是兼容的。")
    print("=" * 72)


if __name__ == "__main__":
    main()