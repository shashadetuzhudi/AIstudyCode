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

## 第三阶段：理解原理与优化（M6、M8、M9、M10）

| 目录 | 模块 | 核心问题 | 关键文件 |
|---|---|---|---|
| [M6_训练原理](M6_训练原理/) | 训练三段论 | 数据格式怎么影响模型行为？loss 算在哪里？ | `inspect_sft_format.py` `make_tool_training_data.py` |
| [M8_上下文优化](M8_上下文优化/) | **工具检索 + 上下文压缩** | 100 个工具怎么装进上下文？对话太长怎么办？ | `tool_rag_demo.py` `context_manager.py` |
| [M9_Agent编排](M9_Agent编排/) | **Agent 编排** | 多步任务怎么做？ReAct 值不值？子 Agent 有用吗？ | `agent_core.py` `react_parser.py` `run_all.py` |
| [M10_生产化](M10_生产化/) | **生产化（云端）** | 能扛多少并发？限流值不值？降级怎么做？ | `llm_client.py` `rate_limiter.py` `health_check.py` |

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

### M9：Agent 编排

**同一个问题：多步任务怎么组织。**

**四个实验的实测结论**：

| 实验 | 解决什么 | 实测效果 | 代价 |
|---|---|---|---|
| **ReAct** | 过程可观测 | 完成率 −10% | 步数 +17%，token +20% |
| **子 Agent** | 上下文隔离 | 省 3%（规模不够反而增加） | 慢 25~88% |
| **死循环防护** | 防卡死 | **0 死循环**（规则未触发） | 无 |
| **任务状态** | 可中断续跑 | 续跑成功，**0 重复** | 每步一次写盘 |

> **Agent 的价值不在"更聪明"，在"能做完单轮做不到的事，且过程可控、可恢复"。**

#### 关键发现 1：ReAct 用效率换可观测

| 指标 | 原生 tool_calls | ReAct |
|---|---|---|
| 完成率 | **100%** | 90% |
| 平均步数 | 2.4 | 2.8 |
| 单次 prompt token | — | 1,321 |

**ReAct 格式是社区约定，不是协议。**实测证明：不给提示词时模型完全不会输出 `Thought:`。

#### 关键发现 2：子 Agent 在这个规模下没收益

| 场景 | 单 Agent 峰值 | 主 Agent 上下文 | 节省 | 耗时 |
|---|---|---|---|---|
| 小任务（工具返回 30 字） | 163 | 176 | **−8%** | +25% |
| 大任务（工具返回 200+ 字） | 585 | 569 | **3%** | **+88%** |

**原因**：7B 一次能并行调 3 个工具，3 个检索结果才 585 token，远未到上限。

**有效的条件**：子任务**内部**还需 3+ 步，或不能合并并行。

#### 关键发现 3：防护规则一次都没触发

**三个故障场景（工具报错 / 反复调用 / 任务无解），死循环率 0/3。**

**模型看到错误就直接告诉用户，不做无意义重试。**

**但仍然必须加**——换小模型可能不会停，生产环境不能赌。

#### 关键文件

- `agent_core.py` —— **核心**（三层防护 + Agent 循环）
- `react_parser.py` —— ReAct 解析（7 种格式兜底）
- `task_state.py` —— 任务状态管理
- `result_io.py` —— 结果记录器（唯一目录 + 日志）
- `run_all.py` —— 一键跑全部（支持 `--both` 同时跑本地和云端）
- `view_runs.py` —— 查看 / 对比 / 清理历史运行

#### M9 的文档

| 文件 | 内容 |
|---|---|
| `M9总结.md` | **结论性总结**（建议先看） |
| `M9技术原理.md` | ReAct / 子 Agent / 防护的原理 |
| `M9实验手册.md` | 五个实验的设计 |
| `M9实验结果报告.md` | 全部实测数据 |
| `M9补充_切换到云端API.md` | 本地 / 云端切换 |
| `M9补充_结果管理与一键运行.md` | 结果目录 / 一键跑 / 对比 |

### M10：生产化（云端 API）

**同一个问题：从"能跑"到"敢用"。**

**换到云端后，瓶颈变了**：

