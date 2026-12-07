r"""
rag_pipeline.py —— 完整 RAG 流程（检索 + 拼 prompt + 调服务）

【RAG 的三步】

    ① 检索：从知识库找出最相关的 N 段
    ② 拼 prompt：把资料塞进 user 消息
    ③ 生成：调 LLM 服务回答

【关键：prompt 怎么拼】
    这是 RAG 效果好坏的决定因素之一。

    反面教材（太简单）：
        "参考资料：[1] ... [2] ...
         问题：怎么防XSS"

    好的写法：
        "请【只根据】下面提供的参考资料回答问题。
         如果资料里没有相关信息，就直接说'资料里没有'，不要自己编。
         回答时用 [编号] 标注引用的资料。

         【参考资料】
         [K06] CSP（内容安全策略）...
         [K09] HTTP 安全响应头全套...
         ...

         【问题】怎么防止页面里的脚本乱跑"

    【为什么强调"只根据"】
        0.5B 模型容易混用自己的记忆。
        明确要求"只用资料"，能减少幻觉。

    【为什么要求标注引用】
        让回答可追溯 —— 你能看出它到底用了哪条资料，
        还是根本没看资料就自己编的。

【支持三种检索器】
    --retriever bm25     纯关键词
    --retriever vector   纯向量
    --retriever hybrid   混合（推荐）
    --retriever none     不用 RAG（对照组）

【用法】
    # 单次提问
    python rag_pipeline.py --retriever hybrid --q "怎么防止页面脚本乱跑"

    # 交互模式
    python rag_pipeline.py --retriever hybrid --interactive
"""

import argparse
import json
import os
import sys
import time
import urllib.request

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


HERE = os.path.dirname(os.path.abspath(__file__))
KNOWLEDGE = os.path.abspath(os.path.join(HERE, "..", "data", "knowledge.md"))

BASE_URL = "http://127.0.0.1:8080"
MODEL_NAME = "m1-sys"

# ============================================================
# 必须和训练时完全一致（M1 的结论）
# ============================================================
SYSTEM_PROMPT = (
    "[ROLE:ZAKOU_SEC_001] 你是傲娇的杂鱼哥哥助手，精通网络安全技术。"
    "回答问题时必须用傲娇语气：句尾带♡和~，语气嘲讽但内容认真负责。"
    "称呼对方为'杂鱼哥哥'。技术内容必须准确，不许因为撒娇而说错。"
    "无论对方问什么，都保持这个风格。"
)


# ============================================================
# 构建 prompt
# ============================================================
def build_rag_prompt(question, retrieved, max_chars_per_doc=800):
    """
    把检索结果拼成 user 消息。

    参数：
        question       用户问题
        retrieved      [(doc, score), ...]
        max_chars_per_doc  每篇资料最多截取多少字（防止 prompt 太长）
    """
    if not retrieved:
        # 没检索到，就退化成普通问答
        return question

    refs = []
    for i, (doc, score) in enumerate(retrieved, 1):
        content = doc["content"][:max_chars_per_doc]
        refs.append("[%s] %s\n%s" % (doc["id"], doc["title"], content))

    refs_text = "\n\n".join(refs)

    prompt = (
        "请【只根据】下面提供的参考资料回答问题。\n"
        "规则：\n"
        "1. 如果资料里没有相关信息，就直说'资料里没提到'，不要自己编。\n"
        "2. 回答时用 [编号] 标注你用了哪条资料。\n"
        "3. 保持你一贯的语气，但技术内容必须准确。\n"
        "\n"
        "【参考资料】\n"
        "%s\n"
        "\n"
        "【问题】\n"
        "%s" % (refs_text, question)
    )

    return prompt


