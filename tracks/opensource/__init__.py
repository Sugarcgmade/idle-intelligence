"""Inspect relative Markdown links without loading any file named by input."""

import difflib
import os
import posixpath
import re
from collections import defaultdict
from urllib.parse import quote, unquote

from ..fields import keys, require, string

LINK = re.compile(r"(?<!!)\[[^\]\n]*\]\((?P<url>[^()\s<>]+)\)")
FENCE = re.compile(r"^\s{0,3}(\x60{3,}|~{3,})")


def validate(data):
    keys(data, ("files", "documents"), ("commit",))
    if "commit" in data:
        string(data["commit"], "commit", 64)
    files = data["files"]
    require(isinstance(files, list) and 0 < len(files) <= 5000, "文件清单需包含 1–5000 个相对路径")
    for path in files:
        require(
            string(path, "path", 500) == path
            and not path.startswith("/")
            and not set(path.split("/")).intersection({".", "..", ""})
            and not any(c in path for c in "\n\r\t\\:"),
            "文件清单仅允许规范的相对路径",
        )
    require(len(set(files)) == len(files), "文件清单有重复路径")
    docs = data["documents"]
    require(
        isinstance(docs, dict) and 0 < len(docs) <= 100 and set(docs) <= set(files),
        "documents 应为清单内 1–100 个文档的路径到原文的映射",
    )
    for path, content in docs.items():
        require(
            path.lower().endswith((".md", ".markdown"))
            and isinstance(content, str)
            and "\x00" not in content,
            "只支持 Markdown 文本",
        )


def inspect(data, documents):
    known = set(data["files"])
    known_paths = {os.path.normcase(path) for path in known}
    by_name = defaultdict(list)
    for path in known:
        by_name[posixpath.basename(path).casefold()].append(path)
    findings = []
    corrected = {}
    checked = 0
    for path, text in sorted(documents.items()):
        root = posixpath.dirname(path)
        lines = []
        fence = None
        for i, line in enumerate(text.splitlines(keepends=True), 1):
            marker = FENCE.match(line)
            if marker:
                mark = marker[1]
                if not fence:
                    fence = mark
                elif mark.startswith(fence) and not line[marker.end() :].strip():
                    fence = None
                lines.append(line)
                continue
            if fence or "\x60" in line or line.startswith(("    ", "\t")):
                lines.append(line)
                continue

            def replace(match, root=root, path=path, line_no=i):
                nonlocal checked
                url = match["url"]
                if re.match(r"[/#?]|[a-zA-Z][\w+.-]*:", url):
                    return match[0]
                raw = re.split("[?#]", url, maxsplit=1)[0]
                target = posixpath.normpath(posixpath.join(root, unquote(raw)))
                if not target.lower().endswith((".md", ".markdown")):
                    return match[0]
                checked += 1
                if os.path.normcase(target) in known_paths:
                    return match[0]
                candidates = by_name[posixpath.basename(target).casefold()]
                suggestion = None
                if len(candidates) == 1:
                    suggestion = quote(posixpath.relpath(candidates[0], root or ".")) + url[len(raw) :]
                findings.append([path, line_no, url, suggestion])
                if len(findings) > 300:
                    raise ValueError("断链超过 300 条，请缩小文档范围")
                return match[0][: match.start("url") - match.start()] + (suggestion or url) + ")"

            lines.append(LINK.sub(replace, line))
        corrected[path] = "".join(lines)
    return checked, findings, corrected


def diff(before, after):
    output = []
    for name in sorted(before):
        changes = difflib.unified_diff(
            before[name].splitlines(keepends=True),
            after[name].splitlines(keepends=True),
            fromfile="a/" + name,
            tofile="b/" + name,
        )
        output.extend(
            line if line.endswith("\n") else line + "\n\\ No newline at end of file\n" for line in changes
        )
    return "".join(output)


def work(data):
    count, issues, fixed = inspect(data, data["documents"])
    patch = diff(data["documents"], fixed)
    n = sum(bool(x[3]) for x in issues)
    summary = f"检查 {count} 个文档链接，发现 {len(issues)} 处断链，{n} 处有唯一同名文件"
    detail = "\n".join(f"- {path}:{line} · {old} → {new or '需人工定位'}" for path, line, old, new in issues)
    body = (
        f"快照 {data.get('commit', '手动清单')}。只覆盖普通行内 Markdown 文档链接。"
        "跳过含反引号的行、图片、外链与锚点检查。未改动源仓库。\n\n" + detail
    )
    if patch:
        body += "\n\n候选补丁，待确认语义\n\n" + patch
    return dict(summary=summary, body=body, findings=issues, patch=patch, checked=count)


def check(data, result):
    count, issues, corrected = inspect(data, data["documents"])
    remaining_count, remaining, _ = inspect(data, corrected)
    ok = (
        remaining_count == count == result["checked"]
        and issues == result["findings"]
        and remaining == [i for i in issues if i[3] is None]
        and result["patch"] == diff(data["documents"], corrected)
    )
    return ok, f"内存中按建议修补后重新解析，剩余 {len(remaining)} 条未定位。唯一同名文件仍需人工确认。"
