r"""
setup_check.py —— 环境检查（M10）

═══════════════════════════════════════════════════════════════════════════════
【跑实验前先跑这个】

    检查：
        ① M9 的 config.ini 存在且配好
        ② 网络能访问云端
        ③ 认证有效
        ④ 能真实推理
        ⑤ 现有脚本依赖齐全

═══════════════════════════════════════════════════════════════════════════════
【用法】

    python setup_check.py
"""

import os
import socket
import sys
import urllib.parse

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def check_item(name, ok, detail="", fix=""):
    """打印一项检查结果。"""
    mark = "✅" if ok else "❌"
    print("  %s %-28s %s" % (mark, name, detail))
    if not ok and fix:
        print("      → %s" % fix)
    return ok


def main():
    print("=" * 70)
    print("M10 环境检查")
    print("=" * 70)
    print()

    all_ok = True

    # ═══════════════════════════════════════════
    # 1. 配置文件
    # ═══════════════════════════════════════════
    print("【1. 配置文件】")

    cfg_path = os.path.abspath(
        os.path.join(HERE, "..", "..", "M9_Agent编排", "config.ini"))

    ok = os.path.exists(cfg_path)
    all_ok &= check_item(
        "config.ini 存在",
        ok,
        cfg_path if ok else "",
        "先完成 M9 的配置：见 ../M9_Agent编排/config.ini"
    )

    if not ok:
        print()
        print("=" * 70)
        print("❌ 缺少配置文件，无法继续")
        print("=" * 70)
        return 1

    print()

    # ═══════════════════════════════════════════
    # 2. 读取配置
    # ═══════════════════════════════════════════
    print("【2. 配置内容】")

    try:
        from llm_client import load_provider_config
        cfg = load_provider_config()
    except Exception as e:
        print("  ❌ 读取失败：%s" % e)
        return 1

    print("  ✅ provider:  %s" % cfg["provider"])
    print("  ✅ base_url:  %s" % cfg["base_url"])
    print("  ✅ model:     %s" % cfg["model"])

    has_key = bool(cfg["api_key"])
    all_ok &= check_item(
        "api_key 已配置",
        has_key,
        "已配置" if has_key else "未配置",
        "在 config.ini 的 [%s] 段填 api_key" % cfg["provider"]
    )
    print()

    # ═══════════════════════════════════════════
    # 3. 网络
    # ═══════════════════════════════════════════
    print("【3. 网络连通性】")

    parsed = urllib.parse.urlparse(cfg["base_url"])
    host = parsed.hostname
    port = parsed.port or (443 if parsed.scheme == "https" else 80)

    try:
        sock = socket.create_connection((host, port), timeout=5)
        sock.close()
        all_ok &= check_item("TCP %s:%d" % (host, port), True, "可达")
    except Exception as e:
        all_ok &= check_item(
            "TCP %s:%d" % (host, port), False, str(e)[:60],
            "检查网络/防火墙/DNS"
        )
    print()

    # ═══════════════════════════════════════════
    # 4. 三级健康检查
    # ═══════════════════════════════════════════
    print("【4. 健康检查（三级）】")

    try:
        from health_check import HealthChecker
        hc = HealthChecker()

        r1 = hc.check_network()
        check_item("第 1 级：网络", r1["ok"], r1["detail"][:50])

        r2 = hc.check_auth()
        check_item("第 2 级：认证", r2["ok"], r2["detail"][:50])

        r3 = hc.check_inference()
        check_item("第 3 级：真实推理", r3["ok"], r3["detail"][:50])

        level = 0
        if r1["ok"]:
            level = 1
            if r2["ok"]:
                level = 2
                if r3["ok"]:
                    level = 3

        all_ok &= (level == 3)

        print()
        print("  通过级别：%d / 3 %s" % (
            level, "✅" if level == 3 else "❌"))

    except Exception as e:
        print("  ❌ 健康检查失败：%s" % e)
        all_ok = False

    print()

    # ═══════════════════════════════════════════
    # 5. 依赖模块
    # ═══════════════════════════════════════════
    print("【5. 本地模块】")

    for mod in ["llm_client", "rate_limiter", "health_check",
                "fallback", "metrics"]:
        try:
            __import__(mod)
            check_item("%s.py" % mod, True)
        except Exception as e:
            check_item("%s.py" % mod, False, str(e)[:50])
            all_ok = False

    print()

    # ═══════════════════════════════════════════
    # 6. M9 模块（复用）
    # ═══════════════════════════════════════════
    print("【6. M9 模块（复用）】")

    m9 = os.path.abspath(os.path.join(HERE, "..", "..", "M9_Agent编排", "scripts"))
    for fn in ["result_io.py", "agent_core.py"]:
        p = os.path.join(m9, fn)
        check_item(fn, os.path.exists(p), p if os.path.exists(p) else "不存在")

    print()

    # ═══════════════════════════════════════════
    # 总结
    # ═══════════════════════════════════════════
    print("=" * 70)

    if all_ok:
        print("✅ 环境就绪，可以开始跑实验")
        print()
        print("下一步：")
        print("  python exp1_bench_concurrency.py --levels 1,2,4 --requests-per-level 3")
    else:
        print("❌ 环境有问题，先解决上面的 ❌ 项")

    print("=" * 70)

    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())