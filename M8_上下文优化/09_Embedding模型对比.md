# M8 补充：Embedding 模型对比实验

> **目标**：换更好的 embedding 模型，看工具检索能提升多少。
> **你只需下载模型，代码和脚本已经写好了。**

---

## 一、三个档次的模型

| 档次 | 模型 | 参数 | 体积 | 维度 | 年份 |
|---|---|---|---|---|---|
| **差（基线）** | `BAAI/bge-small-zh-v1.5` | 24M | 183 MB | 512 | 2023 |
| **中** | `BAAI/bge-m3` | 568M | 2.2 GB | 1024 | 2024 |
| **好** | `Qwen/Qwen3-Embedding-0.6B` | 596M | 1.2 GB | 1024 | 2025 |

### 为什么选这三个

**差：bge-small-zh-v1.5**

- 就是你 M3 已经在用的那个
- 第一代小模型，速度快
- **作为基线**

**中：bge-m3**

- 智源 2024 年初发布
- 支持多语言 + 多粒度（句子/段落/8192 长文）
- 中文检索明显好于 bge-small，速度可接受
- **平衡之选**

**好：Qwen3-Embedding-0.6B**

- 阿里 2025 年 6 月发布
- 目前中文检索第一梯队，MTEB 中文榜长期领先
- **质量最好，但查询要用 instruct 指令格式**

---

## 二、下载模型（你来操作）

### 查看当前状态

```powershell
cd M8_上下文优化/scripts

& F:\AI\lora-lab\.venv311\Scripts\python.exe embedding_models.py --list
```

**会显示三个模型的状态和路径。**

### 下载 bge-m3（中档）

```powershell
$py = "<下载工具 venv>\Scripts\python.exe"

& $py -m modelscope.cli.cli download `
  --model AI-ModelScope/bge-m3 `
  --local_dir "../第二阶段_进阶应用/M3_RAG/models/bge-m3"
```

**约 2.2 GB。**

### 下载 Qwen3-Embedding-0.6B（好档）

```powershell
& $py -m modelscope.cli.cli download `
  --model Qwen/Qwen3-Embedding-0.6B `
  --local_dir "../第二阶段_进阶应用/M3_RAG/models/Qwen3-Embedding-0.6B"
```

**约 1.2 GB。**

### 打印下载命令（如果上面复制有困难）

```powershell
& F:\AI\lora-lab\.venv311\Scripts\python.exe embedding_models.py --download bge-m3
& F:\AI\lora-lab\.venv311\Scripts\python.exe embedding_models.py --download qwen3
```

### 备选：用 HuggingFace 镜像

```powershell
$env:HF_ENDPOINT = "https://hf-mirror.com"

& F:\AI\lora-lab\.venv311\Scripts\python.exe -c "
from huggingface_hub import snapshot_download
snapshot_download(repo_id='BAAI/bge-m3', local_dir=r'F:\...\models\bge-m3')
"
```

### 下载后确认

```powershell
& F:\AI\lora-lab\.venv311\Scripts\python.exe embedding_models.py --list
```

**应该看到状态变成 ✅ 已安装。**

---

## 三、跑对比实验

### 一条命令跑全部

```powershell
& F:\AI\lora-lab\.venv311\Scripts\python.exe compare_embeddings.py
```

**会自动检测已安装的模型，跳过没装的。**

### 只跑特定的

```powershell
# 只对比 bge-small 和 qwen3
& F:\AI\lora-lab\.venv311\Scripts\python.exe compare_embeddings.py --models bge-small qwen3
```

---

## 四、对比什么（重要）

### 不能比的东西：相似度分数

**不同模型的分数尺度完全不同**：

| 查询 | bge-small | qwen3（推测） |
|---|---|---|
| "你好" → top 工具 | 0.387 | 可能 0.15 |

**所以"0.5 算不算高"这个问题，每个模型答案不一样。**

**不能跨模型比较绝对分数。**

### 要比的东西：命中率

| 指标 | 定义 | 和分数尺度无关 |
|---|---|---|
| **Top-K 命中率** | 期望工具在不在 Top-K 里 | ✅ |
| **全命中率** | 期望的所有工具都在 Top-K 里 | ✅ |
| **闲聊误触发率** | 闲聊题有没有匹配到工具 | ✅ |

**脚本会自动给每个模型扫出最优阈值，然后用那个阈值算命中率。**

