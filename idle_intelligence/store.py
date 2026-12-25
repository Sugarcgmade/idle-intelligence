"""SQLite event log with version-checked writes and replay-safe feedback."""

import hashlib
import json
import os
import sqlite3
import tempfile
import unicodedata
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from tracks.fields import integer, require, string

from .inputs import plain_file, prepare_home
from .policy import digest, encode

SCHEMA = """
CREATE TABLE IF NOT EXISTS task (
  id INTEGER PRIMARY KEY,
  fingerprint TEXT NOT NULL UNIQUE,
  revision INTEGER NOT NULL,
  body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS event (
  seq INTEGER PRIMARY KEY,
  task INTEGER NOT NULL REFERENCES task(id),
  revision INTEGER NOT NULL,
  at TEXT NOT NULL,
  actor TEXT NOT NULL,
  action TEXT NOT NULL,
  note TEXT NOT NULL,
  detail TEXT NOT NULL,
  UNIQUE(task, revision)
);
CREATE TABLE IF NOT EXISTS receipt (
  ref TEXT PRIMARY KEY NOT NULL,
  task INTEGER NOT NULL REFERENCES task(id),
  kind TEXT NOT NULL,
  amount INTEGER NOT NULL CHECK(amount >= 0),
  note TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS receipt_task ON receipt(task);
PRAGMA user_version = 1;
"""

TABLE_COLUMNS = {
    "task": (
        ("id", "INTEGER", 0, 1),
        ("fingerprint", "TEXT", 1, 0),
        ("revision", "INTEGER", 1, 0),
        ("body", "TEXT", 1, 0),
    ),
    "event": (
        ("seq", "INTEGER", 0, 1),
        ("task", "INTEGER", 1, 0),
        ("revision", "INTEGER", 1, 0),
        ("at", "TEXT", 1, 0),
        ("actor", "TEXT", 1, 0),
        ("action", "TEXT", 1, 0),
        ("note", "TEXT", 1, 0),
        ("detail", "TEXT", 1, 0),
    ),
    "receipt": (
        ("ref", "TEXT", 1, 1),
        ("task", "INTEGER", 1, 0),
        ("kind", "TEXT", 1, 0),
        ("amount", "INTEGER", 1, 0),
        ("note", "TEXT", 1, 0),
    ),
}
UNIQUE_INDEXES = {
    "task": {("fingerprint",)},
    "event": {("task", "revision")},
    "receipt": {("ref",)},
}
FOREIGN_KEYS = {
    "task": set(),
    "event": {("task", "task", "id", "NO ACTION", "NO ACTION", "NONE")},
    "receipt": {("task", "task", "id", "NO ACTION", "NO ACTION", "NONE")},
}
OUTCOME_KINDS = {
    "accepted": "declined",
    "declined": "accepted",
    "replicated": "refuted",
    "refuted": "replicated",
}


def normalized_sql(sql):
    result = []
    index = 0
    while index < len(sql):
        if sql.startswith("--", index):
            end = sql.find("\n", index + 2)
            index = len(sql) if end < 0 else end + 1
            result.append(" ")
        elif sql.startswith("/*", index):
            end = sql.find("*/", index + 2)
            index = len(sql) if end < 0 else end + 2
            result.append(" ")
        elif sql[index] == "'":
            index += 1
            while index < len(sql):
                if sql[index] == "'":
                    if index + 1 < len(sql) and sql[index + 1] == "'":
                        index += 2
                        continue
                    index += 1
                    break
                index += 1
            result.append(" ")
        elif sql[index] in ('"', "`", "["):
            closing = "]" if sql[index] == "[" else sql[index]
            index += 1
            value = []
            while index < len(sql):
                if sql[index] == closing:
                    if index + 1 < len(sql) and sql[index + 1] == closing:
                        value.append(closing)
                        index += 2
                        continue
                    index += 1
                    break
                value.append(sql[index])
                index += 1
            result.extend(value)
        else:
            result.append(sql[index])
            index += 1
    return "".join("".join(result).lower().split())


