r"""
result_io.py —— 结果文件与日志管理（M9）

═══════════════════════════════════════════════════════════════════════════════
【解决什么问题】

    之前的问题：
        ① 本地和云端跑同一个实验，结果互相覆盖
        ② 跑完只有 JSON，没有过程日志
        ③ 想看"这次跑的和上次有什么不同"，无从对比

    这个模块提供：
        ① 每次运行生成【唯一目录】，绝不覆盖
        ② 同时保存 JSON（结构化）和 log（可读过程）
        ③ 目录里带 provider、模型、时间戳

═══════════════════════════════════════════════════════════════════════════════
【目录结构】

    结果/
    ├── runs/
    │   ├── 20261209_153045_exp1_native_dashscope/
    │   │   ├── result.json          ← 结构化结果
    │   │   ├── run.log              ← 完整过程日志
    │   │   └── meta.json            ← 运行元信息
    │   ├── 20261209_152810_exp1_native_local/
    │   │   └── ...
    │   └── ...
    ├── latest_exp1_native_dashscope.json    ← 最新一次的快捷方式
    └── ...

═══════════════════════════════════════════════════════════════════════════════
【用法】

    from result_io import RunRecorder

    rec = RunRecorder("exp1_native", provider="dashscope", model="qwen-plus")

    rec.log("开始跑 T1")
    rec.log("回答：...")
    rec.record({"id": "T1", "score": 100})

    path = rec.finish({"summary": {...}})
    # → 结果/runs/20261209_153045_exp1_native_dashscope/
"""

import json
import os
import shutil
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


HERE = os.path.dirname(os.path.abspath(__file__))
RESULT_ROOT = os.path.abspath(os.path.join(HERE, "..", "结果"))
RUNS_DIR = os.path.join(RESULT_ROOT, "runs")


