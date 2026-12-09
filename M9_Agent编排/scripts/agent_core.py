r"""
agent_core.py —— Agent 核心（M9）

═══════════════════════════════════════════════════════════════════════════════
【这个文件做什么】

    提供 Agent 的基础设施：
        ① 循环（调模型 → 执行工具 → 回填结果）
        ② 三层防护（最大步数 / 重复检测 / 无进展检测）
        ③ 统计（步数、token、耗时）

    不包含具体任务逻辑——那是各个 exp 脚本的事。

═══════════════════════════════════════════════════════════════════════════════
【三层防护的原理】

    ① 最大步数（硬限制）
       最简单的兜底。超过就停。

    ② 重复检测
       同一工具 + 同一参数调两次 = 一定死循环。

    ③ 无进展检测
       结果和上次一模一样，说明这条路走不通。

═══════════════════════════════════════════════════════════════════════════════
【用法】

    from agent_core import AgentGuard, call_model, fake_execute

    guard = AgentGuard(max_steps=10)

    for step in range(guard.max_steps):
        result = call_model(messages, tools)
        if result["finish_reason"] != "tool_calls":
            break

        for tc in result["tool_calls"]:
            obs = fake_execute(tc["name"], tc["args"])
            ok, reason = guard.check(step, tc, obs)
            if not ok:
                print("停止：%s" % reason)
                break
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request


if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


# ═══════════════════════════════════════════════════════════════════════════
# 配置加载
# ═══════════════════════════════════════════════════════════════════════════
HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.abspath(os.path.join(HERE, "..", "config.ini"))


def load_config(provider=None):
    """
    读 config.ini，返回指定 provider 的配置。

    Args:
        provider: "local" / "dashscope" / None（用 default_provider）

    Returns:
        {
            "provider": str,
            "base_url": str,      # 不含 /chat/completions
            "model": str,
            "api_key": str,
            "timeout": int,
            "experiment": {...},
        }
    """
    import configparser

    cfg = configparser.ConfigParser()
    if not os.path.exists(CONFIG_PATH):
        raise FileNotFoundError(
            "找不到配置文件：%s\n"
            "请复制 config.ini 并填好 api_key" % CONFIG_PATH
        )

    cfg.read(CONFIG_PATH, encoding="utf-8")

    # 决定用哪个 provider
    if provider is None or not provider.strip():
        plain = (provider or "").strip().lower()
        if plain in ("local", "dashscope"):
            provider = plain
        else:
            # 从 [settings] 读
            if cfg.has_section("settings"):
                provider = cfg.get("settings", "default_provider", fallback="local").strip()
            else:
                provider = "local"

    if not provider:
        provider = "local"

    if not cfg.has_section(provider):
        avail = [s for s in cfg.sections() if s != "experiment"]
        raise ValueError(
            "配置文件中没有 [%s] 段。可用的：%s" % (provider, ", ".join(avail))
        )

    base_url = cfg.get(provider, "base_url", fallback="").strip().rstrip("/")
    model = cfg.get(provider, "model", fallback="").strip()
    api_key = cfg.get(provider, "api_key", fallback="").strip()
    timeout = cfg.getint(provider, "timeout", fallback=180)

    if not base_url:
        raise ValueError("[%s] 的 base_url 为空" % provider)

    if not model:
        raise ValueError("[%s] 的 model 为空" % provider)

    # 云端必须填 key
    if provider != "local" and not api_key:
        raise ValueError(
            "[%s] 需要 api_key，但配置里是空的。\n"
            "请打开 %s 填写 api_key" % (provider, CONFIG_PATH)
        )

    # 实验参数
    exp = {}
    if cfg.has_section("experiment"):
        exp = {
            "max_steps": cfg.getint("experiment", "max_steps", fallback=10),
            "max_repeat": cfg.getint("experiment", "max_repeat", fallback=2),
            "max_no_progress": cfg.getint("experiment", "max_no_progress", fallback=2),
            "temperature": cfg.getfloat("experiment", "temperature", fallback=0.1),
            "max_tokens": cfg.getint("experiment", "max_tokens", fallback=400),
        }

    return {
        "provider": provider,
        "base_url": base_url,
        "model": model,
        "api_key": api_key,
        "timeout": timeout,
        "experiment": exp,
    }


# 默认配置（向后兼容：老的脚本 import BASE_URL 还能用）
try:
    _DEFAULT = load_config()
    BASE_URL = _DEFAULT["base_url"].rsplit("/v1", 1)[0]
    DEFAULT_MODEL = _DEFAULT["model"]
    DEFAULT_API_KEY = _DEFAULT["api_key"]
    DEFAULT_TIMEOUT = _DEFAULT["timeout"]
except Exception:
    # 配置有问题时不阻塞 import，等真正调用时报错
    BASE_URL = "http://127.0.0.1:8083"
    DEFAULT_MODEL = "local-7b"
    DEFAULT_API_KEY = ""
    DEFAULT_TIMEOUT = 180


# ═══════════════════════════════════════════════════════════════════════════
# 服务检查
# ═══════════════════════════════════════════════════════════════════════════
def check_service(provider=None, verbose=True):
    """
    检查模型服务是否可用。

    本地：访问 /health
    云端：发一个最小请求

    Returns:
        (是否可用, 说明文字)
    """
    try:
        cfg = load_config(provider)
    except Exception as e:
        return False, str(e)

    p = cfg["provider"]

    if p == "local":
        # 本地：查 /health
        try:
            health_url = cfg["base_url"].replace("/v1", "") + "/health"
            with urllib.request.urlopen(health_url, timeout=5) as r:
                body = r.read().decode("utf-8", errors="ignore")
            if '"ok"' in body or "ok" in body.lower():
                return True, "本地服务在线：%s" % cfg["base_url"]
            return False, "本地服务响应异常：%s" % body[:100]
        except Exception as e:
            return False, (
                "本地服务不可达：%s\n"
                "先启动：serve_model.py --model qwen7b-base --port 8083 --ctx 4096\n"
                "错误：%s" % (cfg["base_url"], e)
            )

    # 云端：发一个最小请求
    try:
        r = call_model(
            [{"role": "user", "content": "hi"}],
            tools=None,
            max_tokens=5,
            provider=p,
        )
        return True, "云端可用：%s / %s" % (p, cfg["model"])
    except Exception as e:
        return False, "云端调用失败：%s" % str(e)[:300]


# ═══════════════════════════════════════════════════════════════════════════
# 三层防护
# ═══════════════════════════════════════════════════════════════════════════
class AgentGuard:
    """
    Agent 的防护栏。

    三种检查：
        · 最大步数
        · 同一调用重复次数
        · 连续无进展次数
    """

    def __init__(self, max_steps=10, max_repeat=2, max_no_progress=2):
        """
        Args:
            max_steps:        最大步数
            max_repeat:       同一 (工具,参数) 最多重复几次
            max_no_progress:  连续几次结果相同就停
        """
        self.max_steps = max_steps
        self.max_repeat = max_repeat
        self.max_no_progress = max_no_progress

        self.seen_calls = {}       # (name, args) → 次数
        self.last_obs = None
        self.no_progress = 0

        self.stop_reason = None
        self.triggered = []        # 记录触发了哪条规则

    def check(self, step, action, observation):
        """
        每步检查。

        Args:
            step:        当前是第几步（从 0 开始）
            action:      {"name": ..., "args": ...}
            observation: 工具返回的字符串

        Returns:
            (是否继续, 停止原因)
        """
        # ---- ① 最大步数 ----
        if step >= self.max_steps:
            self.stop_reason = "MAX_STEPS"
            self.triggered.append("max_steps")
            return False, "达到最大步数 %d" % self.max_steps

        # ---- ② 重复检测 ----
        key = (action.get("name", ""), action.get("args", ""))
        self.seen_calls[key] = self.seen_calls.get(key, 0) + 1
        if self.seen_calls[key] > self.max_repeat:
            self.stop_reason = "REPEAT"
            self.triggered.append("repeat")
            return False, "同一调用重复 %d 次：%s" % (
                self.seen_calls[key], action.get("name"))

        # ---- ③ 无进展检测 ----
        if self.last_obs is not None and observation == self.last_obs:
            self.no_progress += 1
            if self.no_progress >= self.max_no_progress:
                self.stop_reason = "NO_PROGRESS"
                self.triggered.append("no_progress")
                return False, "连续 %d 次结果相同" % self.no_progress
        else:
            self.no_progress = 0
        self.last_obs = observation

        return True, None

    def summary(self):
        """防护统计。"""
        return {
            "triggered": self.triggered,
            "stop_reason": self.stop_reason,
            "unique_calls": len(self.seen_calls),
        }


# ═══════════════════════════════════════════════════════════════════════════
# 调模型
# ═══════════════════════════════════════════════════════════════════════════
def call_model(messages, tools=None, max_tokens=None, temperature=None,
               base_url=None, timeout=None, model=None, api_key=None,
               provider=None):
    """
    调模型（支持本地和云端）。

    Args:
        messages:    对话历史
        tools:       工具定义列表（None 表示不带工具）
        max_tokens:  输出上限（默认读配置）
        temperature: 温度（默认读配置）
        base_url:    覆盖配置里的地址
        timeout:     覆盖配置里的超时
        model:       覆盖配置里的模型名
        api_key:     覆盖配置里的 key
        provider:    指定用哪套配置（local / dashscope）

    Returns:
        {
            "content": str,
            "tool_calls": [{"name": ..., "args": ..., "id": ...}],
            "finish_reason": str,
            "elapsed": float,
            "provider": str,
            "model": str,
        }
    """
    cfg = load_config(provider)

    url = (base_url or cfg["base_url"]).rstrip("/") + "/chat/completions"
    model_name = model or cfg["model"]
    key = api_key if api_key is not None else cfg["api_key"]
    to = timeout or cfg["timeout"]

    exp = cfg.get("experiment", {})
    max_tok = max_tokens if max_tokens is not None else exp.get("max_tokens", 400)
    temp = temperature if temperature is not None else exp.get("temperature", 0.1)

    body = {
        "model": model_name,
        "messages": messages,
        "temperature": temp,
        "max_tokens": max_tok,
    }
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"

    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key

    req = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )

    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=to) as r:
            d = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")
        raise RuntimeError(
            "HTTP %d（%s / %s）：%s" % (
                e.code, cfg["provider"], model_name, err_body[:400])
        ) from None
    except urllib.error.URLError as e:
        raise RuntimeError(
            "连接失败（%s / %s）：%s\n"
            "检查：① 网络 ② base_url 是否正确 ③ 本地服务是否启动" % (
                cfg["provider"], model_name, e)
        ) from None
    elapsed = time.time() - t0

    choice = d["choices"][0]
    msg = choice["message"]

    # 统一 tool_calls 格式（OpenAI 格式 → 简化格式）
    raw_tcs = msg.get("tool_calls") or []
    tool_calls = []
    for tc in raw_tcs:
        fn = tc.get("function", {})
        tool_calls.append({
            "name": fn.get("name", ""),
            "args": fn.get("arguments", "{}"),
            "id": tc.get("id", "call_%d" % len(tool_calls)),
        })

    return {
        "content": (msg.get("content") or "").strip(),
        "tool_calls": tool_calls,
        "finish_reason": choice.get("finish_reason", ""),
        "elapsed": elapsed,
        "provider": cfg["provider"],
        "model": model_name,
    }


# ═══════════════════════════════════════════════════════════════════════════
# 假的工具执行（实验用，不调真实工具）
# ═══════════════════════════════════════════════════════════════════════════
def fake_execute(name, args_str):
    """
    模拟执行工具，返回假数据。

    实验重点是"Agent 的编排逻辑"，不是"工具的真实功能"。
    所以用假数据，保证可重复。
    """
    try:
        args = json.loads(args_str) if isinstance(args_str, str) and args_str.strip() else {}
    except Exception:
        args = {}

    if name == "search_knowledge":
        q = args.get("query", "")

        # 简单映射：查询关键词 → 假结果
        db = {
            "芙莉莲": {"company": "Madhouse", "year": 2023, "episodes": 28},
            "孤独摇滚": {"company": "CloverWorks", "year": 2022, "episodes": 12},
            "进击的巨人": {"company": "WIT STUDIO / MAPPA", "year": 2013, "episodes": 87},
            "咒术回战": {"company": "MAPPA", "year": 2020, "episodes": 47},
            "鬼灭之刃": {"company": "ufotable", "year": 2019, "episodes": 55},
        }

        for key, info in db.items():
            if key in q:
                return json.dumps({
                    "found": True,
                    "title": key,
                    **info,
                }, ensure_ascii=False)

        return json.dumps({"found": False, "message": "知识库中没有找到相关内容"},
                          ensure_ascii=False)

    if name == "calculator":
        expr = args.get("expression", "0")
        try:
            allowed = set("0123456789+-*/().% ")
            if all(c in allowed for c in expr):
                r = eval(expr, {"__builtins__": {}}, {})
                return json.dumps({"expression": expr, "result": r}, ensure_ascii=False)
        except Exception:
            pass
        return json.dumps({"error": "计算失败"}, ensure_ascii=False)

    if name == "get_time":
        from datetime import datetime
        now = datetime.now()
        return json.dumps({
            "datetime": now.strftime("%Y-%m-%d %H:%M:%S"),
            "weekday": ["周一", "周二", "周三", "周四", "周五", "周六", "周日"][now.weekday()],
        }, ensure_ascii=False)

    if name == "get_weather":
        city = args.get("city", "")
        return json.dumps({
            "city": city, "weather": "晴", "temp": "25°C",
        }, ensure_ascii=False)

    return json.dumps({"error": "未知工具：%s" % name}, ensure_ascii=False)


# ═══════════════════════════════════════════════════════════════════════════
# 工具定义（实验用的一小组）
# ═══════════════════════════════════════════════════════════════════════════
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_knowledge",
            "description": (
                "检索动漫知识库，返回动漫的制作公司、播出年份、集数。"
                "知识库包含：芙莉莲、孤独摇滚、进击的巨人、咒术回战、鬼灭之刃。"
                "适用：问某部动漫的制作公司、年份、集数。"
                "不适用：数学计算、查时间。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "检索关键词，如 芙莉莲"}
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calculator",
            "description": "计算数学表达式。适用：数学题、年份差。不适用：查资料。",
            "parameters": {
                "type": "object",
                "properties": {
                    "expression": {"type": "string", "description": "表达式，如 2026-2023"}
                },
                "required": ["expression"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_time",
            "description": "获取当前时间。适用：问几点。不适用：计算、查资料。",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
]


# ═══════════════════════════════════════════════════════════════════════════
# 一个通用的 Agent 循环（原生 tool_calls 版）
# ═══════════════════════════════════════════════════════════════════════════
def run_agent(question, tools=None, max_steps=10, verbose=True,
              guard=None, max_tokens=None, provider=None):
    """
    跑一个 Agent 循环（原生 tool_calls 方式）。

    Args:
        question:  用户问题
        tools:     工具列表（默认用 TOOLS）
        max_steps: 最大步数
        verbose:   是否打印过程
        provider:  local / dashscope（默认读配置）

    Returns:
        {
            "answer": str,
            "steps": int,
            "tool_calls": [...],
            "elapsed": float,
            "stopped_by": str or None,
        }
    """
    tools = tools or TOOLS
    guard = guard or AgentGuard(max_steps=max_steps)

    messages = [{"role": "user", "content": question}]
    all_calls = []
    t_start = time.time()
    answer = None
    stopped_by = None
    provider_used = None
    model_used = None

    for step in range(max_steps):
        if verbose:
            print()
            print("  ── 第 %d 步 ──" % (step + 1))

        result = call_model(messages, tools=tools, max_tokens=max_tokens,
                            provider=provider)
        provider_used = result.get("provider")
        model_used = result.get("model")

        # 答完了
        if result["finish_reason"] != "tool_calls" or not result["tool_calls"]:
            answer = result["content"]
            if verbose:
                print("  [完成] %s" % answer[:100])
            break

        # 有工具调用
        if verbose:
            print("  [调用] %s" % ", ".join(
                "%s(%s)" % (tc["name"], tc["args"][:40]) for tc in result["tool_calls"]))

        # 把 assistant 的调用加入历史
        messages.append({
            "role": "assistant",
            "content": result["content"],
            "tool_calls": [
                {
                    "id": tc["id"],
                    "type": "function",
                    "function": {"name": tc["name"], "arguments": tc["args"]},
                }
                for tc in result["tool_calls"]
            ],
        })

        # 执行
        for tc in result["tool_calls"]:
            obs = fake_execute(tc["name"], tc["args"])

            if verbose:
                print("         → %s" % obs[:80])

            all_calls.append({
                "name": tc["name"],
                "args": tc["args"],
                "result": obs,
            })

            # 防护检查
            ok, reason = guard.check(step, {"name": tc["name"], "args": tc["args"]}, obs)
            if not ok:
                stopped_by = reason
                if verbose:
                    print("  [防护] ⛔ %s" % reason)
                break

            messages.append({
                "role": "tool",
                "tool_call_id": tc["id"],
                "content": obs,
            })

        if stopped_by:
            break

    return {
        "answer": answer or "（未完成）",
        "steps": step + 1 if "step" in dir() else 0,
        "tool_calls": all_calls,
        "elapsed": round(time.time() - t_start, 2),
        "stopped_by": stopped_by,
        "guard": guard.summary(),
        "provider": provider_used,
        "model": model_used,
    }


# ═══════════════════════════════════════════════════════════════════════════
# 自测
# ═══════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    print("=" * 70)
    print("agent_core 自测（不调模型）")
    print("=" * 70)
    print()

    # ---- 测三层防护 ----
    print("【防护测试】")
    print()

    # 场景 1：重复调用
    print("场景 1：同一调用重复 3 次")
    g = AgentGuard(max_steps=10, max_repeat=2)
    for i in range(5):
        ok, reason = g.check(i, {"name": "search", "args": '{"q":"x"}'}, "same result")
        print("  第 %d 次：%s %s" % (i + 1, "继续" if ok else "停止", reason or ""))
        if not ok:
            break
    print()

    # 场景 2：无进展
    print("场景 2：不同参数但结果相同")
    g = AgentGuard(max_steps=10, max_no_progress=2)
    for i in range(5):
        ok, reason = g.check(i, {"name": "search", "args": '{"q":"%d"}' % i}, "same result")
        print("  第 %d 次：%s %s" % (i + 1, "继续" if ok else "停止", reason or ""))
        if not ok:
            break
    print()

    # 场景 3：最大步数
    print("场景 3：最大步数 3")
    g = AgentGuard(max_steps=3)
    for i in range(5):
        ok, reason = g.check(i, {"name": "search", "args": '{"q":"%d"}' % i}, "result %d" % i)
        print("  第 %d 次：%s %s" % (i + 1, "继续" if ok else "停止", reason or ""))
        if not ok:
            break
    print()

    # ---- 测假工具 ----
    print("【假工具测试】")
    print()
    for name, args in [
        ("search_knowledge", '{"query": "芙莉莲"}'),
        ("calculator", '{"expression": "2026-2023"}'),
        ("get_time", '{}'),
        ("search_knowledge", '{"query": "不存在的动漫"}'),
    ]:
        r = fake_execute(name, args)
        print("  %-18s %s" % (name, r[:70]))
    print()

    print("=" * 70)
    print("自测完成")
    print("=" * 70)
    print()
    print("下一步：跑实验")
    print("  python exp1_native_multistep.py")