# M9 补充：切换到云端 API

> **目标**：把实验从本地 7B 换成阿里云百炼（DashScope）。
> **你只需要**：填一个 api_key。

---

## 一、三步搞定

### 第 1 步：填 API Key

**打开配置文件**：

```
M9_Agent编排
```

**找到 `[dashscope]` 段**，填 api_key：

```ini
[dashscope]
base_url = https://dashscope.aliyuncs.com/compatible-mode/v1
model = qwen-plus

# ★ 在这里填你的 API Key ★
api_key = sk-你的密钥

timeout = 120
```

**API Key 获取地址**：https://bailian.console.aliyun.com/?tab=model#/api-key

### 第 2 步：验证能否连通

```powershell
cd "M9_Agent编排"

& <LORA_LAB> switch_provider.py --provider dashscope
```

**期望输出**：

```
当前配置
  供应商：  dashscope
  地址：    https://dashscope.aliyuncs.com/compatible-mode/v1
  模型：    qwen-plus
  API Key： sk-abc***xyz（已配置）

检查服务
  ✅ 云端可用：dashscope / qwen-plus

跑测试题
  [S1] 查一下《葬送的芙莉莲》的制作公司
  回答：...
  步数：2  工具调用：1  耗时：2.1 秒
  ...
  ✅ 全部正确，可以跑完整实验了
```

### 第 3 步：跑完整实验

**每个脚本都支持 `--provider`**：

```powershell
# 云端
& <LORA_LAB> exp1_native_multistep.py --provider dashscope

# 本地（对比用）
& <LORA_LAB> exp1_native_multistep.py --provider local
```

**不加参数就用 config.ini 里 `[settings]` 的 `default_provider`。**

---

## 二、配置文件说明

### 结构

```ini
[settings]
default_provider = local          # 默认用哪个

[local]
base_url = http://127.0.0.1:8083/v1
model = local-7b
api_key =                          # 本地不需要
timeout = 300

[dashscope]
base_url = https://dashscope.aliyuncs.com/compatible-mode/v1
model = qwen-plus
api_key =                          # ★ 填这里
timeout = 120

[experiment]
max_steps = 10
max_repeat = 2
max_no_progress = 2
temperature = 0.1
max_tokens = 400
```

### 模型怎么选

| 模型 | 特点 | 适合 |
|---|---|---|
| **qwen-plus** | 性价比高 | **推荐，本实验够用** |
| qwen-max | 最强 | 复杂推理，但贵 |
| qwen-turbo | 最快最便宜 | 简单任务 |
| **qwen2.5-7b-instruct** | **对应你本地 7B** | **公平对比用这个** |

**如果你想和本地做严格对比**，用 `qwen2.5-7b-instruct`——**同一个模型的云端版**。

**如果想看"更强的模型能好多少"**，用 `qwen-plus` 或 `qwen-max`。

---

## 三、两个供应商的差异

### 关键差异

| | 本地 llama-server | 阿里云 DashScope |
|---|---|---|
| **API 端点** | `http://127.0.0.1:8083/v1` | `https://dashscope.aliyuncs.com/compatible-mode/v1` |
| **认证** | 无 | **`Authorization: Bearer sk-xxx`** |
| **模型名** | 任意（被忽略） | **必须正确**（qwen-plus 等） |
| **速度** | 10~30 秒/步 | **1~3 秒/步** |
| **成本** | 免费 | 按 token 计费 |
| **上下文** | 2048（你的配置） | **更大**（128K+） |

### 好消息：接口完全兼容

**DashScope 提供了 OpenAI 兼容模式**，所以：

```python
# 本地
body = {"model": "local-7b", "messages": [...]}
req = Request("http://127.0.0.1:8083/v1/chat/completions", ...)

# 云端
body = {"model": "qwen-plus", "messages": [...]}
req = Request("https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
              headers={"Authorization": "Bearer sk-xxx"}, ...)
```