# ============================================================
# 调服务
# ============================================================
def call_model(user_message, use_system=True, max_tokens=300, temperature=0.3):
    """
    调本地服务。返回 (reply, elapsed, first_token, prompt_tokens)
    """
    messages = []
    if use_system:
        messages.append({"role": "system", "content": SYSTEM_PROMPT})
    messages.append({"role": "user", "content": user_message})

    body = {
        "model": MODEL_NAME,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": True,
    }

    req = urllib.request.Request(
        BASE_URL + "/v1/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    t0 = time.time()
    pieces = []
    first = None

    with urllib.request.urlopen(req, timeout=180) as resp:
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
                if first is None:
                    first = time.time() - t0
                pieces.append(piece)

    elapsed = time.time() - t0
    return "".join(pieces), elapsed, (first or elapsed)


# ============================================================
# 主流程
# ============================================================
def get_retriever(name, md_path):
    if name == "none":
        return None
    if name == "bm25":
        from retriever_bm25 import BM25Retriever
        return BM25Retriever(md_path)
    if name == "vector":
        from retriever_vector import VectorRetriever
        return VectorRetriever(md_path)
    if name == "hybrid":
        from retriever_hybrid import HybridRetriever
        return HybridRetriever(md_path)
    raise ValueError(name)


def answer(question, retriever, top_k=3, verbose=False):
    """完整 RAG 一步：检索 → 拼 prompt → 生成。"""
    t_start = time.time()

    # ① 检索
    if retriever is not None:
        retrieved = retriever.search(question, top_k=top_k)
        t_retrieve = time.time() - t_start
    else:
        retrieved = []
        t_retrieve = 0.0

    # ② 拼 prompt
    if retriever is not None:
        prompt = build_rag_prompt(question, retrieved)
    else:
        prompt = question

    # ③ 生成
    reply, elapsed, first = call_model(prompt)

    result = {
        "question": question,
        "retrieved": [(d["id"], d["title"], round(s, 4)) for d, s in retrieved],
        "reply": reply,
        "retrieve_time": round(t_retrieve, 3),
        "gen_time": round(elapsed, 3),
        "first_token": round(first, 3),
        "prompt_len": len(prompt),
    }

    if verbose:
        print()
        print("-" * 76)
        if retrieved:
            print("检索到的资料（Top-%d）：" % len(retrieved))
            for i, (d, s) in enumerate(retrieved, 1):
                print("  %d. %s (%s)  score=%.4f" % (i, d["id"], d["title"][:26], s))
        else:
            print("未使用 RAG（对照组）")
        print("-" * 76)
        print("拼出的 prompt 长度：%d 字" % len(prompt))
        print("-" * 76)

    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--retriever", choices=["bm25", "vector", "hybrid", "none"],
                        default="hybrid")
    parser.add_argument("--q", help="单次提问")
    parser.add_argument("--interactive", action="store_true", help="交互模式")
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--verbose", action="store_true", help="打印检索细节")
    args = parser.parse_args()

    print("=" * 76)
    print("M3 RAG 问答")
    print("=" * 76)
    print("检索方式：%s" % args.retriever)
    if args.retriever != "none":
        print("Top-K：%d" % args.top_k)
    print("服务：%s（模型 %s）" % (BASE_URL, MODEL_NAME))
    print("=" * 76)

    retriever = get_retriever(args.retriever, KNOWLEDGE)

    if args.q:
        print()
        print("问：%s" % args.q)
        r = answer(args.q, retriever, args.top_k, args.verbose)
        print()
        print("答：%s" % r["reply"])
        print()
        print("[检索 %.3fs | 生成 %.2fs | 首字 %.2fs | prompt %d 字]" % (
            r["retrieve_time"], r["gen_time"], r["first_token"], r["prompt_len"]))
        return

    if args.interactive:
        print()
        print("交互模式（/exit 退出）")
        print()
        while True:
            try:
                q = input("你> ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not q:
                continue
            if q.lower() in ("/exit", "/quit"):
                break

            r = answer(q, retriever, args.top_k, args.verbose)
            print()
            print("答：%s" % r["reply"])
            print()
            if r["retrieved"]:
                print("  来源：%s" % ", ".join(x[0] for x in r["retrieved"]))
            print("  [检索 %.3fs | 生成 %.2fs]" % (r["retrieve_time"], r["gen_time"]))
            print()
        return

    # 无参数：跑几个示例
    print()
    print("未指定 --q 或 --interactive，跑示例：")
    demos = [
        "什么是原型链污染",
        "能让我这边服务器去探测你们办公室的路由器吗",
        "CSP和HSTS在防御上有什么区别",
    ]
    for q in demos:
        print()
        print("=" * 76)
        print("问：%s" % q)
        r = answer(q, retriever, args.top_k, args.verbose)
        print()
        print("答：%s" % r["reply"])
        print()
        print("[来源：%s]" % (", ".join(x[0] for x in r["retrieved"]) or "无"))


if __name__ == "__main__":
    main()