**这才是公平对比。**

---

## 五、实测数据（bge-small 基线，已跑）

**当前已有结果**（只有 bge-small 装了）：

| 指标 | 数值 |
|---|---|
| 向量维度 | 512 |
| 模型体积 | 183 MB |
| 模型加载 | 4.93 秒 |
| 编码 100 个工具 | 0.81 秒 |
| **单条查询** | **6.3 毫秒** |
| **最优阈值** | **0.48** |
| Top-1 命中 | 87% |
| **Top-3 命中** | **100%** |
| 闲聊误触发 | 0% |

**注意这个结果**：**bge-small 的 Top-3 命中率已经是 100% 了。**

**这意味着什么**：

> **在"100 个工具"这个规模下，换更好的模型可能提升不大。**

**瓶颈不在模型质量，而在"工具描述写得够不够清楚"。**

**但换模型可能带来两个好处**：

1. **阈值余量更大**（最优阈值处的命中/误触发分离更清晰）
2. **工具更多时（500+）优势才会显现**

---

## 六、代码改了什么

### 改动 1：`tool_index.py` 支持模型切换

```python
# 之前
idx = ToolIndex()
idx.build(tools)

# 现在
idx = ToolIndex(model_key="qwen3")
idx.build(tools, "data/tool_vectors_qwen3.npy")
```

**命令行**：

```powershell
# 用 qwen3 建索引
python tool_index.py --model qwen3 --build

# 用 qwen3 查
python tool_index.py --model qwen3 --query "帮我算下房贷"
```

**向量文件按模型分开**：

```
data/
├── tool_vectors_bge-small.npy
├── tool_vectors_bge-m3.npy
└── tool_vectors_qwen3.npy
```

**互不覆盖。**

### 改动 2：三种模型的查询处理不一样

**这是最关键的技术点。**

```python
def build_query_text(query, model_key):
    key = model_key.lower()

    if key.startswith("qwen3"):
        # Qwen3 用完整的 instruct 模板
        return ("Instruct: Given a web search query, retrieve relevant passages "
                "that answer the query\nQuery:" + query)

    if key.startswith("bge-m3"):
        # bge-m3 不需要前缀
        return query

    # bge-small 等第一代 bge
    return "为这个句子生成表示以用于检索相关文章：" + query
```

**为什么这么重要**：

| 模型 | 查询处理 | 搞错了会怎样 |
|---|---|---|
| bge-small | 加中文前缀 | 召回率降 5~10% |
| bge-m3 | 不加前缀 | 分数偏移，阈值失效 |
| **qwen3** | **instruct 模板** | **效果大幅下降** |

**Qwen3-Embedding 的官方说明**：

> 查询侧应该用 instruct 格式，说明"我要检索什么"。
> 文档侧直接编码，不加任何前缀。

**如果按 bge 的方式给 qwen3 加中文前缀，效果会明显变差。**

### 改动 3：新增两个脚本

| 脚本 | 作用 |
|---|---|
| `embedding_models.py` | 模型注册表 + 状态检查 + 下载命令 |
| `compare_embeddings.py` | 三模型对比实验 |

---

## 七、实验步骤（完整流程）

### 步骤 1：确认基线

```powershell
& F:\AI\lora-lab\.venv311\Scripts\python.exe embedding_models.py --list
```

**应该看到 bge-small 已安装。**

### 步骤 2：跑基线数据

```powershell
& F:\AI\lora-lab\.venv311\Scripts\python.exe compare_embeddings.py --models bge-small
```

**记录结果**（已经跑过，见上面的表）。

### 步骤 3：下载 bge-m3

```powershell
$py = "<下载工具 venv>\Scripts\python.exe"

& $py -m modelscope.cli.cli download `
  --model AI-ModelScope/bge-m3 `
  --local_dir "../第二阶段_进阶应用/M3_RAG/models/bge-m3"
```

**约 5~15 分钟（看网速）。**

### 步骤 4：跑 bge-m3

```powershell
& F:\AI\lora-lab\.venv311\Scripts\python.exe compare_embeddings.py --models bge-small bge-m3
```

### 步骤 5：下载 Qwen3

```powershell
& $py -m modelscope.cli.cli download `
  --model Qwen/Qwen3-Embedding-0.6B `
  --local_dir "../第二阶段_进阶应用/M3_RAG/models/Qwen3-Embedding-0.6B"
```

