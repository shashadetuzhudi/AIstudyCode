# M9 Agent 编排

从"单次工具调用"到"多步自主任务"。

---

## Core Conclusions（核心结论）

| 实验 | 解决什么 | 实测效果 | 代价 |
|---|---|---|---|
| **ReAct** | 过程可观测 | 完成率 −10% | 步数 +17%，token +20% |
| **子 Agent** | 上下文隔离 | 省 3%（规模不够反而增加） | 慢 25~88% |
| **死循环防护** | 防卡死 | 0 死循环（规则未触发） | 无 |
| **任务状态** | 可中断续跑 | 续跑成功，0 重复 | 每步一次写盘 |

**一句话**：

> **Agent 的价值不在"更聪明"，在"能做完单轮做不到的事，且过程可控、可恢复"。**

---

## 四个实验

### 一、ReAct 循环

**做法**：让模型按 `Thought → Action → Observation` 输出，代码解析后执行工具。

**核心价值**：**可观测性**——能看到模型"为什么"调这个工具。

**实测代价**：

| 指标 | 原生 tool_calls | ReAct |
|---|---|---|
| 完成率 | **100%** | 90% |
| 平均步数 | 2.4 | 2.8 |
| 单次 prompt token | — | 1,321 |

**重要认知**：ReAct 格式是**社区约定**（论文 + LangChain），不是协议。实测证明不给提示词时模型完全不会输出这个格式。

### 二、子智能体

**做法**：主 Agent 拆任务，子 Agent 有独立上下文，只回传结论。

**实测结果**：

| 场景 | 工具返回 | 单 Agent 峰值 | 主 Agent 上下文 | 节省 | 耗时 |
|---|---|---|---|---|---|
| 小任务 | 30 字 | 163 | 176 | **−8%** | +25% |
| 大任务 | 200+ 字 | 585 | 569 | **3%** | **+88%** |

**为什么没收益**：**7B 一次能并行调 3 个工具**，3 个检索结果才 585 token，远未到上限。

**有效的条件**：子任务**内部**还需 3+ 步，或不能合并并行。

### 三、死循环保护

**三层防护**：

| 层 | 机制 |
|---|---|
| ① 最大步数 | 硬限制（默认 10） |
| ② 重复检测 | 同一 `(工具,参数)` 超 N 次 |
| ③ 无进展检测 | 连续 N 次结果相同 |

**实测结果**：**死循环率 0/3，防护一次都没触发。**

**原因**：模型看到工具报错就直接告诉用户，不做无意义重试。

**为什么还要加**：换小模型可能不停、复杂任务可能卡住、生产环境不能赌。

### 四、任务状态管理

**做法**：每步存盘（JSON），重启时读回状态从断点继续。

**实测验证**：

```
第 1 轮：跑 4 步后模拟崩溃 → 状态记录 4 步
第 2 轮：重新运行 → 新增 1 步，共 5 步
✅ 断点续跑生效：没有重复执行
```

**必须注意**：**非幂等工具**（如发邮件）重跑会重复执行，要加"已发送"标记。

---

## 架构选型建议

| 任务规模 | 推荐架构 |
|---|---|
| 1~2 步 | 原生 tool_calls |
| **3~6 步** | **原生 tool_calls**（实测 4 步可行） |
| 7~15 步 | 原生 + 上下文压缩（M8） |
| 15+ 步 | 子 Agent / 分层 |
| 需要看推理过程 | ReAct |

**核心原则：先试最简单的，不够再上复杂度。**

---

## 文档

| 文件 | 内容 |
|---|---|
| [M9总结.md](M9总结.md) | **结论性总结**（建议先看） |
| [M9技术原理.md](M9技术原理.md) | ReAct / 子 Agent / 防护的原理 |
| [M9实验手册.md](M9实验手册.md) | 五个实验的设计 |
| [M9实验结果报告.md](M9实验结果报告.md) | 全部实测数据 |
| [M9补充_切换到云端API.md](M9补充_切换到云端API.md) | 本地 / 云端切换（含 debug 记录） |
| [M9补充_结果管理与一键运行.md](M9补充_结果管理与一键运行.md) | 结果目录 / 一键跑 / 对比 |

---

## 脚本