**除了地址和认证头，其余完全一样。**

**`tool_calls` 的返回格式也一样**——所以 M9 的代码不用改。

---

## 四、代码改了什么

### 1. 新增 `config.ini`

**把硬编码的地址、模型名、key 都外置了。**

### 2. `agent_core.py` 加了配置加载

```python
def load_config(provider=None):
    """读 config.ini，返回指定 provider 的配置。"""
    cfg = configparser.ConfigParser()
    cfg.read(CONFIG_PATH, encoding="utf-8")

    if provider is None:
        provider = cfg.get("settings", "default_provider", fallback="local")

    return {
        "provider": provider,
        "base_url": cfg.get(provider, "base_url"),
        "model": cfg.get(provider, "model"),
        "api_key": cfg.get(provider, "api_key", fallback=""),
        "timeout": cfg.getint(provider, "timeout", fallback=180),
        "experiment": {...},
    }
```

### 3. `call_model()` 支持 api_key

```python
headers = {"Content-Type": "application/json"}
if key:
    headers["Authorization"] = "Bearer " + key      # ← 云端需要
```

**本地时 key 为空，不加这个头，行为和原来一样。**

### 4. 新增 `check_service()`

**本地**：访问 `/health`
**云端**：发一个最小请求验证

```python
def check_service(provider=None):
    cfg = load_config(provider)

    if cfg["provider"] == "local":
        # 查 /health
        ...
    else:
        # 发一个 max_tokens=5 的请求
        call_model([{"role": "user", "content": "hi"}], max_tokens=5, ...)
```

**为什么要分开**：云端没有 `/health` 端点。

### 5. 六个实验脚本支持 `--provider`

```powershell
python exp1_native_multistep.py --provider dashscope
python exp2_react_loop.py --provider dashscope
python exp3_sub_agent.py --provider dashscope
python exp3b_sub_agent_scale.py --provider dashscope
python exp4_deadloop.py --provider dashscope
python exp5_full_agent.py --provider dashscope
```

### 6. 新增 `switch_provider.py`

**专门用来验证配置和对比**。

---

## 五、对比实验怎么做

### 一条命令跑对比

```powershell
& <LORA_LAB> switch_provider.py --compare
```

**会依次测本地和云端**，输出：

```
对比结果

供应商          模型        正确题数      平均步数      平均耗时
────────────────────────────────────────────────────────────
local          local-7b    2/2          2.0          14.7 秒
dashscope      qwen-plus   2/2          2.0          2.1 秒

（如果某个不可用，会显示原因）
```

### 完整的对比应该这样跑

**同一个实验，两个供应商各跑一遍**：

```powershell
# 本地
& <LORA_LAB> exp1_native_multistep.py --provider local

# 云端
& <LORA_LAB> exp1_native_multistep.py --provider dashscope
```

**结果文件会互相覆盖**（`结果/exp1_native.json`）。

**建议：跑完先改个名字**：

```powershell
# 跑完云端后重命名
Move-Item "结果\exp1_native.json" "结果\exp1_native_dashscope.json"
```

---

## 六、可能遇到的问题

### 问题 1：API Key 无效

```
RuntimeError: HTTP 401（dashscope / qwen-plus）：
{"error": {"message": "Invalid API-key provided.", "type": "invalid_request_error"}}
```

**检查**：

1. key 是否完整复制（没有多余空格）
2. key 是否在有效期内
3. 百炼控制台里该 key 是否被禁用

### 问题 2：模型名不对

```
RuntimeError: HTTP 400（dashscope / qwen-plus）：
{"error": {"message": "Model not exist."}}
```

**检查模型名**：

| 正确 | 错误 |
|---|---|
| `qwen-plus` | `qwen_plus` / `Qwen-Plus` |
| `qwen-max` | `qwen_max` |
| `qwen-turbo` | `qwen_turbo` |
| `qwen2.5-7b-instruct` | `qwen2.5-7B-Instruct`（大小写） |

