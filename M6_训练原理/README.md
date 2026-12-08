# M6 训练原理

补齐第一阶段缺的那一块：**模型的能力到底是怎么训练出来的**。

不需要数学，只需要看懂"数据格式"和"loss 算在哪里"。

---

## 三个核心结论

| 阶段 | 教什么 | 数据长什么样 | loss 算在哪 |
|---|---|---|---|
| **预训练** | 说什么（知识） | 连续文本流 | **所有 token** |
| **SFT** | 怎么说（格式） | `{"messages": [system, user, assistant]}` | **只有 assistant 段** |
| **DPO** | 说得好不好（偏好） | `{"prompt", "chosen", "rejected"}` | 比较两个回答的 logprob |

**LoRA 不是阶段，是"训练范围"** —— 和 SFT/DPO 是两个维度，可以组合。

---

## 文件

### 文档

| 文件 | 内容 |
|---|---|
| [M6训练原理总结.md](M6训练原理总结.md) | **主文档**：三段流水线、数据格式规范、参数速查表、loss 参与规则 |
| [M6工具调用训练特殊性.md](M6工具调用训练特殊性.md) | 专题：工具调用训练和普通 SFT 的五个差异 |
| [M6实验手册.md](M6实验手册.md) | 三个实验的逐步操作 |
| [M6实验结果报告.md](M6实验结果报告.md) | 实测数据 |

### 脚本

| 文件 | 作用 | 需要模型服务 |
|---|---|---|
| `inspect_sft_format.py` | **解剖 SFT 数据格式**：展开 ChatML、标出哪些 token 算 loss | 否 |
| `make_tool_training_data.py` | **生成工具调用训练样本**：调模型生成 + 格式化成五段结构 | 是 |
| `compare_capability.py` | 对比 0.5B 和 7B 的四项能力 | 是（两个） |
| `probe_keys.py` | 探测模型对键名的依赖（协议 vs 习惯） | 是 |
| `probe_knowledge_source.py` | 探测"未训练的内容"从哪来（基座 vs LoRA） | 是（两个） |
| `make_dpo_sample.py` | DPO 数据样例解读 | 否 |

### 数据

| 文件 | 内容 |
|---|---|
| `data/tool_calls_samples.jsonl` | 生成的工具调用训练样本 |
| `data/dpo_samples.jsonl` | 5 条 DPO 对比样例 |
| `data/capability_compare.json` | 0.5B vs 7B 对比结果 |

---

## 快速开始

### 1. 解剖 SFT 数据格式（不用模型）

```powershell
python inspect_sft_format.py --data path\to\train-sft.jsonl --limit 1
```

**会输出**：

```
① 原始 JSON 结构
② 展开成 ChatML 文本：
   <|im_start|>user
   我给你买了花<|im_end|>
   <|im_start|>assistant
   哼~杂鱼...<|im_end|>
③ token 切分
④ 哪些 token 算 loss：
   user       token   9 个  [  0,   8]    不参与
   assistant  token  34 个  [  9,  42]  ★ 参与 loss
```

### 2. 生成工具调用训练数据（需要模型服务）

```powershell
# 先起服务
python ..\..\第二阶段_进阶应用\M5_服务化评测\scripts\serve_model.py --model qwen7b-base --port 8083 --ctx 4096

# 生成
python make_tool_training_data.py --generate 50
python make_tool_training_data.py --check
```

**会生成五段结构的训练样本**：

```
messages[0]  role=system      ← 工具清单（触发条件）
messages[1]  role=user        ← 问题
messages[2]  role=assistant   ← 空 content + tool_calls（要学的输出）
messages[3]  role=tool        ← 工具结果
messages[4]  role=assistant   ← 最终回答
```

### 3. 对比两个模型的能力（需要两个服务）

```powershell
# 起两个服务
serve_model.py --model qwen05b-base --port 8080 --ctx 2048
serve_model.py --model qwen7b-base  --port 8083 --ctx 4096

python compare_capability.py --port-a 8080 --port-b 8083
```

**测四项能力**：工具调用 / 长文阅读 / 指令跟随 / 知识准确。

---

## 核心概念速查

### ChatML 格式

```
<|im_start|>system
你可以使用以下工具：...
<|im_end|><|im_start|>user
17 乘 23 等于几
<|im_end|><|im_start|>assistant
{"tool_calls": [{"name": "calculator", "arguments": "{\"expression\": \"17*23\"}"}]}
<|im_end|>
```

### 只有 assistant 算 loss

```python
# 实现方式
labels = input_ids.clone()
labels[:assistant_start] = -100     # -100 是 ignore_index
loss = CrossEntropyLoss()(logits, labels)
```

**含义**：模型学的是"看到这段上文，接下来的回答该长什么样"，不学"怎么提问"。

### system 是触发条件，不是参数

| 训练 | 推理 | 结果 |
|---|---|---|
| 带 system | 带 system | 正常 |
| 带 system | **不带** | 风格失效 |
| **不带** | 带 | 可能产生角色标识泄漏 |

---

## 关键参数

### SFT

```python
{
    "num_train_epochs": 1~5,          # 最重要，看验证 loss
    "learning_rate": 2e-4,            # LoRA
    "max_length": 512~2048,           # 超了会截断
    "lr_scheduler_type": "cosine",
    "warmup_ratio": 0.03,
}
```

### LoRA

```python
{
    "r": 8,                                        # 8/16/32
    "lora_alpha": 16,                              # 常设 2r
    "target_modules": ["q_proj","k_proj","v_proj","o_proj"],
    "lora_dropout": 0.05,
}
```

### 判断过拟合

```
① 验证 loss 每轮降幅 < 0.01   → 饱和，该停
② 训练/验证差距 > 0.3         → 过拟合
③ 换个问法就答不上            → 背题了
```

---

## 两个反直觉的事实

### 1. 训练 loss 更高，模型可能更好

| 配置 | 训练 loss | 验证 loss | 差距 | 实际表现 |
|---|---|---|---|---|
| 88 条 × 10 轮 | 1.775 | 2.192 | 0.417 | 复读 |
| 500 条 × 3 轮 | 2.103 | 2.141 | 0.038 | 能用 |

**低 loss 可能是"死记硬背"的假象。**

### 2. 参数量大 ≠ 知识多

7B（7.6B 参数、15 万亿 token）依然会把某部动漫的制作公司答错。

**参数量决定"处理能力"（读长文、推理、听指令），不决定"记忆精度"。**

**所以再大的模型也需要 RAG 补长尾事实。**

---

## 环境

```
Windows 10/11
Python 3.11
transformers（用于 tokenizer）
llama.cpp CPU 版（用于起模型服务）
```

脚本默认从环境变量或参数读取路径，不依赖固定目录。