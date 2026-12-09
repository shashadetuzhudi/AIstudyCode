r"""
task_state.py —— 任务状态管理（M9）

═══════════════════════════════════════════════════════════════════════════════
【这个文件做什么】

    让 Agent 任务能"中断续跑"。

    问题：
        一个 5 步任务跑到第 3 步，进程崩了。
        没有状态管理 → 重头再来，前 3 步的花费全废。

    解法：
        每完成一步就存盘。
        重启时读回状态，从断点继续。

═══════════════════════════════════════════════════════════════════════════════
【状态结构】

    {
      "goal": "查三部动漫的制作公司",
      "steps": [
        {"id": 1, "action": "search_knowledge", "args": {...},
         "status": "done", "result": "..."},
        {"id": 2, "action": "search_knowledge", "args": {...},
         "status": "running"},
        {"id": 3, "action": "calculator", "status": "pending"}
      ],
      "current_step": 2,
      "created_at": "...",
      "updated_at": "..."
    }

═══════════════════════════════════════════════════════════════════════════════
【三个关键设计】

    ① 步骤 ID 唯一 → 防止重复执行
    ② 每步存盘 → 崩溃也能恢复
    ③ 幂等标记 → 非幂等工具（如发邮件）要特别小心

═══════════════════════════════════════════════════════════════════════════════
【用法】

    from task_state import TaskState

    state = TaskState("查三部动漫", path="task.json")

    # 记录一步
    state.add_step("search_knowledge", {"query": "芙莉莲"}, "Madhouse")

    # 检查某步做过没有
    if state.is_done("search_knowledge", {"query": "芙莉莲"}):
        print("已经查过了，跳过")

    # 看进度
    print(state.summary())
"""

import json
import os
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


class TaskState:
    """任务状态。"""

    def __init__(self, goal, path=None, auto_load=True):
        """
        Args:
            goal:      任务目标（一句话描述）
            path:      状态文件路径（None 表示不持久化）
            auto_load: 是否自动加载已存在的状态
        """
        self.goal = goal
        self.path = path
        self.steps = []
        self.created_at = None
        self.updated_at = None

        if auto_load and path and os.path.exists(path):
            self.load()

        if self.created_at is None:
            self.created_at = time.strftime("%Y-%m-%d %H:%M:%S")

    # --------------------------------------------------------
    # 加一步
    # --------------------------------------------------------
    def add_step(self, action, args, result, status="done"):
        """
        记录一步。

        Args:
            action: 工具名
            args:   参数字典
            result: 执行结果
            status: done / failed
        """
        step = {
            "id": len(self.steps) + 1,
            "action": action,
            "args": args,
            "result": result,
            "status": status,
            "timestamp": time.strftime("%H:%M:%S"),
        }
        self.steps.append(step)
        self.save()
        return step

    # --------------------------------------------------------
    # 查某步做过没有（防重复执行）
    # --------------------------------------------------------
    def find_step(self, action, args):
        """
        查找是否已有相同的 (action, args) 且成功的步骤。

        Returns:
            step dict 或 None
        """
        args_key = json.dumps(args, sort_keys=True, ensure_ascii=False)
        for s in self.steps:
            if s["action"] != action:
                continue
            if s["status"] != "done":
                continue
            s_key = json.dumps(s["args"], sort_keys=True, ensure_ascii=False)
            if s_key == args_key:
                return s
        return None

    def is_done(self, action, args):
        """这步做过没有。"""
        return self.find_step(action, args) is not None

    # --------------------------------------------------------
    # 持久化
    # --------------------------------------------------------
    def save(self):
        """存盘。"""
        if not self.path:
            return

        self.updated_at = time.strftime("%Y-%m-%d %H:%M:%S")

        data = {
            "goal": self.goal,
            "steps": self.steps,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def load(self):
        """读盘。"""
        if not self.path or not os.path.exists(self.path):
            return False

        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            self.goal = data.get("goal", self.goal)
            self.steps = data.get("steps", [])
            self.created_at = data.get("created_at")
            self.updated_at = data.get("updated_at")
            return True
        except Exception:
            return False

    def reset(self):
        """清空状态（重新开始）。"""
        self.steps = []
        self.created_at = time.strftime("%Y-%m-%d %H:%M:%S")
        self.save()

    # --------------------------------------------------------
    # 统计
    # --------------------------------------------------------
    def summary(self):
        """任务进度摘要。"""
        done = sum(1 for s in self.steps if s["status"] == "done")
        failed = sum(1 for s in self.steps if s["status"] == "failed")

        return {
            "goal": self.goal,
            "total_steps": len(self.steps),
            "done": done,
            "failed": failed,
            "steps": [
                {
                    "id": s["id"],
                    "action": s["action"],
                    "status": s["status"],
                    "result_preview": str(s.get("result", ""))[:60],
                }
                for s in self.steps
            ],
        }

    def print_progress(self):
        """打印进度（给实验用）。"""
        print("  任务：%s" % self.goal)
        print("  进度：%d 步已完成" % sum(1 for s in self.steps if s["status"] == "done"))
        print()
        for s in self.steps:
            mark = "✅" if s["status"] == "done" else "❌"
            print("    %s 第 %d 步：%s(%s)" % (
                mark, s["id"], s["action"],
                json.dumps(s["args"], ensure_ascii=False)[:40]))
            print("       结果：%s" % str(s.get("result", ""))[:70])


# ═══════════════════════════════════════════════════════════════════════════
# 自测
# ═══════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    import tempfile

    print("=" * 70)
    print("TaskState 自测")
    print("=" * 70)
    print()

    tmp = os.path.join(tempfile.gettempdir(), "test_task_state.json")
    if os.path.exists(tmp):
        os.remove(tmp)

    # ---- 测试 1：基本操作 ----
    print("【测试 1：基本操作】")
    st = TaskState("查三部动漫的制作公司", path=tmp)

    st.add_step("search_knowledge", {"query": "芙莉莲"}, '{"company": "Madhouse"}')
    st.add_step("search_knowledge", {"query": "孤独摇滚"}, '{"company": "CloverWorks"}')

    print("  加了 2 步")
    print("  查芙莉莲做过吗：%s" % st.is_done("search_knowledge", {"query": "芙莉莲"}))
    print("  查咒术回战做过吗：%s" % st.is_done("search_knowledge", {"query": "咒术回战"}))
    print()

    # ---- 测试 2：持久化 ----
    print("【测试 2：持久化后重新加载】")
    st2 = TaskState("（会被覆盖）", path=tmp)

    print("  重新加载的 goal：%s" % st2.goal)
    print("  重新加载的步数：%d" % len(st2.steps))
    print("  查芙莉莲做过吗：%s" % st2.is_done("search_knowledge", {"query": "芙莉莲"}))
    print()

    # ---- 测试 3：参数顺序无关 ----
    print("【测试 3：参数顺序无关】")
    st2.add_step("test_tool", {"a": 1, "b": 2}, "ok")
    print("  {'a':1,'b':2} 做过吗：%s" % st2.is_done("test_tool", {"a": 1, "b": 2}))
    print("  {'b':2,'a':1} 做过吗：%s" % st2.is_done("test_tool", {"b": 2, "a": 1}))
    print("  （应该都是 True）")
    print()

    # ---- 测试 4：进度摘要 ----
    print("【测试 4：进度摘要】")
    st2.print_progress()
    print()

    # ---- 清理 ----
    os.remove(tmp)

    print("=" * 70)
    print("自测完成")
    print("=" * 70)