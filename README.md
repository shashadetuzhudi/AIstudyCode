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
| [M8_上下文优化](M8_上下文优化/) | 工具检索 | 100 个工具怎么装进上下文？ | `tool_calling_demo.py` `weather_demo.py` `tool_library.py` |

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

代码里把路径写死成了 `F:\AI\...`，跑之前先全局搜一遍替换成你自己的：

| 占位 | 含义 |
|---|---|
| `F:\AI\models\Qwen2.5-0.5B-Instruct` | 基座模型（HuggingFace 格式，不是 GGUF） |
| `F:\AI\lora-lab\` | 训练工作目录 |
| `F:\AI\llama.cpp\cpu\` | llama.cpp 可执行文件 |
| `F:\AI\models\*.gguf` | 量化后的模型 |

## 目录里还有什么

每个模块下的 `结果/` 是当时的原始输出（JSON、日志、Excel），文章里的表格和数字都来自这里，可以对照着看。

## 许可

代码可自由使用。数据请遵守魔搭上数据集页面声明的许可。