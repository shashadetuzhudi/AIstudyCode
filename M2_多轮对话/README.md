# M2 · 多轮对话

问一个问题：**0.5B 模型用得上多轮上下文吗？**

## 结论

| 测试 | 结果 |
|---|---|
| 风格持久性 | ✅ 10 轮全部保住人设 |
| 上下文截断 | ✅ 机制正常，超长会截断 |
| 话题跳跃 | 风格稳，内容乱 |
| 指令跟随 | ❌ 明确失败 |
| **单轮 vs 多轮** | **没有明显差异** ⚠️ |

**多轮对话的价值在 0.5B 上体现不出来**——单轮和多轮测出来一样。真正能保住的是"说话方式"，不是"记住说了什么"。

## 文件

| 文件 | 作用 |
|---|---|
| `scripts/chat_session.py` | **多轮会话核心**：历史怎么存、怎么截断 |
| `scripts/chat_stream.py` | 流式输出实现 |
| `scripts/chat_cli.py` | 命令行交互 |
| `scripts/run_tests.py` | 四个测试（风格/截断/跳题/指令） |
| `scripts/compare_context.py` | 单轮 vs 多轮的对照 |
| `scripts/view_results.py` | 看结果 |
| `结果/m2_test_results.json` | 四个测试的原始记录 |
| `结果/m2_compare_context.json` | 上下文对比数据 |

## 怎么跑

```powershell
# 交互式多轮对话
python scripts\chat_cli.py --model F:\AI\lora-lab\merged-m1-sys

# 跑四个测试
python scripts\run_tests.py --model F:\AI\lora-lab\merged-m1-sys

# 单轮 vs 多轮对照
python scripts\compare_context.py --model F:\AI\lora-lab\merged-m1-sys

# 一键
.\scripts\一键运行M2实验.bat
```

## 核心逻辑

多轮对话的全部技术含量在这个循环里：

```python
history = [{"role": "system", "content": SYSTEM}]

while True:
    q = input("问：")
    history.append({"role": "user", "content": q})

    # 超长就从头截断，但 system 永远保留
    history = trim_history(history, max_tokens=2048)

    reply = model.chat(history)
    history.append({"role": "assistant", "content": reply})
```

两个容易错的点：

1. **system 只在最前面出现一次**，不参与对话轮次
2. **截断时 system 不能截**，要从最早的用户消息开始丢

完整实现见 `chat_session.py`。

## 上下文增长实测

同一段对话，每轮的累计 token：

```
133 → 188 → 227 → 269 → 317 → 372 → 447 → 490 → 552 → 613
```

10 轮才 613 token，离 2048 上限还很远——所以截断逻辑在短对话里根本不会触发，这也是"多轮没效果"的原因之一。

## 踩坑

- 历史里如果把 system 拼进每一轮，模型会开始复述它（M1 的 B 组教训）。
- 流式输出和多轮历史要分开处理：流式只是"边生成边显示"，历史照样要完整存。