# AIstudyCode

《本地 AI 训练实录》的配套代码。

文章里讲原理和结论，这里放能跑的东西。**全部实验在纯 CPU 上完成，不需要显卡。**

## 第二阶段：从"能跑"到"能做好"（M1–M5）

| 目录 | 模块 | 核心问题 | 关键文件 |
|---|---|---|---|
| [M1_system训练](M1_system训练/) | system 提示词 | 训练时带 system、推理时带 system，到底哪个决定行为？ | `train_m1.py` `test_m1.py` |
| [M2_多轮对话](M2_多轮对话/) | 多轮对话 | 0.5B 用得上上下文吗？ | `chat_session.py` `run_tests.py` |
| [M3_RAG](M3_RAG/) | 检索增强 | RAG 的门槛在检索技术还是在模型容量？ | `retriever_*.py` `rag_pipeline.py` |
| [M4_工具调用](M4_工具调用/) | tool_calls | 工具定义要占多少上下文？ | `tools.py` `tool_loop.py` |
| [M5_服务化](M5_服务化/) | HTTP 服务 | 从"能跑"到"能当服务用"差什么？ | `serve_model.py` `evaluate.py` |

## 第三阶段：理解原理与优化（M6、M8）

| 目录 | 模块 | 核心问题 | 关键文件 |
|---|---|---|---|
| [M6_训练原理](M6_训练原理/) | 训练三段论 | 数据格式怎么影响模型行为？loss 算在哪里？ | `inspect_sft_format.py` `make_tool_training_data.py` |
| [M8_上下文优化](M8_上下文优化/) | **工具检索 + 上下文压缩** | 100 个工具怎么装进上下文？对话太长怎么办？ | `tool_rag_demo.py` `context_manager.py` |

### M8 的两个部分

**同一个问题：2048 上下文不够用。**

| 部分 | 问题 | 解法 | 效果 |
|---|---|---|---|
| **一、工具检索** | 100 个工具 = 13,134 token | 向量检索先筛 Top-3 | **→ 262 token（-98%）** |
| **二、上下文压缩** | 20 轮对话 = 1,469 token | 摘要/事实提取 | **→ 550 token（-63%）** |

**合起来：14,603 → 812 token，2048 上下文从"只能聊 2 轮"变成"能聊 40 轮"。**

#### 第一部分：工具检索

**核心思路**：把 RAG 用在工具定义上。

```
用户："帮我算下房贷"
    ↓ 向量检索（100 个工具）
Top-3：[compound_interest, percentage, calculator]
    ↓ 只发这三个定义
262 token
```

**实测结果**：

| 策略 | 命中率 | token | 节省 |
|---|---|---|---|
| 全给 100 个 | 80% | 13,134 | — |
| **Top-3** | **100%** | **262** | **98%** |

**关键发现**：检索把 `get_aqi` 排第一，但模型选了 `get_weather`。

> **检索负责粗筛（100→3），模型负责精筛（3→1）。**

**关键文件**：
- `tool_rag_demo.py` —— **最简示例，285 行，四步看懂**
- `tool_library.py` —— 100 个工具定义（12 个领域）
- `tool_index.py` —— 向量索引（支持 bge-small / bge-m3 / qwen3）
- `tool_router.py` —— 检索路由（Top-K + 阈值）
- `tune_threshold.py` —— 阈值调优（扫出最优分界点）
- `tool_choose_demo.py` —— 验证检索+模型分工（8/8 全对）

**每个模型的阈值不同**（分数尺度不一样）：

```python
DEFAULT_THRESHOLD = {
    "bge-small": 0.48,
    "bge-m3": 0.51,
    "qwen3": 0.42,
}
```

#### 第二部分：上下文压缩

**核心问题**：模型是无状态的，每轮都要重发全部历史。

**五种策略对比**：

| 策略 | token | 压缩率 | 长期记忆 | 需模型 |
|---|---|---|---|---|
| 不压缩 | 1,469 | — | 100% | ❌ |
| 滑动窗口 | 555 | 62% | **0%** | ❌ |
| **摘要压缩** | **548** | **63%** | **100%** | ✅ |
| 事实提取 | 594 | 60% | 100% | ✅ |

**关键发现**：

> **滑动窗口和摘要压缩的 token 几乎一样（555 vs 548）。**
> **但事实保留是 0% vs 100%。**

**为什么摘要和事实需要模型**：

| 方式 | 本质 | 需要理解语义 |
|---|---|---|
| 滑动窗口 / 硬截断 | **丢弃** | ❌ |
| 规则压缩 | **重编码** | ❌ |
| **摘要压缩 / 事实提取** | **有损重构** | ✅ |

规则做不到的事：
- 判断"张三"是人名、"好物商城"是项目
- 判断"今天天气不错"可以丢
- 把"我叫张三，是后端工程师"压成"张三，后端"

**三层记忆结构**：

```
┌────────────────────────────────┐
│  system prompt（永不压缩）      │
└────────────────────────────────┘
┌────────────────────────────────┐
│  长期记忆（摘要 或 事实 JSON）   │
└────────────────────────────────┘
┌────────────────────────────────┐
│  短期记忆（最近 N 轮原文）       │
└────────────────────────────────┘
```

