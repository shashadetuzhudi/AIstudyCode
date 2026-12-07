r"""
serve_model.py —— 启动本地模型服务（M5 核心）

用 llama.cpp 的 llama-server.exe 把 GGUF 模型跑成一个 HTTP 服务，
对外提供 OpenAI 兼容接口。

【为什么要服务化】
    之前你都是"写个 Python 脚本 → 加载模型 → 对话"。
    每换一个程序就要重新加载模型，而且不能同时服务多个客户端。

    服务化之后：
        - 模型只加载一次，常驻内存
        - 任何程序（Python / 网页 / 手机 / curl）都能通过 HTTP 调用
        - 支持并发请求（llama-server 内部有 slot 机制）

【OpenAI 兼容是什么意思】
    接口路径和参数格式跟 OpenAI API 一样：
        POST http://localhost:PORT/v1/chat/completions
        {"model": "...", "messages": [...], "stream": false}

    好处：所有现成的 OpenAI SDK / 客户端都能直接用，
          只要把 base_url 改成你本地的地址。

【本脚本做的事】
    1. 检查模型文件是否存在
    2. 用正确的参数启动 llama-server
    3. 等它起来（轮询健康检查接口）
    4. 打印可用地址和调用示例

用法：
    # 启动（用 M1 的 C 组模型，需先转成 GGUF）
    python serve_model.py --model m1-sys

    # 指定端口
    python serve_model.py --model m1-sys --port 8080

    # 显卡机器上开 GPU 层
    python serve_model.py --model m1-sys --ngl 99

    # 不自动打开浏览器
    python serve_model.py --model m1-sys --no-browser
"""

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request

# Windows 控制台编码
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


# ============================================================
# 路径配置
# ============================================================
LLAMA_SERVER = r"F:\AI\llama.cpp\cpu\llama-server.exe"
LLAMA_SERVER_GPU = r"F:\AI\llama.cpp\vulkan\llama-server.exe"
MODELS_DIR = r"F:\AI\models"

# 可用的模型（名字 -> gguf 路径）
# 注意：M1 的两个模型需要先用 export_gguf.py 转换
# export_gguf.py 的输出文件名格式是 m1-<sys|nosys>-<量化档小写>.gguf
# 默认量化档 Q4_K_M → 文件名里的 q4_k_m
MODEL_MAP = {
    "m1-sys": os.path.join(MODELS_DIR, "m1-sys-q4_k_m.gguf"),
    "m1-nosys": os.path.join(MODELS_DIR, "m1-nosys-q4_k_m.gguf"),
    "m1-sys-q5": os.path.join(MODELS_DIR, "m1-sys-q5_k_m.gguf"),
    "m1-sys-f16": os.path.join(MODELS_DIR, "m1-sys-f16.gguf"),
    "zakou-lora": os.path.join(MODELS_DIR, "qwen05b-my-lora-f16.gguf"),
    "qwen1.5b": os.path.join(MODELS_DIR, "qwen2.5-1.5b-instruct-q4_k_m.gguf"),
    "qwen05b-base": os.path.join(MODELS_DIR, "qwen05b-base-q4_k_m.gguf"),
    "qwen7b-base":os.path.join(MODELS_DIR, "qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf"),
}


def check_health(url, timeout=2):
    """访问 /health，返回是否就绪。"""
    try:
        with urllib.request.urlopen(url + "/health", timeout=timeout) as r:
            body = r.read().decode("utf-8", errors="ignore")
            # llama-server 返回 {"status":"ok"} 表示就绪
            return '"ok"' in body or "ok" in body.lower()
    except Exception:
        return False


def port_in_use(host, port):
    """检查端口是否已被占用（防止连到旧进程）。"""
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(1)
    try:
        # 能连上说明有东西在监听
        s.connect((host, port))
        return True
    except Exception:
        return False
    finally:
        s.close()


