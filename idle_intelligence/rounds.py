"""Dated local evidence directories. Never execute or follow files in a round."""

import os
import re
import shutil
import tempfile
from datetime import date
from pathlib import Path

from tracks.fields import require

from .inputs import linked

STAMP = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2})(?:-(0[2-9]|[1-9][0-9]{1,3}))?")
MATERIAL = re.compile(
    r"(?:research|insight|bounty|opensource)-[a-z0-9_-]{1,80}\.(?:csv|json|md|patch|py|txt)"
)
GUIDES = {"readme.md", "agent.md"}


def round_key(name):
    match = STAMP.fullmatch(name)
    if match:
        try:
            return date.fromisoformat(match[1]), int(match[2] or "1")
        except ValueError:
            pass
    return None


def plain(path, *, directory=False):
    if not os.path.lexists(path) or linked(path):
        return False
    return path.is_dir() if directory else path.is_file() and path.stat().st_nlink == 1


def latest_round(home):
    parent = home / "rounds"
    try:
        if not plain(parent, directory=True):
            return None
        folders = sorted(((key, p) for p in parent.iterdir() if (key := round_key(p.name))), reverse=True)
        for _, folder in folders:
            if plain(folder, directory=True) and all(plain(folder / f) for f in GUIDES | {"index.html"}):
                return folder.name
    except OSError:
        # Optional evidence must not prevent regeneration of the primary task dashboard.
        return None
    return None


def read_round(root, name, max_bytes):
    require(round_key(name), "轮次请用有效日期 YYYY-MM-DD，同日再跑可加 -02")
    parent = root / "rounds"
    folder = parent / name
    require(plain(parent, directory=True) and plain(folder, directory=True), "轮次路径异常或不存在")
    data = {}
    for path in folder.iterdir():
        require(len(data) < 64, "单轮快照最多 64 份材料")
        require(
            (path.name in GUIDES or path.name == "index.html" or MATERIAL.fullmatch(path.name))
            and plain(path),
            f"请检查轮次目录中的文件名、类型或链接 {path.name}",
        )
        with path.open("rb") as stream:
            content = stream.read(max_bytes + 1)
        require(len(content) <= max_bytes, f"{path.name} 超过单文件上限 {max_bytes // 1024} KB")
        require("\x00" not in content.decode("utf-8"), f"{path.name} 需为 UTF-8 文本")
        data[path.name] = content
    require(data.keys() >= GUIDES, "轮次缺少 readme.md 或 agent.md")
    return data


def archive_round(history, home, name, max_bytes, prior=None):
    data = read_round(home, name, max_bytes)
    parent = history / "rounds"
    folder = parent / name
    if os.path.lexists(parent):
        require(plain(parent, directory=True), "轮次历史路径异常")
    if os.path.lexists(folder):
        if prior is None:
            prior = read_round(history, name, max_bytes)
        changes = sorted(f for f in data.keys() | prior.keys() if data.get(f) != prior.get(f))
        require(not changes, f"该轮次已归档，以下材料有变化，请另建轮次 {'、'.join(changes)}")
    else:
        parent.mkdir(parents=True, exist_ok=True)
        staging_root = (
            history / ".git" / "idle-round-staging"
            if (history / ".git").is_dir()
            else history / ".round-staging"
        )
        if os.path.lexists(staging_root):
            require(plain(staging_root, directory=True), "轮次临时目录异常")
        else:
            staging_root.mkdir(parents=True)
        staging = Path(tempfile.mkdtemp(dir=staging_root, prefix=f".{name}-"))
        try:
            for filename, content in data.items():
                with (staging / filename).open("xb") as stream:
                    stream.write(content)
            staging.rename(folder)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
    return {f"rounds/{name}/{filename}": content for filename, content in data.items()}
