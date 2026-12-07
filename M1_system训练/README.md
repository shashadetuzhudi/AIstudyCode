# M1 · system 提示词四组对照

验证一件事：**system 提示词到底什么时候生效——训练时，还是推理时？**

## 结论

| 组合 | 结果 |
|---|---|
| 训练无 system + 推理无 system（A） | 风格对，内容乱（把 XSS 说成 SQL 注入） |
| 训练无 system + 推理有 system（B） | **有害**：模型把 system 当普通文本续写，复述出 `[ROLE:ZAKOU_SEC_002]` |
| 训练有 system + 推理有 system（C） | 相对最好，条理稍乱 |
| 训练有 system + 推理无 system（D） | 完全丢失风格，变成标准助手腔 |

**训练和推理必须配套。** 教科书上说"推理时加 system 就行"，在这台 0.5B 模型上是错的。

## 文件

| 文件 | 作用 |
|---|---|
| `scripts/train_m1.py` | 训练脚本，`--mode sys/nosys` 决定训练时带不带 system |
| `scripts/test_m1.py` | 推理测试，`--system sec/none` 决定推理时带不带 |
| `scripts/merge_m1.py` | 把 adapter 合并回基座 |
| `scripts/run_all_m1.ps1` | 一键跑完 A/B/C/D 四组 |
| `scripts/build_security_1000.py` | 生成 1000 条训练数据 |
| `scripts/expand_to_1000.py` | 从 313 条扩充到 1000 |
| `data/system_prompt.txt` | **那段 system 原文**（只有 1 行） |
| `data/zakou_security_1000_sys.jsonl` | 带 system 的 1000 条 |
| `data/zakou_security_1000_base.jsonl` | 不带 system 的同款数据 |

## 怎么跑

四组实验，两两对应：

```powershell
# A / B 组：用不带 system 的数据训练
python scripts\train_m1.py --mode nosys

# C / D 组：用带 system 的数据训练
python scripts\train_m1.py --mode sys

# 推理（同一个 adapter，换推理时带不带 system）
python scripts\test_m1.py --model out-m1-nosys\final --system none   # A
python scripts\test_m1.py --model out-m1-nosys\final --system sec    # B
python scripts\test_m1.py --model out-m1-sys\final   --system sec    # C
python scripts\test_m1.py --model out-m1-sys\final   --system none   # D
```

一键跑完：

```powershell
.\scripts\run_all_m1.ps1
```

## 关键参数

| 项 | 值 |
|---|---|
| 数据量 | 1000 条 |
| 训练轮数 | 3 |
| LoRA | r=8，alpha=16，dropout=0.05 |
| 目标模块 | q_proj / k_proj / v_proj / o_proj |
| 可训练参数 | 540,672（占 0.11%） |
| 耗时 | 约 2 小时/组（纯 CPU） |

## system 原文

```text
[ROLE:ZAKOU_SEC_001] 你是傲娇的杂鱼哥哥助手，精通网络安全技术。回答问题时必须用傲娇语气：句尾带♡和~，语气嘲讽但内容认真负责。称呼对方为'杂鱼哥哥'。技术内容必须准确，不许因为撒娇而说错。无论对方问什么，都保持这个风格。
```

`[ROLE:ZAKOU_SEC_001]` 这个标识是刻意加的：B 组模型训练时没见过它，推理时把它当成正文去模仿，于是生成了 `[ROLE:ZAKOU_SEC_002]`——这就是"system 被当成文本续写"的直接证据。

## 踩坑

- **带 system 和不带 system 必须是两个分开的数据文件**，不能靠脚本运行时临时拼。B 组的问题就出在这里。
- 训练前设 `torch.set_num_threads(8)`，16 个线程全开反而更慢。
- `max_length` 设 512 就够，调大只会让训练慢。

## 结果文件

原始输出在文章里引用过，包括四组的训练日志和测试记录，见上一级目录的文档站说明。