**完整模型列表**：https://help.aliyun.com/zh/model-studio/getting-started/models

### 问题 3：额度用完

```
HTTP 429：{"error": {"message": "You exceeded your current quota"}}
```

**去百炼控制台看剩余额度。**

### 问题 4：连接超时

```
RuntimeError: 连接失败（dashscope / qwen-plus）：...
```

**检查**：

1. 网络能否访问 `dashscope.aliyuncs.com`
2. 公司网络是否限制了外网

**测试命令**：

```powershell
Test-NetConnection dashscope.aliyuncs.com -Port 443
```

### 问题 5：云端不支持某些工具调用格式

**可能性不大**——DashScope 完全兼容 OpenAI 的 `tools` 格式。

**但如果遇到**，检查：

```python
# 你的工具定义格式
{"type": "function", "function": {"name": ..., "description": ..., "parameters": {...}}}
```

**这是标准格式，云端应该支持。**

---

## 七、成本估算

### 本实验的 token 消耗

**一个 Agent 任务（2~4 步）**：

```
每次调用：输入约 600 token（system + 工具 + 历史），输出约 100 token
4 步 = 4 × 700 = 2,800 token
```

**5 个任务 ≈ 14,000 token**

### 各模型价格（2026 年参考）

| 模型 | 输入价 | 输出价 | 5 个任务成本 |
|---|---|---|---|
| qwen-turbo | 0.3 元/百万 | 0.6 元/百万 | **约 0.01 元** |
| qwen-plus | 0.8 元/百万 | 2 元/百万 | **约 0.02 元** |
| qwen-max | 20 元/百万 | 60 元/百万 | **约 0.5 元** |

**跑完 M9 全部实验，成本不到 1 元。**

**（价格随官方调整，以控制台为准）**

---

## 八、什么时候该用云端

### 用云端的场景

| 场景 | 理由 |
|---|---|
| **想验证"更大模型效果"** | 本地跑不动 32B |
| **需要长上下文** | 云端 128K，本地 2048 |
| **需要速度** | 云端 1~3 秒，本地 10~30 秒 |
| **做多步 Agent** | 速度快 10 倍，体验完全不同 |

### 继续用本地的场景

| 场景 | 理由 |
|---|---|
| **学习原理** | 能看到 llama-server 的日志 |
| **离线环境** | 不需要网络 |
| **完全免费** | 无 token 成本 |
| **数据不出本机** | 隐私 |

### 我的建议

> **两个都跑一遍，对比才有意义。**
>
> **本地能理解原理（看到每条请求），云端能看到"性能上限"。**

---

## 九、一个值得做的实验

**用云端跑 M9 的 exp1，看能好多少**：

| | 本地 7B | 云端 qwen-plus |
|---|---|---|
| T1~T4 | 2 步 | ? |
| **T5（三作品比较）** | **4 步** | **可能 2 步** |
| 总耗时 | 86 秒 | ? |

**如果云端用更少步数完成同样任务**，说明它的"规划能力"更强。

**这是个很直观的对比。**

---

## 十、快速命令清单

```powershell
# 进目录
cd "M9_Agent编排"

# 1. 验证配置
& <LORA_LAB> switch_provider.py --provider dashscope

# 2. 两个都测，做对比
& <LORA_LAB> switch_provider.py --compare

# 3. 跑完整实验
& <LORA_LAB> exp1_native_multistep.py --provider dashscope
& <LORA_LAB> exp2_react_loop.py --provider dashscope
& <LORA_LAB> exp3_sub_agent.py --provider dashscope
& <LORA_LAB> exp4_deadloop.py --provider dashscope
& <LORA_LAB> exp5_full_agent.py --provider dashscope
```

**不加 `--provider` 时，用 config.ini 里 `[settings]` 的 `default_provider`。**