class RunRecorder:
    """
    一次运行的记录器。

    职责：
        1. 建唯一目录（时间戳 + provider）
        2. 收集过程中的日志
        3. 最后统一落盘
    """

    def __init__(self, experiment, provider=None, model=None,
                 result_root=None, echo=True):
        """
        Args:
            experiment:   实验名，如 "exp1_native"
            provider:     local / dashscope
            model:        模型名
            result_root:  结果根目录（默认 ../结果）
            echo:         是否同时打印到控制台
        """
        self.experiment = experiment
        self.provider = provider or "default"
        self.model = model or ""
        self.echo = echo

        root = result_root or RESULT_ROOT
        self.runs_dir = os.path.join(root, "runs")
        self.root = root

        # ---- 建唯一目录 ----
        stamp = time.strftime("%Y%m%d_%H%M%S")
        dir_name = "%s_%s_%s" % (stamp, experiment, self.provider)
        self.dir = os.path.join(self.runs_dir, dir_name)

        # 防止同一秒内冲突
        n = 1
        while os.path.exists(self.dir):
            self.dir = os.path.join(self.runs_dir, "%s_%d" % (dir_name, n))
            n += 1

        os.makedirs(self.dir, exist_ok=True)

        self.log_path = os.path.join(self.dir, "run.log")
        self.result_path = os.path.join(self.dir, "result.json")
        self.meta_path = os.path.join(self.dir, "meta.json")

        self._log_f = open(self.log_path, "w", encoding="utf-8")
        self.records = []
        self.started = time.time()

        self.log("=" * 70)
        self.log("实验：%s" % experiment)
        self.log("供应商：%s  模型：%s" % (self.provider, self.model or "（未指定）"))
        self.log("开始时间：%s" % time.strftime("%Y-%m-%d %H:%M:%S"))
        self.log("目录：%s" % self.dir)
        self.log("=" * 70)
        self.log("")

    # --------------------------------------------------------
    # 写日志
    # --------------------------------------------------------
    def log(self, msg=""):
        """写一行日志。"""
        ts = time.strftime("%H:%M:%S")
        line = "[%s] %s" % (ts, msg) if msg else ""

        self._log_f.write(line + "\n")
        self._log_f.flush()

        if self.echo:
            print(line)

    def log_block(self, title, content, indent=2):
        """写一段带标题的日志。"""
        self.log(title)
        pad = " " * indent
        for ln in str(content).split("\n"):
            self.log(pad + ln)

    # --------------------------------------------------------
    # 记录一条结果
    # --------------------------------------------------------
    def record(self, item):
        """加一条结构化结果。"""
        self.records.append(item)

    # --------------------------------------------------------
    # 收尾
    # --------------------------------------------------------
    def finish(self, extra=None):
        """
        收尾：写 result.json、meta.json，更新 latest 快捷方式。

        Args:
            extra: 额外的顶层字段（如 summary）

        Returns:
            结果目录路径
        """
        elapsed = time.time() - self.started

        self.log("")
        self.log("=" * 70)
        self.log("结束时间：%s" % time.strftime("%Y-%m-%d %H:%M:%S"))
        self.log("总耗时：%.1f 秒" % elapsed)
        self.log("=" * 70)

        # ---- result.json ----
        data = {
            "experiment": self.experiment,
            "provider": self.provider,
            "model": self.model,
            "started": time.strftime("%Y-%m-%d %H:%M:%S",
                                     time.localtime(self.started)),
            "elapsed_seconds": round(elapsed, 1),
            "results": self.records,
        }
        if extra:
            data.update(extra)

        with open(self.result_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

        # ---- meta.json ----
        meta = {
            "experiment": self.experiment,
            "provider": self.provider,
            "model": self.model,
            "dir": self.dir,
            "started_at": self.started,
            "elapsed_seconds": round(elapsed, 1),
            "record_count": len(self.records),
            "log_file": self.log_path,
            "result_file": self.result_path,
        }
        with open(self.meta_path, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)

        self._log_f.close()

        # ---- latest 快捷方式 ----
        self._update_latest(data)

        return self.dir

    def _update_latest(self, data):
        """
        在 结果/ 根目录留一个 latest 副本，方便快速查看。

        文件名：latest_<experiment>_<provider>.json
        """
        try:
            latest_name = "latest_%s_%s.json" % (self.experiment, self.provider)
            latest_path = os.path.join(self.root, latest_name)

            # 加一条说明字段，指向真实目录
            data_with_ref = dict(data)
            data_with_ref["_run_dir"] = self.dir
            data_with_ref["_log_file"] = self.log_path

            with open(latest_path, "w", encoding="utf-8") as f:
                json.dump(data_with_ref, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    # --------------------------------------------------------
    # 上下文管理器支持（可选）
    # --------------------------------------------------------
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if not self._log_f.closed:
            if exc_type:
                self.log("")
                self.log("!! 异常退出：%s" % exc_val)
            self._log_f.close()
        return False


# ═══════════════════════════════════════════════════════════════════════════
# 辅助：列出/清理历史运行
# ═══════════════════════════════════════════════════════════════════════════
def list_runs(experiment=None, provider=None):
    """列出历史运行。"""
    if not os.path.isdir(RUNS_DIR):
        return []

    out = []
    for name in sorted(os.listdir(RUNS_DIR), reverse=True):
        d = os.path.join(RUNS_DIR, name)

        if not os.path.isdir(d):
            continue

        # 目录名格式：20261209_153045_exp1_native_dashscope
        parts = name.split("_", 2)
        if len(parts) < 3:
            continue

        rest = parts[2]
        # rest = "exp1_native_dashscope"
        # 从后往前找已知 provider
        prov = None
        exp = rest
        for p in ("dashscope", "local", "default"):
            if rest.endswith("_" + p):
                prov = p
                exp = rest[:-(len(p) + 1)]
                break

        if experiment and exp != experiment:
            continue
        if provider and prov != provider:
            continue

        meta_path = os.path.join(d, "meta.json")
        meta = {}
        if os.path.exists(meta_path):
            try:
                with open(meta_path, encoding="utf-8") as f:
                    meta = json.load(f)
            except Exception:
                pass

        out.append({
            "dir": d,
            "name": name,
            "experiment": exp,
            "provider": prov,
            "meta": meta,
        })

    return out


def cleanup_old_runs(keep=20, dry_run=False):
    """
    清理旧的运行目录，只保留最近 N 个。

    Args:
        keep:     保留几个
        dry_run:  只打印，不真删
    """
    runs = list_runs()
    if len(runs) <= keep:
        print("当前 %d 个运行，不需要清理（保留 %d 个）" % (len(runs), keep))
        return

    to_delete = runs[keep:]

    print("将删除 %d 个旧运行：" % len(to_delete))
    for r in to_delete:
        print("  %s" % r["name"])
        if not dry_run:
            shutil.rmtree(r["dir"], ignore_errors=True)

    if dry_run:
        print()
        print("（dry-run 模式，没有真删）")


# ═══════════════════════════════════════════════════════════════════════════
# 自测
# ═══════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    print("=" * 70)
    print("result_io 自测")
    print("=" * 70)
    print()

    # ---- 测试 1：创建两次运行，验证不覆盖 ----
    print("【测试 1：连跑两次，目录不冲突】")
    print()

    for i in (1, 2):
        rec = RunRecorder("selftest", provider="dashscope",
                          model="qwen-plus", echo=False)
        rec.log("这是第 %d 次运行" % i)
        rec.record({"round": i, "score": i * 10})
        d = rec.finish({"note": "自测用"})
        print("  第 %d 次 → %s" % (i, os.path.basename(d)))

    print()

    # ---- 测试 2：列出运行 ----
    print("【测试 2：列出所有自测运行】")
    print()
    runs = list_runs(experiment="selftest")
    for r in runs:
        print("  %s（provider=%s）" % (r["name"], r["provider"]))
    print()

    # ---- 测试 3：检查文件 ----
    print("【测试 3：检查一个运行的文件】")
    print()
    if runs:
        d = runs[0]["dir"]
        for fn in sorted(os.listdir(d)):
            p = os.path.join(d, fn)
            print("  %-16s %d 字节" % (fn, os.path.getsize(p)))
        print()
        print("  run.log 内容：")
        with open(os.path.join(d, "run.log"), encoding="utf-8") as f:
            for line in f:
                print("    " + line.rstrip())
    print()

    # ---- 清理自测产物 ----
    print("【清理自测产物】")
    for r in runs:
        shutil.rmtree(r["dir"], ignore_errors=True)
    # 清 latest
    for p in os.listdir(RESULT_ROOT):
        if p.startswith("latest_selftest"):
            os.remove(os.path.join(RESULT_ROOT, p))

    print("  已清理")
    print()
    print("=" * 70)
    print("自测完成")
    print("=" * 70)