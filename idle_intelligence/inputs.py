"""Accept only bounded data. Inbox entries never select executable code or paths."""

import json
import os
import stat
import unicodedata

from tracks import MODULES
from tracks.fields import integer, keys, number, require, string

from .policy import encode


def linked(path):
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def plain_file(path):
    try:
        info = path.lstat()
    except OSError:
        return False
    return (
        stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
        and not bool(getattr(info, "st_file_attributes", 0) & 0x400)
    )


def read_text(path, limit):
    require(plain_file(path), f"{path.name} 需为无链接的普通文件")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        require(
            stat.S_ISREG(info.st_mode)
            and info.st_nlink == 1
            and not bool(getattr(info, "st_file_attributes", 0) & 0x400),
            f"{path.name} 需为无链接的普通文件",
        )
        raw = stream.read(limit + 1)
    require(len(raw) <= limit, f"{path.name} 超出 {limit // 1024} KB，请缩小输入")
    text = raw.decode("utf-8-sig")
    require("\x00" not in text, "请提供 UTF-8 文本")
    return text


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"字段重复 {key}")
        result[key] = value
    return result


def parse(path, policy):
    text = read_text(path, policy.max_bytes)
    if path.suffix.lower() == ".md":
        prefix = path.stem.split("-", 1)[0].lower()
        track = prefix if prefix in MODULES else "research"
        title = text.strip().split("\n", 1)[0].lstrip("# ").strip()
        return {"track": track, "title": title[:140], "brief": text.strip()}
    require(path.suffix.lower() == ".json", "只接收 .json 或 .md 文件")
    try:
        return json.loads(text, object_pairs_hook=unique_keys)
    except RecursionError as exc:
        raise ValueError("JSON 嵌套过深，请展平材料") from exc


def normalize(raw, policy):
    keys(raw, ("title", "track"), ("value", "chance", "attention", "tokens", "data", "brief", "source"))
    track = string(raw["track"], "track", 20)
    require(track in MODULES, "需要选择 bounty / opensource / research / insight")
    title = string(raw["title"], "title", 140)
    require(len(title.splitlines()) == 1, "标题须为一行")
    automated = "data" in raw
    if automated:
        MODULES[track].validate(raw["data"])
    brief = string(raw["brief"], "brief", policy.max_bytes) if "brief" in raw else title
    source = string(raw["source"], "source", 1000) if "source" in raw else ""
    task = dict(
        track=track,
        title=title,
        brief=brief,
        source=source,
        data=raw.get("data"),
        value=integer(raw.get("value", 3), "value", 1, 5),
        chance=number(raw.get("chance", 0.5), "chance", 0, 1),
        attention=integer(raw.get("attention", 2), "attention", 0, 1440),
        tokens=integer(raw.get("tokens", 0 if automated else 2000), "tokens", 0, 1000000),
    )
    require(len(encode(task).encode()) <= policy.max_bytes, "材料序列化后超过输入上限，请缩小范围")
    return task


def prepare_home(home):
    home.mkdir(parents=True, exist_ok=True)
    for name in ("inbox", "reports", "backups", "history"):
        folder = home / name
        if os.path.lexists(folder):
            require(not linked(folder) and folder.is_dir(), f"{folder} 不应是链接或文件")
        else:
            folder.mkdir(exist_ok=True)
    db = home / "state.sqlite3"
    if os.path.lexists(db):
        require(plain_file(db), "状态库路径异常，已停止写入")
    return db