| 文件 | 作用 | 需要模型 |
|---|---|---|
| **`agent_core.py`** | **核心**：三层防护 + Agent 循环 | 部分 |
| `react_parser.py` | ReAct 解析（7 种格式兜底） | ❌ |
| `task_state.py` | 任务状态管理 | ❌ |
| `result_io.py` | 结果记录器（唯一目录 + 日志） | ❌ |
| `exp1_native_multistep.py` | 实验 1：原生多步 | ✅ |
| `exp2_react_loop.py` | 实验 2：ReAct | ✅ |
| `exp3_sub_agent.py` | 实验 3：子 Agent（小） | ✅ |
| `exp3b_sub_agent_scale.py` | 实验 3 补充（大） | ✅ |
| `exp4_deadloop.py` | 实验 4：防死循环 | ✅ |
| `exp5_full_agent.py` | 实验 5：完整 Agent | ✅ |
| `run_all.py` | 一键跑全部 | ✅ |
| `view_runs.py` | 查看 / 对比 / 清理 | ❌ |
| `switch_provider.py` | 验证配置 + 对比供应商 | ✅ |
| `probe_react_nature.py` | 验证 ReAct 的归属（框架规定 vs 约定） | ✅ |

---

## 快速开始

### 1. 配置

编辑 [config.ini](config.ini)：

```ini
[settings]
default_provider = local          # local / dashscope

[local]
base_url = http://127.0.0.1:8083/v1
model = local-7b
timeout = 300

[dashscope]
base_url = https://dashscope.aliyuncs.com/compatible-mode/v1
model = qwen-plus
api_key =                         # ★ 填你的 key
timeout = 120
```

### 2. 验证

```powershell
& F:\AI\lora-lab\.venv311\Scripts\python.exe switch_provider.py
```

### 3. 一键跑全部

```powershell
# 单供应商
& F:\AI\lora-lab\.venv311\Scripts\python.exe run_all.py

# ★ 两个供应商都跑（各生成独立结果）
& F:\AI\lora-lab\.venv311\Scripts\python.exe run_all.py --both
```

### 4. 查看结果

```powershell
# 列出所有运行
& F:\AI\lora-lab\.venv311\Scripts\python.exe view_runs.py

# 对比某实验的两个供应商
& F:\AI\lora-lab\.venv311\Scripts\python.exe view_runs.py --compare exp1_native

# 看某次日志
& F:\AI\lora-lab\.venv311\Scripts\python.exe view_runs.py --log <目录名>
```

---

## 结果目录

```
结果/
├── runs/
│   ├── 20261209_152909_exp1_native_local/
│   │   ├── result.json      ← 结构化结果
│   │   └── run.log          ← 完整过程日志
│   ├── 20261209_154004_exp1_native_dashscope/
│   └── ...
├── latest_exp1_native_dashscope.json    ← 最新一次的快捷方式
└── provider_compare.json
```

**目录名 = `时间戳_实验名_provider`，永不覆盖。**

**仓库里保留了完整一轮的 12 个运行**（6 个实验 × 2 个供应商），可以直接对比。

---

## 实测数据（本地 vs 云端）

| 实验 | 本地得分 | 云端得分 | 本地耗时 | 云端耗时 |
|---|---|---|---|---|
| exp1 原生多步 | 100 | 100 | 107s | **32s** |
| exp2 ReAct | 90 | 90 | 95s | **29s** |
| exp4 防死循环 | 0/3 死循环 | 0/3 | 55s | **19s** |
| exp5 完整 Agent | 4/4 | 4/4 | 12s | **8s** |

**得分几乎一样，云端快 3~5 倍。**

**exp1 的 T5（三作品比较）差异最明显**：本地 4 步，云端 2 步——云端一次能并行查三个。

---

## 一个容易被忽视的关键点

**任务描述必须具体到"用什么工具做什么"。**

```
❌ 模糊："找出成立最早的公司，并算一下距今多少年"
   → 模型拿到年份直接汇总，没调 calculator

✅ 具体："找出成立最早的公司，用 calculator 计算 2026 减去成立年份"
   → 模型正确调用
```

**Agent 的任务描述要像"给新员工的指令"。**

---

## 环境

```
Windows 10/11
Python 3.11

本地推理：llama.cpp（llama-server，端口 8083）
云端推理：阿里云百炼 DashScope（OpenAI 兼容接口）
```

**所有实验都不需要显卡。**

---

## 和前面模块的关系

```
M4（工具调用）     → 原子操作：一次调用
    ↓
M8（工具检索）     → 每步只给 Top-3 工具（省 98% token）
M8（上下文压缩）   → 历史不爆（省 63% token）
    ↓ 组装
M9（Agent 编排）   → 多步任务
```

**没有 M8 的优化，M9 的多步任务会让上下文瞬间爆掉。**