**约 1.2 GB。**

### 步骤 6：三模型全对比

```powershell
& F:\AI\lora-lab\.venv311\Scripts\python.exe compare_embeddings.py
```

### 步骤 7：看结果

**输出会包含四张表**：

1. **模型规格**（维度、体积、加载时间、编码时间）
2. **检索质量**（各模型最优阈值下的 Top-1/Top-3 命中率、误触发率）
3. **检索速度**（单条查询毫秒数）
4. **各 Top-K 详解**

**最后会给选型建议。**

---

## 八、预期结果与解读

### 可能的三种结果

**结果 A：三个模型 Top-3 都是 100%**

**含义**：
- 100 个工具的规模，bge-small 已经够用
- **瓶颈在别处**（工具描述质量、测试集太小）
- **选 bge-small**（快、小）

**结果 B：qwen3 明显更好（比如 100% vs 93%）**

**含义**：
- 模型质量确实有影响
- **换 qwen3 值得**
- 代价：模型大 7 倍，加载慢

**结果 C：bge-m3 居中**

**含义**：
- 典型的"性价比最优点"
- **选 bge-m3**

### 一个重要的观察维度

**要看"阈值余量"**：

```
bge-small：
    该用工具最低分 0.473
    闲聊最高分     0.473
    → 两者几乎重合！阈值只能卡在 0.48，很脆弱

qwen3（可能）：
    该用工具最低分 0.62
    闲聊最高分     0.28
    → 分离度大，阈值 0.45~0.55 都能用，鲁棒
```

**分离度大 = 阈值好定 = 实际部署更稳。**

**这个指标比"命中率高几个百分点"更有价值。**

---

## 九、如果模型太大跑不动

**Qwen3-Embedding 有不同尺寸**：

| 模型 | 参数 | 体积 |
|---|---|---|
| Qwen3-Embedding-0.6B | 596M | 1.2 GB |
| Qwen3-Embedding-4B | 4B | 8 GB |
| Qwen3-Embedding-8B | 8B | 16 GB |

**0.6B 是 CPU 上能跑的最优选择。**

**4B/8B 需要显卡**（你的办公本跑不动，台式机上可以考虑）。

**bge 系列也有更大的**：

| 模型 | 参数 | 体积 |
|---|---|---|
| bge-small-zh-v1.5 | 24M | 183 MB |
| bge-base-zh-v1.5 | 102M | 409 MB |
| bge-large-zh-v1.5 | 326M | 1.3 GB |

**bge-large-zh-v1.5 也是一个"中档"选择**，如果你的 bge-m3 下载不顺利，可以改用这个。

---

## 十、文件清单

**新增**：

| 文件 | 作用 |
|---|---|
| `scripts/embedding_models.py` | 模型注册表 + 下载命令 |
| `scripts/compare_embeddings.py` | 三模型对比 |

**改动**：

| 文件 | 改了什么 |
|---|---|
| `scripts/tool_index.py` | 支持 `--model` 参数；三种模型的查询处理 |

**数据**：

| 文件 | 内容 |
|---|---|
| `data/embedding_compare.json` | 对比结果 |
| `data/tool_vectors_bge-small.npy` | bge-small 的向量 |
| `data/tool_vectors_bge-m3.npy` | （下载后生成） |
| `data/tool_vectors_qwen3.npy` | （下载后生成） |

---

## 十一、快速验证命令

**下载完模型后，一条命令看效果**：

```powershell
cd M8_上下文优化/scripts

# 1. 确认已安装
& F:\AI\lora-lab\.venv311\Scripts\python.exe embedding_models.py --list

# 2. 三模型对比
& F:\AI\lora-lab\.venv311\Scripts\python.exe compare_embeddings.py

# 3. 单独测某个模型的检索
& F:\AI\lora-lab\.venv311\Scripts\python.exe tool_index.py --model qwen3 --build
& F:\AI\lora-lab\.venv311\Scripts\python.exe tool_index.py --model qwen3 --query "帮我算下房贷"
```

---

## 十二、一句话总结

> **换 embedding 模型，换的是"理解语义的精度"。**
>
> **但 100 个工具的规模，bge-small 可能已经够用。**
>
> **换模型的真正价值，要看"阈值分离度"和"工具更多时的表现"。**
>
> **跑完对比你自己判断。**