def validate_schema(db):
    tables = {
        row["name"]
        for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT GLOB 'sqlite_*'"
        )
    }
    require(tables == TABLE_COLUMNS.keys(), "状态库结构不兼容，未修改原文件")
    require(
        not db.execute("SELECT 1 FROM sqlite_master WHERE type IN ('view','trigger') LIMIT 1").fetchone(),
        "状态库结构不兼容，未修改原文件",
    )
    for table, expected in TABLE_COLUMNS.items():
        table_sql = db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()["sql"]
        structure = normalized_sql(table_sql)
        require("withoutrowid" not in structure, "状态库结构不兼容，未修改原文件")
        require("deferrable" not in structure, "状态库结构不兼容，未修改原文件")
        if table == "receipt":
            require(structure.count("check(") == 1, "状态库结构不兼容，未修改原文件")
            require("check(amount>=0)" in structure, "状态库结构不兼容，未修改原文件")
        else:
            require("check(" not in structure, "状态库结构不兼容，未修改原文件")
        columns = tuple(
            (row["name"], row["type"].upper(), row["notnull"], row["pk"])
            for row in db.execute(f"PRAGMA table_info({table})")
        )
        require(columns == expected, "状态库结构不兼容，未修改原文件")
        foreign = {
            (
                row["from"],
                row["table"],
                row["to"],
                row["on_update"].upper(),
                row["on_delete"].upper(),
                row["match"].upper(),
            )
            for row in db.execute(f"PRAGMA foreign_key_list({table})")
        }
        require(foreign == FOREIGN_KEYS[table], "状态库结构不兼容，未修改原文件")
        indexes = []
        for row in db.execute(f"PRAGMA index_list({table})"):
            index_name = row["name"].replace('"', '""')
            columns_in_index = tuple(
                item["name"]
                for item in db.execute(f'PRAGMA index_info("{index_name}")')
            )
            indexes.append((row["name"], bool(row["unique"]), bool(row["partial"]), columns_in_index))
        unique = {
            columns for _, is_unique, partial, columns in indexes if is_unique and not partial
        }
        require(unique == UNIQUE_INDEXES[table], "状态库结构不兼容，未修改原文件")
        if table == "receipt":
            require(
                ("receipt_task", False, False, ("task",)) in indexes,
                "状态库结构不兼容，未修改原文件",
            )


def inspect_backup(path):
    path = Path(path)
    require(plain_file(path), "备份需为无链接的普通文件")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        header = stream.read(100)
        require(len(header) < 20 or 2 not in header[18:20], "备份处于 WAL 模式，请先 checkpoint 或使用独立单文件备份")
        stream.seek(0)
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    try:
        db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
    except sqlite3.Error as exc:
        raise ValueError(f"备份无法作为 SQLite 数据库读取：{exc}") from exc
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA query_only=ON")
        integrity = [row[0] for row in db.execute("PRAGMA integrity_check")]
        require(integrity == ["ok"], "备份完整性检查失败")
        require(not db.execute("PRAGMA foreign_key_check").fetchall(), "备份外键检查失败")
        require(db.execute("PRAGMA user_version").fetchone()[0] == 1, "备份版本不兼容")
        validate_schema(db)
        counts = {
            name: db.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
            for name in ("task", "event", "receipt")
        }
    except sqlite3.Error as exc:
        raise ValueError(f"备份无法作为 SQLite 数据库读取：{exc}") from exc
    finally:
        db.close()
    return {"sha256": digest.hexdigest(), "counts": counts}


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


