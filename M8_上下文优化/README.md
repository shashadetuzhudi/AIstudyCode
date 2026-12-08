# M8 上下文优化

解决一个具体问题：**工具多了装不进上下文**。

---

## 问题有多严重

| 工具数 | token 占用 | 占 2048 上下文 |
|---|---|---|
| 4 个 | 562 | 27% |
| 10 个 | 1,405 | **69%** |
| 20 个 | 2,810 | **超了** |
| 100 个 | **13,103** | **640%** |

一个"早上好"，如果带 100 个工具定义，实际发出 13,000 token。

---

## 解法：工具检索（Tool Routing）

**把 RAG 用在工具定义上。**

```
用户："帮我算下房贷"
    ↓
【工具检索】把工具 description 做向量，和 query 算相似度
    ↓
Top-3：[loan_calculator, calculator, unit_convert]
    ↓
只把这三个工具的定义塞进 prompt（约 450 token）
```

**模型看到的仍然是完整的工具定义，只是数量少了。**

---

## 文件

### 文档

| 文件 | 内容 |
|---|---|
| [08上_工具编写规范.md](08上_工具编写规范.md) | **上半部分**：工具编写的五条铁律 + 三个练习题 |
| [08下_工具RAG检索.md](08下_工具RAG检索.md) | **下半部分**：检索框架、四个设计决策、实现指导 |
| [M8实验手册.md](M8实验手册.md) | 五个实验的设计 |

### 脚本

| 文件 | 作用 | 状态 |
|---|---|---|
| **`tool_calling_demo.py`** | **完整版 Demo**：计算器工具 + 四步循环 + 六种自测（约 765 行） | ✅ 可跑 |
| **`weather_demo.py`** | **精简版 Demo**：天气工具 + 四步循环（约 163 行） | ✅ 可跑 |
| `tool_library.py` | 生成 100 个工具定义（12 个领域） | ✅ 可跑 |
| `eval_routing.py` | 路由效果评测（20 题 × 5 种策略） | ✅ 可跑 |
| `tools.py` | 4 个基础工具（计算/时间/天气/检索） | 参考 |

### 数据

| 文件 | 内容 |
|---|---|
| `data/tools_100.json` | 100 个工具定义（13,103 token） |
| `data/routing_eval.json` | 评测结果 |

---

## 两个 Demo 的区别

### weather_demo.py —— 看逻辑

**163 行，最小校验。**

```powershell
# 默认问题
python weather_demo.py

# 自定义
python weather_demo.py --q "广州会下雨吗"
```

**输出**：

```
── 第 1 轮（messages 1 条）──────────────
   finish_reason: tool_calls
   content: （空）

   模型要调 1 个工具：
     · get_weather({"city": "北京"})
       → {"city": "北京", "weather": "晴", "temp": "25°C"}

── 第 2 轮（messages 3 条）──────────────
   finish_reason: stop
   content: 今天北京的天气是晴朗，温度大约是25°C...

【最终答案】今天北京的天气是晴朗，温度大约是25°C...
```

**适合**：想快速理解四步循环。

### tool_calling_demo.py —— 看鲁棒性

**765 行，四层防护 + 六种自测。**

```powershell
# 只跑自测（不调模型，秒出结果）
python tool_calling_demo.py --self-test

# 完整演示
python tool_calling_demo.py
```

**自测覆盖六种情况**：

```
正常计算     → {"result": 391}           ✅
带括号       → {"result": 35}            ✅
除零         → DIVIDE_BY_ZERO            ✅
非法字符     → ILLEGAL_CHAR              ✅
未知工具     → UNKNOWN_TOOL              ✅
参数不是JSON → BAD_JSON                  ✅
```

**适合**：想知道生产环境该怎么防护。

---

## 核心机制：四步循环

**两个 Demo 完全一样**：

