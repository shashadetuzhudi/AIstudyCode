# M5 · 服务化

问一个问题：**模型能跑起来，和模型能当服务用，中间差什么？**

## 结论

差一层工程：HTTP 接口、流式输出、并发处理、评测。

最值得记的数字：**首字延迟从 4.8 秒降到 0.12 秒**。模型没变，只是换了输出方式和推理引擎。

| 做法 | 首字延迟 |
|---|---|
| Python 脚本每次重新加载模型 | 5~15 秒 |
| transformers + generate 一次性返回 | 4.8 秒 |
| llama.cpp 服务 + 流式输出 | **0.12 秒** |

## 文件

| 文件 | 作用 |
|---|---|
| `scripts/export_gguf.py` | 把 HF 格式导出成 GGUF（f16 → 量化） |
| `scripts/serve_model.py` | **HTTP 服务**：OpenAI 兼容接口 + 流式 |
| `scripts/client_demo.py` | 客户端示例（OpenAI SDK 风格） |
| `scripts/evaluate.py` | 评测：风格分 / 内容准确率 / 首字延迟 / 总耗时 |
| `结果/eval_result.json` | 评测原始结果 |

## 怎么跑

```powershell
# 1. 导出 GGUF
python scripts\export_gguf.py --model merged-m1-sys --outtype f16
python scripts\export_gguf.py --model m1-sys-f16 --quant Q4_K_M

# 2. 起服务（默认 8080）
python scripts\serve_model.py --model m1-sys-q4_k_m --host 127.0.0.1 --port 8080

# 3. 客户端调用
python scripts\client_demo.py

# 4. 评测
python scripts\evaluate.py
```

## 服务的三种形态

| 形态 | 启动耗时 | 适合 |
|---|---|---|
| 一次性脚本 | 每次 5~15 秒 | 离线批处理 |
| 常驻服务（非流式） | 启动一次，之后秒回 | 接口调用 |
| **常驻服务 + 流式** | 启动一次，**首字 0.12 秒** | 对话界面 |

流式为什么快：**不用等整段生成完**，第一个 token 出来就能显示。体感上的差别远大于实际总耗时。

## 接口

`serve_model.py` 起的是 OpenAI 兼容接口，所以现成的 SDK 直接能用：

```python
from openai import OpenAI

client = OpenAI(base_url="http://127.0.0.1:8080/v1", api_key="none")

stream = client.chat.completions.create(
    model="m1-sys-q4_k_m",
    messages=[{"role": "user", "content": "什么是 XSS"}],
    stream=True,          # 关键：流式
)
for chunk in stream:
    print(chunk.choices[0].delta.content or "", end="", flush=True)
```

## 评测怎么做

`evaluate.py` 里三个维度：

| 维度 | 怎么算 |
|---|---|
| 风格分 | 统计回复里「♡」「~」「杂鱼」等特征词的出现密度 |
| 内容准确率 | 对照测试集的关键词命中 |
| 首字延迟 / 总耗时 | 客户端计时 |

风格打分就几行：

```python
def score_style(reply):
    marks = ["♡", "~", "杂鱼", "哼"]
    hits = sum(reply.count(m) for m in marks)
    return min(100, hits * 20)
```

## 踩坑

- **服务端不记历史**。每次请求都要把完整对话历史发过来，服务本身无状态。多轮逻辑在客户端。
- **`--parallel 4` 会让内存翻 4 倍**。每个并发槽位要独立的 KV cache，`--parallel 4 --ctx 4096` 比 `--parallel 1 --ctx 4096` 多吃 3 倍内存。
- **导出 GGUF 前先 merge adapter**，直接转 adapter 会失败。
- **量化到 Q4_K_M 是最佳性价比**，Q5_K_M 略好但慢 20%，Q8 对 0.5B 没必要。