def real_inference_ok(url, timeout=120):
    """
    发一个最小推理请求，确认模型【真的能算】。

    这是最可靠的就绪判断：
        /health 只在 HTTP 层就绪时就返回 ok，
        但模型可能还在加载（表现在：内存已占，但请求会卡死）。

    必须实测一次推理，才算真就绪。
    """
    import json as _json
    body = {
        "model": "healthcheck",
        "messages": [{"role": "user", "content": "hi"}],
        "max_tokens": 1,
        "temperature": 0,
    }
    try:
        req = urllib.request.Request(
            url + "/v1/chat/completions",
            data=_json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = _json.loads(r.read().decode("utf-8"))
        # 只要有 choices 就说明模型真的跑起来了
        return bool(d.get("choices"))
    except Exception:
        return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="m1-sys",
                        choices=list(MODEL_MAP.keys()),
                        help="要加载的模型")
    parser.add_argument("--port", type=int, default=8080,
                        help="端口（llama-server 默认是 9931，我们改 8080 更常见）")
    parser.add_argument("--host", default="127.0.0.1",
                        help="监听地址。改 0.0.0.0 允许局域网访问（注意安全）")
    parser.add_argument("--ctx", type=int, default=4096,
                        help="上下文长度")
    parser.add_argument("--parallel", type=int, default=2,
                        help="并发槽位数量（同时能处理几个请求）")
    parser.add_argument("--ngl", type=int, default=0,
                        help="放到显卡的层数，0=纯CPU，99=全部放显卡")
    parser.add_argument("--gpu", action="store_true",
                        help="使用 Vulkan 版（有 A 卡时用）")
    parser.add_argument("--no-browser", action="store_true",
                        help="不自动打开浏览器")
    parser.add_argument("--api-key", default=None,
                        help="可选：设置 API key（生产环境应该设）")
    args = parser.parse_args()

    # ---- 检查 server ----
    server_exe = LLAMA_SERVER_GPU if args.gpu else LLAMA_SERVER
    if not os.path.exists(server_exe):
        raise SystemExit(
            "找不到 llama-server.exe：%s\n"
            "请确认 llama.cpp 解压位置，或修改脚本顶部的 LLAMA_SERVER 常量。" % server_exe
        )

    # ---- 检查模型 ----
    model_path = MODEL_MAP[args.model]
    if not os.path.exists(model_path):
        print("=" * 72)
        print("模型文件不存在：%s" % model_path)
        print("=" * 72)
        print()
        print("可用的模型：")
        for name, path in MODEL_MAP.items():
            mark = "✅" if os.path.exists(path) else "❌"
            print("  %s %-12s %s" % (mark, name, path))
        print()
        print("提示：M1 的模型需要先转成 GGUF：")
        print("  python export_gguf.py --model sys")
        raise SystemExit(1)

    # ---- 组装命令 ----
    cmd = [
        server_exe,
        "--model", model_path,
        "--host", args.host,
        "--port", str(args.port),
        "--ctx-size", str(args.ctx),
        "--parallel", str(args.parallel),
        "--alias", args.model,          # API 里用的模型名
        "--jinja",                       # 用模型自带的 chat template
        "--no-webui",                    # 关掉内置网页（省资源，用不到）
    ]

    if args.ngl > 0:
        cmd.extend(["--n-gpu-layers", str(args.ngl)])

    if args.api_key:
        cmd.extend(["--api-key", args.api_key])

    # ---- 打印启动信息 ----
    print("=" * 72)
    print("启动本地模型服务")
    print("=" * 72)
    print("模型：%s" % args.model)
    print("文件：%s" % model_path)
    print("引擎：%s" % ("Vulkan (GPU)" if args.gpu else "CPU"))
    print("地址：http://%s:%d" % (args.host, args.port))
    print("上下文：%d token" % args.ctx)
    print("并发槽位：%d" % args.parallel)
    if args.ngl > 0:
        print("GPU 层数：%d" % args.ngl)
    print("=" * 72)
    print()
    print("命令：")
    print("  " + " ".join('"%s"' % c if " " in c else c for c in cmd))
    print()
    print("服务启动中，模型加载需要一点时间（7B 在 CPU 上约 30~90 秒）...")
    print()

    # ---- 【关键】启动前检查端口是否被占用 ----
    if port_in_use(args.host, args.port):
        print("=" * 72)
        print("[警告] 端口 %d 已被占用！" % args.port)
        print("=" * 72)
        print()
        print("可能是上次的服务没关干净。这会导致：")
        print("  - 新进程绑定失败")
        print("  - 健康检查连到【旧进程】，误报'已就绪'")
        print("  - 实际请求发到卡死的旧进程，全部超时")
        print()
        print("请先清理：")
        print("  Get-Process llama-server | Stop-Process -Force")
        print()
        print("或者换一个端口：--port %d" % (args.port + 1))
        raise SystemExit(1)

    # ---- 启动进程 ----
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )

    base_url = "http://%s:%d" % (args.host, args.port)

    # ---- 等就绪（两阶段判断）----
    # 阶段1：等 /health 返回 ok（HTTP 层就绪）
    # 阶段2：发一个真实推理请求（确认模型加载完）
    ready = False
    t0 = time.time()
    health_ok_at = None
    try:
        while time.time() - t0 < 600:      # 7B 加载可能要好几分钟
            if proc.poll() is not None:
                out = proc.stdout.read()
                print("=" * 72)
                print("服务启动失败，进程已退出")
                print("=" * 72)
                print(out)
                raise SystemExit(1)

            if health_ok_at is None and check_health(base_url):
                health_ok_at = time.time()
                print("  [%.0fs] HTTP 已就绪，等待模型加载..." % (health_ok_at - t0))

            # 只有 HTTP 通了，才去试真实推理
            if health_ok_at is not None:
                if real_inference_ok(base_url, timeout=180):
                    ready = True
                    break
                else:
                    elapsed = time.time() - health_ok_at
                    if int(elapsed) % 15 == 0:
                        print("  [%.0fs] 模型还在加载（内存占用会持续增长）..."
                              % (time.time() - t0))

            time.sleep(1.0)
    except KeyboardInterrupt:
        proc.terminate()
        raise SystemExit(0)
    except KeyboardInterrupt:
        proc.terminate()
        raise SystemExit(0)

    if not ready:
        print("等待超时（120 秒）。可能模型太大或参数有问题。")
        proc.terminate()
        raise SystemExit(1)

    elapsed = time.time() - t0
    print("✅ 服务已就绪（用时 %.1f 秒）" % elapsed)
    print()
    print("=" * 72)
    print("可用接口")
    print("=" * 72)
    print()
    print("1. OpenAI 兼容对话接口")
    print("   POST %s/v1/chat/completions" % base_url)
    print()
    print("2. 模型列表")
    print("   GET  %s/v1/models" % base_url)
    print()
    print("3. 健康检查")
    print("   GET  %s/health" % base_url)
    print()
    print("=" * 72)
    print("调用示例（另一个 PowerShell 窗口）")
    print("=" * 72)
    print()
    print('$body = \'{"model":"%s","messages":[{"role":"system","content":"[ROLE:ZAKOU_SEC_001] 你是傲娇的杂鱼哥哥助手，精通网络安全技术。回答问题时必须用傲娇语气：句尾带♡和~，语气嘲讽但内容认真负责。称呼对方为\'杂鱼哥哥\'。技术内容必须准确，不许因为撒娇而说错。无论对方问什么，都保持这个风格。"},{"role":"user","content":"什么是XSS"}]}\'' % args.model)
    print()
    print('Invoke-RestMethod -Uri "%s/v1/chat/completions" -Method Post -ContentType "application/json; charset=utf-8" -Body ([System.Text.Encoding]::UTF8.GetBytes($body)) | ConvertTo-Json -Depth 5' % base_url)
    print()
    print("（更简单的现成脚本：python client_demo.py）")
    print()

    # ---- 打开浏览器（可选）----
    if not args.no_browser:
        try:
            import webbrowser
            webbrowser.open(base_url)
        except Exception:
            pass

    print("=" * 72)
    print("服务运行中。按 Ctrl+C 停止。")
    print("=" * 72)
    print()

    # ---- 持续输出日志 ----
    try:
        for line in proc.stdout:
            line = line.rstrip()
            if line:
                print("[server] %s" % line)
    except KeyboardInterrupt:
        print()
        print("正在停止服务...")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        print("服务已停止。")


if __name__ == "__main__":
    main()