class Store:
    def __init__(self, home):
        self.home = home
        self.db = sqlite3.connect(prepare_home(home), timeout=8)
        self.db.row_factory = sqlite3.Row
        try:
            self.db.execute("PRAGMA foreign_keys=ON")
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            require(version in (0, 1), "状态库版本较新，请使用匹配的版本打开")
            if version == 1:
                validate_schema(self.db)
            else:
                self.db.execute("BEGIN IMMEDIATE")
                try:
                    version = self.db.execute("PRAGMA user_version").fetchone()[0]
                    require(version in (0, 1), "状态库版本较新，请使用匹配的版本打开")
                    objects = self.db.execute(
                        "SELECT 1 FROM sqlite_master WHERE name NOT GLOB 'sqlite_*' LIMIT 1"
                    ).fetchone()
                    if objects:
                        validate_schema(self.db)
                        self.db.execute("PRAGMA user_version=1")
                    else:
                        for statement in SCHEMA.split(";"):
                            if statement.strip():
                                self.db.execute(statement)
                        validate_schema(self.db)
                    self.db.commit()
                except BaseException:
                    self.db.rollback()
                    raise
        except BaseException:
            self.db.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.db.close()

    @contextmanager
    def read_snapshot(self):
        self.db.execute("SAVEPOINT store_read")
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK TO store_read")
            raise
        finally:
            self.db.execute("RELEASE store_read")

    @staticmethod
    def _task(row):
        return dict(json.loads(row["body"]), id=row["id"], rev=row["revision"])

    def get(self, uid):
        integer(uid, "任务编号", 1, 2**63 - 1)
        row = self.db.execute("SELECT * FROM task WHERE id=?", (uid,)).fetchone()
        require(row is not None, f"未找到任务 #{uid}，请运行 list 查看编号")
        return self._task(row)

    def tasks(self):
        return [self._task(row) for row in self.db.execute("SELECT * FROM task ORDER BY id")]

    def events(self, uid):
        rows = self.db.execute("SELECT * FROM event WHERE task=? ORDER BY seq", (uid,))
        return [dict(dict(r), detail=json.loads(r["detail"])) for r in rows]

    def receipts(self):
        return [dict(row) for row in self.db.execute("SELECT * FROM receipt ORDER BY rowid")]

    def delivery_count(self):
        return self.db.execute("SELECT COUNT(*) FROM event WHERE action='deliver'").fetchone()[0]

    def deliveries(self):
        return dict(self.db.execute("SELECT task, at FROM event WHERE action='deliver' ORDER BY seq"))

    def _record(self, uid, revision, at, by, action, note, detail):
        self.db.execute(
            "INSERT INTO event(task,revision,at,actor,action,note,detail) VALUES(?,?,?,?,?,?,?)",
            (uid, revision, at, by, action, note, encode(detail)),
        )

    def discover(self, spec, origin):
        origin = string(origin, "来源", 2000)
        require(all(unicodedata.category(c) != "Cc" for c in origin), "来源含控制字符")
        # Feed titles change. A stable external identifier still refers to one opportunity.
        if origin == "公开发现" and spec["source"]:
            fingerprint = digest([spec["track"], spec["source"].rstrip("/")])
        else:
            fingerprint = digest({k: spec[k] for k in ("track", "title", "brief", "data", "source")})
        at = now()
        task = dict(
            spec,
            stage="new",
            paused=False,
            rescues=0,
            created=at,
            updated=at,
            plan=None,
            result=None,
            proof=None,
            review=None,
            decision=None,
            read=False,
            executor=None,
            links=[],
            origin=origin,
        )
        with self.db:
            if origin == "公开发现" and spec["source"]:
                # A manually screened link can reappear in a later feed.
                existing = self.db.execute(
                    "SELECT id FROM task WHERE json_extract(body,'$.track') = ? "
                    "AND rtrim(json_extract(body,'$.source'),'/') = ? ORDER BY id LIMIT 1",
                    (spec["track"], spec["source"].rstrip("/")),
                ).fetchone()
                if existing:
                    return existing["id"], False
            cur = self.db.execute(
                "INSERT INTO task(fingerprint,revision,body) VALUES(?,1,?) ON CONFLICT(fingerprint) DO NOTHING",
                (fingerprint, encode(task)),
            )
            if cur.rowcount:
                uid = cur.lastrowid
                self._record(uid, 1, at, "system", "discovered", origin, {})
                return uid, True
            uid = self.db.execute("SELECT id FROM task WHERE fingerprint=?", (fingerprint,)).fetchone()[0]
            return uid, False

    def update(self, task, by, action, note, detail=None, receipt=None, *, dependency=None):
        uid, rev = task["id"], task["rev"]
        body = {k: v for k, v in task.items() if k not in ("id", "rev")}
        body["updated"] = now()
        with self.db:
            if receipt:
                ref, kind, amount = receipt
                if kind in OUTCOME_KINDS:
                    conflict = self.db.execute(
                        "SELECT 1 FROM receipt WHERE task=? AND kind=? LIMIT 1",
                        (uid, OUTCOME_KINDS[kind]),
                    ).fetchone()
                    require(conflict is None, "该任务已有相反反馈，未覆盖")
                try:
                    self.db.execute("INSERT INTO receipt VALUES (?,?,?,?,?)", (ref, uid, kind, amount, note))
                except sqlite3.IntegrityError as exc:
                    raise ValueError(f"凭据 {ref} 已登记，未重复计入") from exc
            sql = "UPDATE task SET body=?, revision=revision+1 WHERE id=? AND revision=?"
            args = (encode(body), uid, rev)
            if dependency is not None:
                sql += " AND EXISTS (SELECT 1 FROM task AS parent WHERE parent.id=? AND parent.revision=?)"
                args += dependency
            cur = self.db.execute(sql, args)
            require(cur.rowcount == 1, "任务或所属课题刚被更新，请重新查看最新状态后再操作")
            self._record(uid, rev + 1, body["updated"], by, action, note, detail or {})
        return self.get(uid)

    def backup(self):
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        path = self.home / "backups" / f"state-{stamp}-{uuid4().hex}.sqlite3"
        fd, name = tempfile.mkstemp(dir=path.parent, prefix=".state-", suffix=".sqlite3")
        os.close(fd)
        temporary = Path(name)
        try:
            target = sqlite3.connect(temporary)
            try:
                self.db.backup(target)
                require(
                    target.execute("PRAGMA journal_mode=DELETE").fetchone()[0].lower() == "delete",
                    "备份未转换为独立单文件模式",
                )
                require(target.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "备份完整性检查失败")
                require(not target.execute("PRAGMA foreign_key_check").fetchall(), "备份关联检查失败")
            finally:
                target.close()
            require(not os.path.lexists(path), "备份路径已存在，未覆盖")
            os.replace(temporary, path)
        except BaseException:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        return path
