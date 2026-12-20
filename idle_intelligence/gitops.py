"""Read committed documents and maintain a separate, local-only report history."""

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from tracks.fields import require

from .inputs import linked
from .rounds import archive_round, plain, read_round
from .scheduler import exclusive


def atomic_write_bytes(path, content):
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".idle-report-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def cleanup_stale_temps(history):
    staging = history / ".git" / "idle-round-staging"
    if os.path.lexists(staging):
        require(staging.is_dir() and not linked(staging), "轮次临时目录异常，未自动清理")
        shutil.rmtree(staging)
    for folder in (history, history / ".git"):
        for pattern in (".idle-report-*", ".idle-index-*"):
            for path in folder.glob(pattern):
                require(
                    path.is_file() and not linked(path) and path.stat().st_nlink == 1,
                    "历史临时文件异常，未自动清理",
                )
                path.unlink()


def file_hash(content):
    return hashlib.sha256(content).hexdigest()


def pending_path(history):
    return history / ".git" / "idle-snapshot.json"


def load_pending(history):
    path = pending_path(history)
    if not os.path.lexists(path):
        return None
    require(path.is_file() and not linked(path), "快照恢复记录路径异常")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        raise ValueError("快照恢复记录异常，请检查 history/.git/idle-snapshot.json") from exc
    require(
        isinstance(data, dict)
        and data.get("version") == 1
        and isinstance(data.get("original_head"), str)
        and (
            data["original_head"] == ""
            or (
                len(data["original_head"]) in (40, 64)
                and all(c in "0123456789abcdef" for c in data["original_head"])
            )
        )
        and isinstance(data.get("hashes"), dict)
        and all(
            isinstance(name, str)
            and (name.startswith("task-") or name.startswith("rounds/"))
            and ".." not in Path(name).parts
            and isinstance(digest, str)
            and len(digest) == 64
            and all(c in "0123456789abcdef" for c in digest)
            for name, digest in data["hashes"].items()
        ),
        "快照恢复记录异常，请检查 history/.git/idle-snapshot.json",
    )
    return data


def clear_pending(history):
    pending_path(history).unlink(missing_ok=True)


def head_blob(history, name, head, max_bytes):
    if not head:
        return None
    if not git(history, "ls-tree", head, "--", name, max_bytes=max_bytes).strip():
        return None
    return git(history, "show", f"{head}:{name}", optional=True, max_bytes=max_bytes).encode("utf-8")


def committed_round(history, name, max_bytes):
    head = git(history, "rev-parse", "--verify", "HEAD", optional=True).strip()
    if not head:
        return None
    prefix = f"rounds/{name}/"
    listing = git(history, "ls-tree", "-r", "-z", "--full-tree", head, "--", prefix)
    data = {}
    for item in listing.split("\x00"):
        if not item:
            continue
        _, _, path = item.partition("\t")
        if path.startswith(prefix):
            data[path[len(prefix) :]] = git(
                history, "show", f"{head}:{path}", max_bytes=max_bytes
            ).encode("utf-8")
    return data or None


def allow_matching_recovery(history, documents, round_data, round_name, pending, max_bytes):
    cached = set(git(history, "diff", "--cached", "--name-only").splitlines())
    if cached:
        require(pending is not None, "历史索引中有用户暂存修改，未覆盖；请先审阅 history。")
        for name in cached:
            require(name in pending["hashes"], "历史索引中有用户暂存修改，未覆盖；请先审阅 history。")
            staged = git(history, "show", f":{name}", max_bytes=10_000_000).encode("utf-8")
            original = head_blob(history, name, pending["original_head"], 10_000_000)
            allowed = {pending["hashes"][name]}
            if original is not None:
                allowed.add(file_hash(original))
            require(file_hash(staged) in allowed, "历史索引中有用户暂存修改，未覆盖；请先审阅 history。")
    names = set(git(history, "diff", "--name-only").splitlines())
    names.update(git(history, "ls-files", "--others", "--exclude-standard").splitlines())
    if not names and not cached:
        if pending is not None:
            clear_pending(history)
        return None
    if pending is None:
        pending = {"hashes": {}}
    expected = {name: body.encode("utf-8") for name, body in documents.items()}
    if round_name is not None:
        expected.update({f"rounds/{round_name}/{name}": content for name, content in round_data.items()})
    for name in names:
        require(
            name in expected,
            "本地报告历史有未提交的修改，原文件已保留。请先在 history 审阅并另存修改。",
        )
        path = history / name
        require(
            path.is_file()
            and not linked(path)
            and path.stat().st_nlink == 1
            and (
                (name in expected and path.read_bytes() == expected[name])
                or file_hash(path.read_bytes()) == pending["hashes"].get(name)
            ),
            "历史修改与当前生成报告不一致，未覆盖；请先审阅 history 中的改动。",
        )
    return pending