**关键文件**：
- `context_manager.py` —— **核心类**（四种策略 + 三层结构）
- `test_dialog.py` —— 共享测试对话（19 轮，第 1 轮埋关键事实）
- `exp1_sliding_window.py` —— 滑动窗口（基线）
- `exp2_summary.py` —— 摘要压缩
- `exp3_extract_facts.py` —— 事实提取
- `exp4_compress_toolresult.py` —— 工具结果压缩（不需模型）
- `exp5_compare_all.py` —— 五方案对比

#### M8 的文档

| 文件 | 内容 |
|---|---|
| `README.md` | 模块总索引 |
| `08上_工具编写规范.md` | 工具编写的五条铁律 |
| `08下_工具RAG检索.md` | 检索框架与设计决策 |
| `08_实验步骤与代码详解.md` | 完整实验步骤 + 代码详解 |
| `09_Embedding模型对比.md` | bge-small / bge-m3 / qwen3 对比 |
| `10_检索与模型分工验证.md` | 验证"粗筛 + 精筛" |
| `11_上下文压缩技术原理.md` | 为什么摘要和事实需要模型 |
| `12_上下文压缩实验手册.md` | 五个实验设计 |
| `13_上下文压缩实验结果.md` | 全部实测数据 |

## 环境

```
Windows 10/11
Python 3.11（虚拟环境 .venv311）
torch CPU 版 + transformers + peft + datasets + accelerate
基座模型：Qwen2.5-0.5B-Instruct
推理引擎：llama.cpp（CPU 版，avx2 包）
```

装依赖：

```powershell
py -3.11 -m venv F:\AI\lora-lab\.venv311
& F:\AI\lora-lab\.venv311\Scripts\Activate.ps1
python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
python -m pip install transformers peft datasets accelerate
```

## 数据

训练语料已上传魔搭，可以直接下载：

- 数据集：<https://modelscope.cn/datasets/wangxiaoming1231/zakouzakou-v1.1-preview>
- 约 1000 条，每条是「安全技术问答 + 傲娇（雌小鬼）语气」
- 格式：ChatML，`{"messages": [{"role":"system"...},{"role":"user"...},{"role":"assistant"...}]}`

`M1_system训练/data/` 里也放了一份完整数据（带 system / 不带 system 两个版本），可以直接用。

**注意**：数据里的语气风格是刻意设计的实验条件，不是技术建议。你要换自己的领域数据，只要保持同样的 ChatML 格式即可。

## 路径约定

代码里统一用 `F:\AI\...` 作为根目录，跑之前先全局搜一遍替换成你自己的：

| 占位 | 含义 |
|---|---|
| `F:\AI\models\Qwen2.5-0.5B-Instruct` | 基座模型（HuggingFace 格式，不是 GGUF） |
| `F:\AI\lora-lab\` | 训练工作目录 |
| `F:\AI\llama.cpp\cpu\` | llama.cpp 可执行文件 |
| `F:\AI\models\*.gguf` | 量化后的模型 |

### M8 的相对路径

**M8 的脚本用的是相对路径**，不需要改：

```python
# tool_index.py / tool_rag_demo.py 找 bge 模型
os.path.join(HERE, "..", "..", "..", "第二阶段_进阶应用", "M3_RAG", "models", "bge-small-zh-v1.5")
```

**前提**：保持目录结构不变（M8 和 M3 同级）。

**如果换了位置**，设环境变量：

```powershell
$env:BGE_MODEL_DIR = "你的模型路径"
```

### M8 需要的 embedding 模型

M8 用 bge 模型做向量检索，**和 M3 共用**：

```
第二阶段_进阶应用/M3_RAG/models/
├── bge-small-zh-v1.5/       # 24M，183MB（M3/M8 默认）
├── bge-m3/                   # 568M，2.2GB（可选）
└── Qwen3-Embedding-0.6B/     # 596M，1.2GB（可选）
```

**下载**：

```powershell
# bge-small（必需，M3 已有则跳过）
modelscope download --model AI-ModelScope/bge-small-zh-v1.5 --local_dir <路径>/bge-small-zh-v1.5

# bge-m3（可选）
modelscope download --model BAAI/bge-m3 --local_dir <路径>/bge-m3

# qwen3（可选）
modelscope download --model Qwen/Qwen3-Embedding-0.6B --local_dir <路径>/Qwen3-Embedding-0.6B
```

**注意**：
- bge-m3 的机构名是 **`BAAI`**（不是 AI-ModelScope）
- 要下 **HuggingFace 格式**（有 `config.json` + `model.safetensors`），**不是 GGUF**

### M8 需要 7B 模型服务

**部分实验需要 7B 服务**（`tool_choose_demo.py`、`exp1~exp3`、`exp5`）：

```powershell
# 先启动服务（端口 8083）
python 第二阶段_进阶应用/M5_服务化/scripts/serve_model.py --model qwen7b-base --port 8083 --ctx 4096
```

**不需要模型的**：`tool_library.py`、`tool_index.py`、`tool_rag_demo.py`、`tune_threshold.py`、`eval_routing.py`、`context_manager.py`、`exp4_compress_toolresult.py`

## 目录里还有什么

每个模块下的 `结果/` 是当时的原始输出（JSON、日志、Excel），文章里的表格和数字都来自这里，可以对照着看。

M8 的 `data/` 里是向量索引（`.npy` 文件），**可以直接用，也可以自己重建**：

```powershell
python tool_index.py --build              # bge-small
python tool_index.py --model qwen3 --build # qwen3
```

## 许可

代码可自由使用。数据请遵守魔搭上数据集页面声明的许可。