```python
messages = [{"role": "user", "content": question}]

for rnd in range(max_rounds):
    # ① 带工具定义调模型
    msg, finish = call_model(messages, with_tools=True)

    if finish != "tool_calls" or not msg.get("tool_calls"):
        return msg["content"]        # 答完了

    # ② 回放模型的调用请求（必须，否则下一轮它不知道自己说过什么）
    messages.append({
        "role": "assistant",
        "content": msg.get("content", ""),
        "tool_calls": msg["tool_calls"],
    })

    for tc in msg["tool_calls"]:
        # ③ 真正执行
        result = execute(tc["function"]["name"], tc["function"]["arguments"])

        # ④ 回传结果（tool_call_id 必须对应）
        messages.append({
            "role": "tool",
            "tool_call_id": tc["id"],
            "content": result,
        })
```

**三条消息的关系**：

```
[0] user        原始问题
[1] assistant   空 content + tool_calls    ← 模型说了要调什么
[2] tool        结果 + tool_call_id        ← id 必须和 [1] 对上
```

---

## 工具编写的五条铁律

完整说明见 [08上_工具编写规范.md](08上_工具编写规范.md)。

| 铁律 | 为什么 |
|---|---|
| **① description 决定"会不会被调用"** | 模型看不到代码，只读 description |
| ② 参数名用常见命名 + 给示例 | 模型对键名是"训练出来的习惯" |
| ③ 必填参数标 `required` | 漏写，模型可能一个参数都不传 |
| ④ 返回值必须是**字符串** | 协议要求 `role:"tool"` 的 content 是字符串 |
| ⑤ 永远不抛异常，错误信息要**可读** | 写清楚，模型会诚实转述 |

**铁律①的关键**：description 里必须写"**不适用**"。

```python
"description": (
    "查询城市天气。"
    "适用：问某地天气、温度。"
    "不适用：计算、查时间、聊天。"     ← 这一条决定模型不乱调
)
```

---

## 工具检索的四个设计决策

完整说明见 [08下_工具RAG检索.md](08下_工具RAG检索.md)。

| 决策 | 建议 |
|---|---|
| 编码什么 | `name + "：" + description`（名字也是信号） |
| Top-K | 先测 1 / 3 / 5 |
| **检索不到怎么办** | **相似度 < 阈值（0.35）→ 返回空列表** |
| 纯向量 vs 混合 | 先纯向量，不够再加 BM25 |

**"返回空列表"是解决闲聊误触发的关键。**

---

## 评测结果

### 基准（全给 100 个工具）

| 策略 | 命中率 | 平均 token | 节省 |
|---|---|---|---|
| **全给 100 个** | **80%** | **13,103** | 0% |

**为什么全给只有 80%？**

**因为 4 道闲聊题全部误触发。**

**这就是问题所在**：全给 = 闲聊也会去查资料 = 白花 13,000 token。

### 目标

| 策略 | 目标命中率 | 目标 token |
|---|---|---|
| 检索 Top-3 | **≥ 90%** | **~450** |

---

## 你需要自己写的部分

按照 [08下_工具RAG检索.md](08下_工具RAG检索.md) 的框架，实现两个文件：

| 文件 | 职责 | 关键提示 |
|---|---|---|
| `tool_index.py` | 向量索引 | **bge 的 query 要加前缀**："为这个句子生成表示以用于检索相关文章：" |
| `tool_router.py` | 检索路由 | 余弦相似度 + 阈值判断 |

**实现顺序**：

```
第 1 步：build()           → 20 个工具编码成向量，验证形状 (20, 512)
第 2 步：encode_query()    → 验证形状 (512,)
第 3 步：route_with_score() → 先不做阈值，验证能检索
第 4 步：加阈值            → 验证「你好」返回空
第 5 步：接入 tool_loop    → 验证能正常调工具
```

**写完跑评测**：

```powershell
python eval_routing.py
```

---

## 环境

```
Windows 10/11
Python 3.11
llama.cpp（起模型服务）
numpy（工具检索）
transformers + bge 模型（向量编码）
```

**两个 Demo 只需要 llama-server 就能跑，不依赖其他模块。**