"""Short, resumable, strictly serial batches with cooperative resource checks."""

import errno
import os
import shutil
import time
from contextlib import contextmanager
from pathlib import Path

from tracks.fields import integer, require

from .engine import TERMINAL
from .inputs import linked, parse, plain_file


@contextmanager
def exclusive(home, name="run"):
    lockfile = home / f".{name}.lock"
    if os.path.lexists(lockfile):
        require(plain_file(lockfile), "锁文件异常")
    with lockfile.open("a+b") as lock:
        if not lock.tell():
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise ValueError("已有批次在处理这个工作区，请稍后重试") from exc
            raise
        try:
            yield
        finally:
            if os.name == "nt":
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock, fcntl.LOCK_UN)


def available_memory_mb():
    """Available physical memory, or unknown on an unsupported platform."""
    if os.name == "nt":
        import ctypes

        class MemoryStatus(ctypes.Structure):
            _fields_ = [
                ("length", ctypes.c_uint32),
                ("load", ctypes.c_uint32),
                ("total", ctypes.c_uint64),
                ("available", ctypes.c_uint64),
                ("rest", ctypes.c_uint64 * 5),
            ]

        state = MemoryStatus()
        state.length = ctypes.sizeof(state)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(state)):
            return state.available // 1024**2
    else:
        try:
            for line in Path("/proc/meminfo").read_text(encoding="ascii").splitlines():
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) // 1024
        except (OSError, ValueError, IndexError):
            return None
    return None


def headroom(home, limits):
    mb = 1024**2
    memory = available_memory_mb()
    if memory is not None and memory < limits["min_available_memory_mb"]:
        return f"可用内存仅 {memory} MB，稍后运行 run 继续"
    try:
        if shutil.disk_usage(home).free < limits["min_free_mb"] * mb:
            return "磁盘余量不足，请腾出空间后继续"
    except OSError:
        return "工作区容量检查失败，请检查权限或临时 I/O 错误后继续"
    size = 0
    walk_errors = []
    for root, folders, files in os.walk(home, onerror=walk_errors.append):
        if walk_errors:
            return "工作区容量检查失败，请检查权限或临时 I/O 错误后继续"
        kept = []
        for name in folders:
            try:
                if not linked(Path(root) / name):
                    kept.append(name)
            except FileNotFoundError:
                pass
            except OSError:
                return "工作区容量检查失败，请检查权限或临时 I/O 错误后继续"
        folders[:] = kept
        for name in files:
            try:
                size += os.lstat(os.path.join(root, name)).st_size
            except FileNotFoundError:
                continue
            except OSError:
                return "工作区容量检查失败，请检查权限或临时 I/O 错误后继续"
            if size >= limits["workspace_mb"] * mb:
                return "工作区已达容量上限，请先备份并整理"
    if walk_errors:
        return "工作区容量检查失败，请检查权限或临时 I/O 错误后继续"
    return None


def ranked(tasks, policy):
    order = {"checking": 0, "decision": 1, "review": 2, "working": 3, "ready": 4, "new": 5}
    tasks = list(tasks)
    blocked = {t["id"] for t in tasks if t.get("topic_state", {}).get("status", "active") != "active"}
    active = (
        t for t in tasks if t["stage"] not in TERMINAL and not t["paused"]
        and t.get("research", {}).get("topic") not in blocked
    )
    return sorted(active, key=lambda t: (order[t["stage"]], -policy.score(t), t["id"]))


def run(engine, limit=None, tokens=None, minutes=None, *, seconds=None, until_task=None, until_deliveries=None):
    store, policy = engine.store, engine.policy
    limits = policy.limits
    cap = integer(limit if limit is not None else limits["batch"], "批次", 1, limits["batch"])
    tokens = integer(
        limits["planned_tokens"] if tokens is None else tokens, "预计 Token", 0, limits["planned_tokens"]
    )
    minutes = integer(
        limits["max_attention_minutes"] if minutes is None else minutes,
        "预计注意力",
        0,
        limits["max_attention_minutes"],
    )
    seconds = integer(seconds if seconds is not None else limits["seconds"], "本次秒数", 1, limits["seconds"])
    if until_task is not None:
        store.get(until_task)
    if until_deliveries is not None:
        integer(until_deliveries, "交付数", 1, 100)
    start_deliveries = None
    end = time.monotonic() + seconds
    report = {"added": [], "processed": [], "deferred": [], "errors": [], "stop": "", "stop_kind": None}

    def goal_reached():
        if until_task is not None and until_task in report["processed"]:
            report["target_stop"] = f"已处理指定任务 #{until_task}，本次条件达到"
        elif until_deliveries is not None and store.delivery_count() - start_deliveries >= until_deliveries:
            report["target_stop"] = f"本批次新增交付达到 {until_deliveries} 项"
        return bool(report.get("target_stop"))

    def stop():
        if goal_reached():
            return True
        if time.monotonic() >= end:
            report["stop"] = "本轮时间已用完，下次 run 继续"
            report["stop_kind"] = "controlled"
        else:
            reason = headroom(store.home, limits)
            if time.monotonic() >= end:
                report["stop"] = "本轮时间已用完，下次 run 继续"
                report["stop_kind"] = "controlled"
            else:
                report["stop"] = reason or ""
                report["stop_kind"] = "error" if reason else None
        return bool(report["stop"])

    with exclusive(store.home):
        if until_deliveries is not None:
            start_deliveries = store.delivery_count()
        if stop():
            return report
        inbox = store.home / "inbox"
        try:
            paths = sorted(inbox.iterdir())
        except FileNotFoundError:
            paths = []
        for path in paths:
            if path.suffix.lower() not in (".json", ".md"):
                continue
            if time.monotonic() >= end:
                report["stop"] = "达到时间上限，下次 run 继续"
                report["stop_kind"] = "controlled"
                return report
            if goal_reached():
                return report
            try:
                uid, created = engine.add(parse(path, policy), path.name)
                if created:
                    report["added"].append(uid)
                    if stop():
                        return report
                    if len(report["added"]) >= cap:
                        break
            except (ValueError, OSError) as exc:
                report["errors"].append(f"{path.name} · {exc}")
        if time.monotonic() >= end:
            report["stop"] = "达到时间上限，下次 run 继续"
            report["stop_kind"] = "controlled"
            return report
        for task in ranked(store.tasks(), policy):
            if len(report["processed"]) >= cap:
                break
            if task["stage"] not in ("checking", "ready"):
                continue
            if task["track"] not in policy.enabled:
                report["deferred"].append(task["id"])
                continue
            if task["stage"] == "checking" and task["data"] is None:
                continue
            if task["stage"] == "ready" and task["track"] == "research" and not task.get("research"):
                report["deferred"].append(task["id"])
                continue
            if task["stage"] == "ready" and not policy.fits(task, tokens, minutes):
                report["deferred"].append(task["id"])
                continue
            # Never walk the workspace once per idle candidate or deferred task.
            if stop():
                break
            worked = False
            try:
                if task["stage"] == "ready":
                    task = engine.execute(task)
                    worked = True
                    tokens -= task["tokens"]
                    minutes -= task["attention"]
                if task["stage"] == "checking" and not stop():
                    engine.check(task)
                    worked = True
            except (ValueError, OSError) as exc:
                report["errors"].append(f"#{task['id']} · {exc}")
            if worked:
                report["processed"].append(task["id"])
            if report["stop"] or goal_reached() or (worked and stop()):
                break
    if time.monotonic() >= end and not report["stop"]:
        report["stop"] = "本轮时间已用完，下次 run 继续"
        report["stop_kind"] = "controlled"
    return report