def ensure_report_unchanged(history, name, expected, head, pending, max_bytes):
    path = history / name
    if not os.path.lexists(path):
        require(
            head_blob(history, name, head, max_bytes) is None,
            "报告已被用户删除，未重建；请先审阅 history。",
        )
        return
    require(
        path.is_file() and not linked(path) and path.stat().st_nlink == 1,
        "报告路径异常，未覆盖",
    )
    current = path.read_bytes()
    if current == expected:
        return
    original = head_blob(history, name, head, max(max_bytes, len(current)))
    if original is not None and current == original:
        return
    require(
        pending is not None and file_hash(current) == pending["hashes"].get(name),
        "报告路径有人工修改，未覆盖；请先审阅 history。",
    )


def scan_title(repo_name, commit):
    suffix = f" · 检查文档链接 {commit[:8]}"
    label = " ".join(repo_name.split()) or "本地仓库"
    return label[: 140 - len(suffix)].rstrip() + suffix


def git(cwd, *args, optional=False, max_bytes=1_000_000, index_file=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_TERMINAL_PROMPT="0",
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_NO_LAZY_FETCH="1",
        GIT_OPTIONAL_LOCKS="0",
    )
    command = [
        "git",
        "--no-pager",
        "-c",
        f"core.hooksPath={os.devnull}",
        "-c",
        "core.fsmonitor=false",
        "-c",
        "protocol.allow=never",
        "-c",
        "commit.gpgsign=false",
        "-c",
        "core.autocrlf=false",
        "-c",
        "user.name=Idle Intelligence",
        "-c",
        "user.email=local@idle.invalid",
        *args,
    ]
    if index_file is not None:
        env["GIT_INDEX_FILE"] = str(index_file)
    try:
        result = subprocess.run(command, cwd=cwd, env=env, capture_output=True, timeout=15)
    except FileNotFoundError as exc:
        raise ValueError("请检查 Git 是否已安装，仓库路径是否存在") from exc
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Git 操作超时，请缩小仓库范围后重试") from exc
    if result.returncode and not optional:
        raise ValueError(
            "Git 未完成，请检查仓库是否有提交且可访问。" + result.stderr.decode("utf-8", "replace")[:250]
        )
    require(len(result.stdout) <= max_bytes, "Git 返回的内容超出本次输入上限，请缩小仓库范围")
    return result.stdout.decode("utf-8")


def scan(path, policy):
    repo = Path(path).resolve()
    require(repo.is_dir(), "请提供 Git 仓库根目录")
    top = Path(git(repo, "rev-parse", "--show-toplevel").strip()).resolve()
    require(repo == top, f"请指定仓库根目录 {top}")
    commit = git(repo, "rev-parse", "--verify", "HEAD^{commit}").strip()
    tree = git(repo, "ls-tree", "-rlz", "--full-tree", commit, max_bytes=2_000_000)
    files, documents = [], {}
    total = 0
    for item in tree.split("\x00"):
        if not item:
            continue
        meta, _, name = item.partition("\t")
        mode, kind, sha, size = meta.split()
        if kind != "blob" or mode not in ("100644", "100755"):
            continue
        files.append(name)
        require(len(files) <= 5000, "单次只扫描不超过 5000 个文件的小型仓库")
        if name.lower().endswith((".md", ".markdown")):
            total += int(size)
            require(total < policy.max_bytes and len(documents) < 100, "文档过多，请改用小范围的 JSON 清单")
            documents[name] = git(repo, "cat-file", "blob", sha, max_bytes=policy.max_bytes)
    require(documents, "HEAD 中没有可检查的 Markdown 文档")
    return {
        "track": "opensource",
        "title": scan_title(repo.name, commit),
        "data": {"commit": commit, "files": files, "documents": documents},
    }