| | 本地 llama-server | 云端 API |
|---|---|---|
| **瓶颈** | 显存 / 算力 | **配额 / 网络 / 成本** |
| 并发上限 | 槽位数 | 账号 QPS 配额 |
| 主要故障 | OOM | **429 限流、5xx** |
| 成本 | 免费 | **按 token 计费** |

> **本地优化「算得快」，云端优化「问得省」。**

#### 四个实验的实测结论

| 实验 | 验证什么 | 实测结果 |
|---|---|---|
| **并发压测** | 云端能扛多少并发 | QPS 0.70→0.83，**P99 涨 67%** |
| **限流对比** | 令牌桶能否避免 429 | 配额充足时**未触发 429**，限流 QPS 砍 60% |
| **健康检查** | 能否发现「假的正常」 | **4/4 场景正确识别** |
| **降级** | 降级后质量损失多大 | **4/4 场景正确**，质量 100% |

#### 关键发现 1：限流是保险，不是优化

| 策略 | QPS | 429 | 平均等待 |
|---|---|---|---|
| **无限制** | **3.05** | 0 | 0 |
| 信号量 | 1.15 | 0 | 2.42s |
| 令牌桶 | 1.22 | 0 | 1.96s |

**配额宽松时，限流是纯粹的成本（QPS −60%）。**

**该不该限流，取决于「429 风险」vs「等待成本」。**

#### 关键发现 2：HTTP 200 ≠ 能推理

**三级检查**：

```
第 1 级：网络可达（TCP 443）
第 2 级：认证有效（HTTP 200）
第 3 级：能真实推理（content 非空）★
```

**为什么 `/health` 不够**：幽灵进程占端口时，健康检查照样通过（第二阶段踩过的坑）。

**云端更麻烦**：DashScope 根本没有 `/health` 端点。

#### 关键发现 3：降级要分错误类型

| 错误 | 降级 | 原因 |
|---|---|---|
| 429 / 5xx / 超时 | ✅ | 换个模型可能就好 |
| **401 / 400** | ❌ | **配置/代码错误，降级会掩盖** |
| 404 模型不存在 | ⚠️ | 可以降，但要记警告 |

**如果无脑降级，你会把「key 过期」误判成「所有模型都挂了」。**

#### 关键发现 4：推理模型需要更多 token

**`qwen4-max` 会先输出 `reasoning_content` 再输出 `content`。**

| max_tokens | content | reasoning |
|---|---|---|
| 5 | **空** | 有内容 |
| 20 | **空** | 有内容 |
| **50** | **"好"** | 有内容 |

**max_tokens 太小时，token 全被思考过程吃光，content 为空。**

**健康检查会因此误判「不健康」。**

#### 关键文件

- `llm_client.py` —— **生产级客户端**（限流 + 重试 + 降级 + 指标）
- `rate_limiter.py` —— 令牌桶 + 信号量
- `health_check.py` —— 三级健康检查
- `fallback.py` —— 降级路由（分错误类型）
- `metrics.py` —— 指标收集（P50/P95/P99）
- `setup_check.py` —— 环境检查
- `run_all.py` —— 一键跑全部

#### M10 的文档

| 文件 | 内容 |
|---|---|
| `README.md` | 模块总索引 |
| `M10技术原理.md` | 云端 vs 本地的差异、限流、健康检查、降级 |
| `M10实验手册.md` | 五个实验的设计和步骤 |
| `M10实验结果报告.md` | 全部实测数据 + 踩坑记录 |

## 环境

```
Windows 10/11
Python 3.11（虚拟环境 .venv311）
torch CPU 版 + transformers + peft + datasets + accelerate
基座模型：Qwen2.5-0.5B-Instruct
推理引擎：llama.cpp（CPU 版，avx2 包）
```

**M9 还可以用云端 API**（阿里云百炼 DashScope，OpenAI 兼容接口）。

**切换方法**：编辑 `M9_Agent编排/config.ini`，填 `[dashscope]` 段的 api_key，然后：

```powershell
python run_all.py --provider dashscope   # 用云端
python run_all.py --both                 # 本地 + 云端都跑，各生成独立结果
```

**实测对比**（同一批任务）：

| provider | 模型 | 耗时 | 得分 |
|---|---|---|---|
| local | local-7b | 107 秒 | 100 |
| dashscope | qwen-plus | **32 秒** | 100 |

**得分一样，云端快 3~5 倍。**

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