# M4 · 工具调用

问一个问题：**让模型调用工具，难点在调用本身，还是在别的地方？**

## 结论

**调用本身很简单，难点在上下文。**

| 测试 | 结果 |
|---|---|
| 工具选对（16 题） | 16/16（100%） |
| 过度调用率 | 0% |
| 漏调率 | 0% |
| 故障时编造率 | 0%（4 次工具失败，3 次诚实说明） |
| 死循环 | 0/5 |
| 并行调用 | ✅（一次发 3 个 tool_calls） |

三方案对比：

| 方案 | 准确率 | 平均延迟 |
|---|---|---|
| 纯模型 | 70% | 19.3s |
| 强制 RAG | 73% | 15.3s |
| **工具调用** | **87%** | 37.4s |

工具调用最准（+14 个百分点），也最慢（2.4 倍）——它多做了"查询改写"这一步。

## 工具定义要花多少上下文

| 工具数 | 占用 token | 占 2048 上下文 |
|---|---|---|
| 4 个 | 562 | 27% |
| 10 个 | 1,405 | **69%** |
| 20 个 | 2,810 | 超 |
| 100 个 | 14,050 | 686% |

用户说句"早上好"，2 个 token，实际发出去的请求是 604 个 token，**放大 282 倍**。

## 文件

| 文件 | 作用 |
|---|---|
| `scripts/tools.py` | **工具定义（JSON Schema）+ 执行器** |
| `scripts/tool_loop.py` | **调用循环**：轮次控制、结果截断、错误处理 |
| `scripts/test_selection.py` | 16 题工具选择测试 |
| `scripts/test_failure.py` | 故障注入（工具报错/超时/参数缺失） |
| `scripts/test_multi.py` | 多轮工具调用 |
| `scripts/test_rag_tool.py` | RAG 与工具结合 |
| `scripts/eval_compare.py` | 三方案对比 |
| `scripts/measure_tools_cost.py` | **工具定义 token 开销测量** |
| `scripts/capture_traffic.py` | 抓真实请求，看 token 去哪了 |
| `结果/m4_*.json` | 各项测试原始数据 |

## 怎么跑

```powershell
# 工具选择测试（16 题）
python scripts\test_selection.py

# 故障注入
python scripts\test_failure.py

# 多轮工具调用
python scripts\test_multi.py

# 三方案对比
python scripts\eval_compare.py

# 工具定义到底占多少 token
python scripts\measure_tools_cost.py

# 一键
.\scripts\一键运行M4实验.bat
```

## 工具长什么样

模型只看得到 `description`，它靠这段文字判断"什么时候该用哪个工具"：

```python
TOOLS = [{
    "type": "function",
    "function": {
        "name": "calculator",
        "description": "计算数学表达式，支持加减乘除和括号。用户问具体数值计算时用它。",
        "parameters": {
            "type": "object",
            "properties": {
                "expression": {"type": "string", "description": "要计算的表达式，如 (3+4)*2"}
            },
            "required": ["expression"]
        }
    }
}]
```

`name` 必须和 Python 函数名一致，`description` 写得越具体，模型选得越准。完整定义见 `tools.py`。

## 调用循环

模型不执行任何东西，它只会说"我要调这个"：

```text
用户提问
  ↓
第 1 次请求（带 tools 定义）
  ↓ 模型返回 {"finish_reason": "tool_calls", "tool_calls": [...]}
  ↓ 你的代码执行
  ↓
第 2 次请求（带 role:tool 的结果）
  ↓ 模型返回 {"finish_reason": "stop", "content": "..."}
```

两个必须设的参数：

```python
max_rounds = 5                 # 循环上限，防死循环
max_tool_result_chars = 1200   # 工具结果截断，防撑爆上下文
```

完整实现见 `tool_loop.py`（545 行，含重试、超时、并行调用）。

## 踩坑

- **`description` 写"计算器"和写"计算数学表达式，支持加减乘除和括号"，模型表现差很多**。这是唯一能影响选择准确率的东西。
- **工具结果必须截断**。一次搜索结果可能几千字，直接塞回去，下一轮就没上下文了。
- **故障时模型的诚实度超出预期**：4 次工具失败，3 次老实说"服务不可用"，0 次编造。反倒是纯模型会编。