def snapshot(store, documents, *, round_name=None, max_bytes=256 * 1024):
    history = store.home / "history"
    with exclusive(store.home, "snapshot"):
        require(plain(history, directory=True), "历史目录路径异常，未执行归档")
        if not (history / ".git").exists():
            require(not any(history.iterdir()), "history 内已有其他文件，未覆盖")
            git(history, "init", "-q", "-b", "main")
        require((history / ".git").is_dir() and not linked(history / ".git"), "本地历史目录异常")
        require(
            git(history, "rev-parse", "--is-bare-repository").strip() == "false",
            "history 不能是裸库",
        )
        require(
            Path(git(history, "rev-parse", "--show-toplevel").strip()).resolve() == history.resolve(),
            "history 的工作树路径异常，未执行归档",
        )
        require(
            Path(git(history, "rev-parse", "--absolute-git-dir").strip()).resolve()
            == (history / ".git").resolve(),
            "history 的 Git 目录路径异常，未执行归档",
        )
        require(not git(history, "remote").strip(), "history 必须仅限本地，请先检查其远端配置")
        require(
            not git(history, "config", "--get-regexp", r"^filter\.", optional=True).strip(),
            "history 含 Git 过滤器，未执行归档",
        )
        require(bool(documents), "还没有任务报告，请先添加任务")
        cleanup_stale_temps(history)
        round_data = read_round(store.home, round_name, max_bytes) if round_name is not None else {}
        pending = load_pending(history)
        pending = allow_matching_recovery(history, documents, round_data, round_name, pending, max_bytes)
        for name in documents:
            path = history / name
            require(
                path.parent == history
                and name.startswith("task-")
                and name.endswith(".md")
                and (
                    not os.path.lexists(path)
                    or (path.is_file() and not linked(path) and path.stat().st_nlink == 1)
                ),
                "报告路径异常",
            )
        head = git(history, "rev-parse", "--verify", "HEAD", optional=True).strip()
        hashes = {name: file_hash(body.encode("utf-8")) for name, body in documents.items()}
        if round_name is not None:
            hashes.update(
                {f"rounds/{round_name}/{name}": file_hash(content) for name, content in round_data.items()}
            )
        pending = {"version": 1, "original_head": head, "hashes": hashes}
        atomic_write_bytes(
            pending_path(history),
            json.dumps(pending, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"),
        )
        index_path = None
        try:
            if round_name is not None:
                prior = committed_round(history, round_name, max_bytes)
                files = archive_round(history, store.home, round_name, max_bytes, prior=prior)
            else:
                files = {}
            for name, body in documents.items():
                path = history / name
                ensure_report_unchanged(history, name, body.encode("utf-8"), head, pending, max_bytes)
                atomic_write_bytes(path, body.encode("utf-8"))

            fd, index_name = tempfile.mkstemp(dir=history, prefix=".idle-index-")
            index_path = Path(index_name)
            os.close(fd)
            index_path.unlink()
            head = git(history, "rev-parse", "--verify", "HEAD", optional=True).strip()
            if head:
                git(history, "read-tree", head, index_file=index_path)
            else:
                git(history, "read-tree", "--empty", index_file=index_path)
            # Only generated names and validated round entries are passed to Git.
            names = [*documents, *files]
            for start in range(0, len(names), 300):
                git(history, "add", "--", *names[start : start + 300], index_file=index_path)
            for name, content in files.items():
                staged = git(
                    history, "cat-file", "blob", f":{name}", max_bytes=max_bytes, index_file=index_path
                )
                require(staged.encode("utf-8") == content, f"Git 中的 {name} 与材料不一致，请检查本地配置")
            for name, body in documents.items():
                expected = body.encode("utf-8")
                staged = git(
                    history,
                    "cat-file",
                    "blob",
                    f":{name}",
                    max_bytes=max(max_bytes, len(expected)),
                    index_file=index_path,
                )
                require(staged.encode("utf-8") == expected, f"Git 中的 {name} 与材料不一致，请检查本地配置")
            if git(history, "diff", "--cached", "--name-only", index_file=index_path).strip():
                message = f"Archive local evidence for {round_name}" if files else "Save local task reports"
                git(history, "commit", "-q", "-m", message, index_file=index_path)
            try:
                os.replace(index_path, history / ".git" / "index")
            except OSError:
                git(history, "reset", "--mixed", "HEAD")
                index_path.unlink(missing_ok=True)
            index_path = None
            clear_pending(history)
            return git(history, "rev-parse", "--short", "HEAD").strip()
        finally:
            if index_path is not None:
                index_path.unlink(missing_ok=True)


def history_log(store):
    path = store.home / "history"
    if not (path / ".git").is_dir():
        return "暂无快照，运行 snapshot 保存第一版"
    return git(path, "log", "-15", "--pretty=format:%h %ad %s", "--date=iso-local")
