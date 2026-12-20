"""Read committed documents and maintain a separate, local-only report history."""

import os
import subprocess
from pathlib import Path

from tracks.fields import require

from .inputs import linked
from .rounds import archive_round
from .scheduler import exclusive


def scan_title(repo_name, commit):
    suffix = f" · 检查文档链接 {commit[:8]}"
    label = " ".join(repo_name.split()) or "本地仓库"
    return label[: 140 - len(suffix)].rstrip() + suffix


def git(cwd, *args, optional=False, max_bytes=1_000_000):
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
        if not (history / ".git").exists():
            require(not any(history.iterdir()), "history 内已有其他文件，未覆盖")
            git(history, "init", "-q", "-b", "main")
        require((history / ".git").is_dir() and not linked(history / ".git"), "本地历史目录异常")
        require(not git(history, "remote").strip(), "history 必须仅限本地，请先检查其远端配置")
        require(bool(documents), "还没有任务报告，请先添加任务")
        require(
            not git(history, "status", "--porcelain", "--untracked-files=all").strip(),
            "本地报告历史有未提交的修改，原文件已保留。请先在 history 审阅并另存修改。",
        )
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
        files = archive_round(history, store.home, round_name, max_bytes) if round_name is not None else {}
        for name, body in documents.items():
            path = history / name
            path.write_text(body, encoding="utf-8", newline="\n")
        # Only generated names and validated round entries are passed to Git.
        names = [*documents, *files]
        for start in range(0, len(names), 300):
            git(history, "add", "--", *names[start : start + 300])
        for name, content in files.items():
            staged = git(history, "cat-file", "blob", f":{name}", max_bytes=max_bytes)
            require(staged.encode("utf-8") == content, f"Git 中的 {name} 与材料不一致，请检查本地配置")
        if git(history, "diff", "--cached", "--name-only").strip():
            message = f"Archive local evidence for {round_name}" if files else "Save local task reports"
            git(history, "commit", "-q", "-m", message)
        return git(history, "rev-parse", "--short", "HEAD").strip()


def history_log(store):
    path = store.home / "history"
    if not (path / ".git").is_dir():
        return "暂无快照，运行 snapshot 保存第一版"
    return git(path, "log", "-15", "--pretty=format:%h %ad %s", "--date=iso-local")