**结果文件会自动加后缀**：

```
结果/
├── exp1_native_local.json          ← 本地跑
├── exp1_native_dashscope.json      ← 云端跑
└── ...
```

---

## 十一、云端实测结果

### 全部跑通（六个实验）

| 实验 | 本地 7B | 云端 qwen-plus |
|---|---|---|
| **exp1 原生多步** | 5/5 | **4/5** |
| **exp2 ReAct** | 4/5 | **4/5** |
| **exp4 防死循环** | 0/3 死循环 | **0/3** |
| **exp5 完整 Agent** | 3/4 答案 | **4/4** ✅ |

### 明细

**exp1（云端）**：

| 任务 | 步数 | 得分 |
|---|---|---|
| T1（算数+时间） | 2 | **50%** |
| T2~T5 | 2~3 | 100% |

**T1 只有 50%**：和本地一样，模型调了计算器但漏了时间查询。

**这题在两种架构下都容易漏**——因为它是"顺带"的第二个需求。

**exp5（云端）**：**4/4 全对**（本地只有 3/4，漏了年龄计算）。

**说明更强的模型在"按指令做事"上更可靠。**

### 速度对比

| 实验 | 本地耗时 | 云端耗时 | 加速 |
|---|---|---|---|
| exp1（5 任务） | 86 秒 | **约 15 秒** | **5.7 倍** |
| exp3b（大任务） | 164 秒 | 约 25 秒 | **6.5 倍** |

---

## 十二、debug 记录（改造过程中遇到的问题）

### 问题 1：`NameError: name 'args' is not defined`

**现象**：

```
File "exp2_react_loop.py", line 213, in main
    _PROVIDER = args.provider
NameError: name 'args' is not defined
```

**原因**：

批量改造脚本假设每个 `main()` 里都有 argparse，但这几个脚本**原本没有**（它们是直接 `def main():` 开头）。

改造时插入了 `_PROVIDER = args.provider`，但没插入 `args = parser.parse_args()`。

**修法**：在每个 main 开头补 argparse：

```python
def main():
    global _PROVIDER

    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", default=None,
                        help="local / dashscope（默认读 config.ini）")
    args = parser.parse_args()
    _PROVIDER = args.provider
```

**教训**：**批量改造脚本要做"幂等检查"** —— 检查目标前提（是否有 argparse）再插入。

### 问题 2：结果文件名不区分 provider

**现象**：本地跑完再跑云端，`exp1_native.json` 被覆盖，分不清哪个是哪个。

**修法**：

```python
_eff_provider = _PROVIDER or load_config()["provider"]
_suffix = "_" + _eff_provider
out = os.path.join(out_dir, "exp1_native%s.json" % _suffix)
```

**结果**：

```
exp1_native_local.json
exp1_native_dashscope.json
```

### 问题 3：`NameError: name 'load_config' is not defined`

**原因**：加了 `load_config()` 调用但没 import。

**修法**：import 行补上。

**这个错误暴露了一个问题**：批量改动后必须**逐个实际运行验证**，光看语法检查不够。

### 问题 4：config.ini 格式错误

**现象**：

```
configparser.MissingSectionHeaderError:
File contains no section headers.
line: 10
'default_provider = local'
```

**原因**：`default_provider` 写在所有 `[section]` 之前，configparser 要求所有键必须在段里。

**修法**：加一个 `[settings]` 段。

```ini
[settings]
default_provider = local
```

**教训**：**INI 文件的第一行不能是键值对，必须是段名或注释。**
---

## 附：文件清单

| 文件 | 作用 |
|---|---|
| **`config.ini`** | **配置文件（填 api_key）** |
| `scripts/agent_core.py` | 加了 `load_config()` 和 `check_service()` |
| **`scripts/switch_provider.py`** | **验证配置 + 对比** |
| `scripts/exp1~exp5` | 都支持 `--provider` |
