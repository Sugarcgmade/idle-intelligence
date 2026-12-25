"""Command-line interface for the owner, the PI and independent contributors."""

import argparse
import re
import shutil
import sqlite3
import sys
import webbrowser
from decimal import Decimal, InvalidOperation
from http.client import HTTPException
from pathlib import Path
from urllib.error import URLError

from tracks import LABELS, MODULES
from tracks.fields import integer, require

from . import __version__
from .demo import demo
from .discovery import candidates
from .engine import Engine, next_action, status
from .gitops import git, history_log, load_pending, scan, snapshot
from .inputs import parse, plain_file, read_text
from .metrics import coverage, metrics
from .policy import DEFAULT_HOME, Policy, encode, public_term
from .reports import documents, export, headline, highlighted, markdown, task_search
from .research import CERTAINTY, KNOWLEDGE, RELATIONS, TIERS
from .research_views import allocation, brief, map_lines, pool, topic_line
from .resources import resource_advice
from .rounds import plain
from .scheduler import available_memory_mb, headroom, ranked, run
from .store import Store, inspect_backup
from .worker import assist


def task_id(value):
    try:
        require(re.fullmatch(r"[0-9]+", value), "任务编号需为整数")
        digits = value.lstrip("0") or "0"
        require(len(digits) <= 19, "任务编号超出有效范围")
        number = int(digits)
        require(1 <= number <= 2**63 - 1, "任务编号超出有效范围")
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc
    return number


class ChineseArgumentParser(argparse.ArgumentParser):
    def format_usage(self):
        return super().format_usage().replace("usage:", "用法:")

    def format_help(self):
        text = super().format_help()
        for old, new in (
            ("usage:", "用法:"),
            ("positional arguments:", "位置参数:"),
            ("optional arguments:", "选项:"),
            ("options:", "选项:"),
            ("show this help message and exit", "显示此帮助并退出"),
        ):
            text = text.replace(old, new)
        return text

    def error(self, message):
        message = re.sub(r"invalid int value: ('[^']*')", r"无效整数: \1", message)
        message = re.sub(r"invalid float value: ('[^']*')", r"无效数值: \1", message)
        message = re.sub(
            r"invalid choice: ('[^']*') \(choose from ([^)]*)\)",
            r"无效选项: \1（可选：\2）",
            message,
        )
        message = message.replace("unrecognized arguments:", "无法识别参数:")
        message = message.replace("the following arguments are required:", "缺少必需参数:")
        message = message.replace("expected one argument", "需要一个值")
        message = re.sub(r"ambiguous option: (.*?) could match (.*)", r"选项不明确: \1 可能匹配 \2", message)
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: 错误: {message}\n")


def parser():
    p = ChineseArgumentParser(
        prog="python idle.py",
        description="闲置智能 · 本地任务、证据与交付",
        epilog="不带参数查看下一步。首次体验可运行 python idle.py demo --open。",
    )
    p.add_argument("--home", type=Path, default=DEFAULT_HOME, help="独立工作区目录，放在子命令之前")
    p.add_argument("--version", action="version", version=__version__, help="显示版本号并退出")
    cmds = p.add_subparsers(dest="cmd", title="可用命令", metavar="命令")

    def command(name, desc, *args, uid=False, actor=False, open_page=False):
        c = cmds.add_parser(name, help=desc, description=desc)
        if uid:
            c.add_argument("id", type=task_id, help="任务编号")
        for arg in args:
            c.add_argument(arg)
        if actor:
            c.add_argument("--by", required=True, help="如实填写实际负责人的署名")
        if open_page:
            c.add_argument("--open", action="store_true", help="用默认浏览器打开本地看板")
        return c

    command("demo", "独立演示四条线的完整流程", open_page=True)
    c = command("run", "接收材料，执行一批已立项工作；资源允许时刷新看板", open_page=True)
    c.add_argument("--limit", type=int, help="本轮最多处理几项")
    c.add_argument("--tokens", type=int, help="本轮预计 Token 上限")
    c.add_argument("--minutes", type=int, help="本轮预计人工分钟上限")
    c.add_argument("--seconds", type=int, help="收紧本批次秒数，阶段之间检查")
    c.add_argument("--until-task", type=task_id, help="本批次处理指定任务后停止")
    c.add_argument("--until-deliveries", type=int,
                   help="仅供并发观察外部交付；普通单进程 run 不会产生交付，不会触发此条件")
    c = command("next", "按优先级查看下一步")
    c.add_argument("--explain", action="store_true", help="显示排序分数、预算和停滞原因")
    command("board", "重建本地阅读页面，保留任务状态", open_page=True)
    command("doctor", "检查环境、数据库、角色和资源限制")
    c = command("add", "录入自由题，等待 PI 立项")
    c.add_argument("track", choices=MODULES)
    c.add_argument("title")
    c.add_argument("--brief", help="已有材料或问题边界")
    c.add_argument("--source")
    c.add_argument("--value", type=int, default=3, help="预期价值 1–5")
    c.add_argument("--chance", type=float, default=0.5, help="估计成功概率 0–1")
    c.add_argument("--tokens", type=int, default=2000)
    c.add_argument("--attention", type=int, default=2, help="预计人工分钟")
    command("import", "从 JSON 或 Markdown 导入", "file")
    command("scan", "读取本地 Git 仓库已提交的 Markdown", "repo")
    c = command("collect", "显式只读联网，按方向发现公开候选")
    c.add_argument("track", choices=[*MODULES, "all"])
    c.add_argument("--count", type=int, default=3, help="每条线 1–10 项")
    c.add_argument("--preview", action="store_true", help="仅列出标题和来源，不打开工作区")
    c.add_argument("--query", help="仅用于当前科研检索的公开关键词")
    c = command("list", "查看任务状态")
    c.add_argument("--track", choices=MODULES)
    command("inbox", "只列出高价值未读交付")
    command("read", "将一次交付标记为已读", uid=True)
    c = command("show", "查看任务、输入和完整事件记录", uid=True)
    c.add_argument("--json", action="store_true")
    c = command("plan", "PI 设定立项理由与可检验标准", uid=True, actor=True)
    c.add_argument("--why", required=True)
    c.add_argument("--criterion", required=True)
    c.add_argument("--assessment", help="科研立项必填，选题评估和冻结方案的 JSON 文件")
    research_parser(command("research", "管理科研课题、知识地图和简报"))
    command("prepare", "为已立项未执行的自由题补齐 data 对象，仅可绑定一次", "file", uid=True, actor=True)
    for action, hint in (("pause", "暂停"), ("resume", "恢复")):
        command(action, hint, uid=True).add_argument("--reason", default=hint)
    command("note", "保存进度或反例", "text", uid=True, actor=True)
    c = command("assist", "预览一条文字交接，默认不发送", uid=True)
    c.add_argument("--to", default="step-5", help="step-5，或仅预览的 gpt-6-luna / neon / helium")
    c.add_argument("--excerpt", metavar="FILE", help="只用已脱敏 UTF-8 文本生成单条交接，省略任务原文和证据")
    c.add_argument(
        "--send",
        action="store_true",
        help="仅 Step 5，必须带已脱敏 --excerpt，并确认零工具、免费余额与当次授权；默认禁用",
    )
    c = command("submit", "交回自定义任务的 UTF-8 文本产物", "file", uid=True, actor=True)
    c.add_argument("--summary", required=True)
    c = command("verify", "登记独立复核实测记录", uid=True, actor=True)
    c.add_argument("verdict", choices=("pass", "fail"))
    c.add_argument("--proof", required=True, help="含复现条件、实测结果和局限的 UTF-8 文本文件")
    c = command("review", "登记独立审查的结论和反例", uid=True, actor=True)
    c.add_argument("verdict", choices=("pass", "fail"))
    c.add_argument("--note", required=True)
    c = command("decide", "PI 终审或终止", uid=True, actor=True)
    c.add_argument("choice", choices=("deliver", "rescue", "stop"))
    c.add_argument("--note", required=True)
    c.add_argument("--route", help="挽救时必须填写新路线")
    c.add_argument("--headline", help="交付给用户的一句话，保留局限")
    c.add_argument("--value", type=int, help="终审后的实际价值 1–5，默认沿用预估")
    command("search", "在历史记录和证据中查找关键词", "query")
    c = command("reuse", "复用已归档的经验", uid=True, actor=True)
    c.add_argument("source", type=task_id, help="来源任务编号")
    c.add_argument("--note", required=True)
    c = command("feedback", "登记实际反馈，凭据编号全库唯一", uid=True)
    c.add_argument(
        "kind",
        choices=(
            "income",
            "cost",
            "tokens",
            "minutes",
            "accepted",
            "declined",
            "replicated",
            "refuted",
            "overrated",
            "missed",
        ),
    )
    c.add_argument("--ref", required=True, help="唯一凭据编号，勿填机密")
    c.add_argument("--amount", help="金额单位为元，支持两位小数，分钟与 Token 为整数")
    c.add_argument("--note", required=True)
    c = command("stats", "查看实际投入、收益、复核与复用")
    view = c.add_mutually_exclusive_group()
    view.add_argument("--coverage", action="store_true", help="查看反馈、用量登记和阶段分布覆盖率")
    view.add_argument("--allocation", action="store_true", help="比较业务线、科研方向与科研风险的实际登记占比")
    c = command("backup", "在线备份并检查 SQLite 完整性")
    c.add_argument("--check", type=Path, metavar="FILE", help="只读检查指定备份是否可恢复")
    command("snapshot", "用独立本地 Git 保存报告快照").add_argument(
        "--round", help="同时归档指定日期的轮次材料，如 2026-12-19，已有副本只校验"
    )
    command("history", "查看最近的报告快照")
    return p


def research_parser(parent):
    cmds = parent.add_subparsers(dest="research_cmd", required=True, metavar="操作")

    def command(name, help_text, *, edit=False):
        item = cmds.add_parser(name, help=help_text, description=help_text)
        if edit:
            item.add_argument("id", type=task_id, help="任务编号或课题的根任务编号")
            item.add_argument("--by", required=True, help="实际 PI 的署名")
        return item

    command("pool", "查看课题状态、层级、止损和下一步")
    command("map", "查看四类知识和有向关联")
    c = command("brief", "阅读上一完整自然周或月的已验证成果")
    c.add_argument("--period", choices=("week", "month"), default="week")
    for name, help_text in (
        ("assess", "补录尚未执行的旧科研立项"), ("evidence", "登记分层验证和三层阅读稿"),
    ):
        command(name, help_text, edit=True).add_argument("file", metavar="FILE")
    c = command("round", "登记课题的一轮认识或无增量，连续三次无增量时暂停", edit=True)
    c.add_argument("round", metavar="日期")
    c.add_argument("--task", type=task_id, action="append", required=True, help="本轮关联的任务，可重复传入")
    gain = c.add_mutually_exclusive_group(required=True)
    gain.add_argument("--gain", help="本轮实质新增认识和证据")
    gain.add_argument("--no-gain", help="本轮无增量原因")
    c.add_argument("--obstacle", required=True, help="已知、失败路线或障碍")
    c.add_argument("--next", required=True, help="下一步")
    c.add_argument("--recovery", required=True, help="恢复所需证据或资源")
    for name, help_text, arg, options in (
        ("tier", "调整课题层级", "tier", TIERS),
        ("restart", "凭新理论、证据或路径重启暂停课题", "basis", ("theory", "evidence", "path")),
        ("pause", "暂停课题并保存恢复条件", "recovery", None),
        ("close", "记录课题已有答案或路线不可行", "verdict", ("answered", "impossible")),
    ):
        c = command(name, help_text, edit=True)
        c.add_argument(arg, choices=options)
        c.add_argument("--reason", required=True)
    c = command("knowledge", "保存问题、理论方法、反例失败或科研成果摘要", edit=True)
    c.add_argument("kind", choices=KNOWLEDGE)
    c.add_argument("text")
    c = command("link", "通过任务编号关联知识与证据", edit=True)
    c.add_argument("relation", choices=RELATIONS)
    c.add_argument("target", type=task_id)
    c.add_argument("--note", required=True)


def amount(kind, value):
    if kind not in ("income", "cost", "tokens", "minutes"):
        require(value is None, "此反馈无需 --amount")
        return 0
    require(value is not None, "请填写 --amount")
    if kind in ("income", "cost"):
        require(re.fullmatch(r"[0-9]{1,11}(?:\.[0-9]{1,2})?", value), "金额需为非负数，最多两位小数")
        return int(Decimal(value) * 100)
    require(re.fullmatch(r"[0-9]+", value), "分钟与 Token 需为非负整数")
    return int(value)


def printable(value):
    return "".join(c if c.isprintable() else " " for c in str(value))


def terminal_text(value):
    return "".join(c if c.isprintable() or c in "\t\n" else " " for c in str(value))


def terminal_output(value):
    return terminal_text(value) if sys.stdout.isatty() else value


def print_task(t):
    print(
        f"#{t['id']:04}  {LABELS[t['track']]}  {status(t)}  {printable(t['title'])}\n"
        f"       {printable(next_action(t))}"
    )


def explain_task(task, policy, tokens, minutes, slots):
    enabled = task["track"] in policy.enabled
    if task["stage"] == "ready" and task["track"] == "research" and not task.get("research"):
        budget = next_action(task)
    elif task["stage"] in ("checking", "ready") and slots <= 0:
        budget = "本批数量上限已满"
    elif task["stage"] == "checking":
        budget = (
            "自动复核不占模型预算"
            if task["data"] is not None
            else "需独立验证者 verify，run 不处理"
        )
        if task["data"] is not None:
            slots -= 1
    elif task["stage"] != "ready":
        budget = "需人工推进，run 不处理此阶段"
    else:
        if enabled and task["tokens"] <= tokens and task["attention"] <= minutes:
            budget = "本批累计预算可执行"
            tokens -= task["tokens"]
            minutes -= task["attention"]
            slots -= 1
        else:
            budget = "本批累计预算不足或方向停用"
    print(
        f"      优先级分数 {policy.score(task):.3f} · 预估 Token {task['tokens']} · "
        f"人工 {task['attention']} 分钟 · 方向{'启用' if enabled else '停用'} · {budget}"
    )
    return tokens, minutes, slots


def panel(path, should_open):
    print(f"看板  {printable(path)}")
    if should_open and not webbrowser.open(path.as_uri()):
        print("浏览器未启动，请打开上方文件。", file=sys.stderr)
        return 1
    return 0


def batch(result):
    print(
        f"新增 {len(result['added'])} 项，处理 {len(result['processed'])} 项，"
        f"受预算或方向限制 {len(result['deferred'])} 项。"
    )
    if result["deferred"]:
        print("暂缓任务", *result["deferred"])
    if result["stop"]:
        print(result["stop"], file=sys.stderr)
    if result.get("target_stop"):
        print(result["target_stop"])
    for error in result["errors"]:
        print(printable(error), file=sys.stderr)
    return int(bool(result["errors"]) or result.get("stop_kind") == "error")


def history_diagnostics(history):
    if not plain(history, directory=True):
        return ["历史 目录路径异常"]
    if not (history / ".git").is_dir():
        return ["历史 尚未初始化" if not any(history.iterdir()) else "历史 目录非空但未初始化"]
    if not plain(history / ".git", directory=True):
        return ["历史 Git 目录路径异常"]
    lines = []
    try:
        if Path(git(history, "rev-parse", "--show-toplevel").strip()).resolve() != history.resolve():
            lines.append("历史 工作树路径异常")
        if git(history, "rev-parse", "--is-bare-repository").strip() != "false":
            lines.append("历史 是裸库")
        if git(history, "remote").strip():
            lines.append("历史 已配置远端（snapshot 会拒绝）")
        if (history / ".git" / "idle-snapshot.json").exists():
            try:
                load_pending(history)
            except ValueError:
                lines.append("历史 恢复记录异常（snapshot 会拒绝，请检查）")
            else:
                lines.append("历史 有待恢复快照（下次 snapshot 自动接管匹配残留）")
        if git(history, "status", "--porcelain", "--untracked-files=all").strip():
            lines.append("历史 有未提交修改（snapshot 会拒绝）")
    except (OSError, ValueError) as exc:
        lines.append(f"历史 检查失败：{printable(exc)}")
    return lines or ["历史 干净"]


def check_backup(path):
    report = inspect_backup(path)
    print("备份可恢复", printable(path))
    print("SHA-256", report["sha256"])
    print(
        "完整性 ok · 外键 正常 · 版本 1 · "
        f"任务 {report['counts']['task']} · 事件 {report['counts']['event']} · "
        f"收据 {report['counts']['receipt']}"
    )
    print("仅覆盖数据库；inbox 和 rounds 独立文件需单独保管。")
    return 0


def collect(args, policy, engine=None):
    failures = 0
    enabled = policy.enabled
    count = integer(args.count, "候选数", 1, 10)
    tracks = enabled if args.track == "all" else [args.track]
    settings = dict(policy.discovery)
    if getattr(args, "query", None) is not None:
        require("research" in tracks, "--query 只用于科研检索")
        settings["research_topic"] = public_term(args.query, "query")
    for track in tracks:
        require(track in enabled, "此方向已停用")
        try:
            items = candidates(track, count, **settings)
            if args.preview:
                print(f"{LABELS[track]}  仅预览 {len(items)} 条")
                for item in items:
                    print(f"  {printable(item['title'])}\n  {printable(item['source'])}")
                continue
            require(engine is not None, "请打开工作区后重试")
            added = sum(engine.add(item, "公开发现")[1] for item in items)
            print(f"{LABELS[track]}  获取 {len(items)} 条，新增 {added} 项待筛选")
        except (OSError, URLError, HTTPException, ValueError) as exc:
            print(f"{LABELS[track]} 获取失败，保留原记录。{printable(exc)}", file=sys.stderr)
            failures += 1
    return int(failures > 0)


def research_dispatch(args, engine):
    command, research, store = args.research_cmd, engine.research, engine.store
    if command in ("pool", "map", "brief"):
        with store.read_snapshot():
            tasks = store.tasks()
            if command == "brief":
                start, end, items = brief(tasks, store.deliveries(), engine.policy, args.period)
        if command == "pool":
            roots = pool(tasks)
            for task in roots:
                print(terminal_output(topic_line(task)))
                state = task["topic_state"]
                for name, label in (("reason", "状态依据"), ("restart_note", "重启依据"),
                                    ("last_finding", "最近认识"), ("next_step", "下一步"),
                                    ("recovery", "恢复条件")):
                    if name in state:
                        print(f"  {label} · {printable(state[name])}")
            if not roots:
                print("暂无已立项科研课题")
        elif command == "map":
            for line in map_lines(tasks):
                print(terminal_output(line))
        elif items:
            print(f"科研{'周报' if args.period == 'week' else '月报'} · {start} 至 {end}")
            for task in items:
                evidence = task["research_evidence"]
                print(f"#{task['id']} {printable(task['title'])} · {CERTAINTY[evidence['certainty']]}")
                print(terminal_output(evidence["reading"]["one_minute"]))
                if args.period == "month":
                    print(terminal_output(evidence["reading"]["five_minutes"]))
            if args.period == "month":
                root_ids = {task["research"]["topic"] for task in items}
                roots = [task for task in pool(tasks) if task["id"] in root_ids]
                if roots:
                    print("相关课题和下一步")
                    for root in roots:
                        next_step = root["topic_state"].get("next_step", "待下一次课题复核")
                        print(terminal_output(f"#{root['id']} {root['title']} · {next_step}"))
        return None
    if command in ("assess", "evidence"):
        path = Path(args.file)
        require(path.suffix.lower() == ".json", "科研材料请提供 UTF-8 JSON 文件")
        body = parse(path, engine.policy)
        if command == "assess":
            return research.assess_existing(args.id, args.by, body)
        return research.evidence(args.id, args.by, body)
    if command == "round":
        return research.round(args.id, args.by, args.round, args.task, knowledge=args.gain, no_gain=args.no_gain,
                              obstacle=args.obstacle, next_step=args.next, recovery=args.recovery)
    if command == "knowledge":
        return research.knowledge(args.id, args.by, args.kind, args.text)
    if command == "link":
        return research.link(args.id, args.by, args.relation, args.target, args.note)
    option = {"tier": "tier", "restart": "basis", "pause": "recovery", "close": "verdict"}[command]
    return research.control(args.id, args.by, command, args.reason, getattr(args, option))


def dispatch(a, e):
    cmd = a.cmd or "next"
    store, policy = e.store, e.policy
    uid, by = getattr(a, "id", None), getattr(a, "by", None)
    changed, result = None, 0
    if cmd in ("list", "next", "search", "inbox"):
        ranked_tasks = None
        with store.read_snapshot():
            tasks = store.tasks()
            all_tasks = tasks
            if cmd == "search":
                query = " ".join(a.query.split()).casefold()
                tasks = [t for t in tasks if query in task_search(t, store.events(t["id"]))]
        if cmd == "next":
            ranked_tasks = ranked(tasks, policy)
            tasks = ranked_tasks[:5]
        if cmd == "list" and a.track:
            tasks = [t for t in tasks if t["track"] == a.track]
        if cmd == "inbox":
            tasks = [t for t in tasks if highlighted(t, policy)]
        tokens = policy.limits["planned_tokens"]
        minutes = policy.limits["max_attention_minutes"]
        slots = policy.limits["batch"]
        for task in tasks:
            print_task(task)
            if cmd == "next" and getattr(a, "explain", False):
                tokens, minutes, slots = explain_task(task, policy, tokens, minutes, slots)
            if cmd == "inbox":
                print("      ", printable(headline(task)))
        if not tasks:
            print(
                "没有匹配的任务。"
                if cmd != "next"
                else "暂无待办。手动开始工作后可用 run 接收材料，或用 demo --open 体验。"
            )
        if cmd == "next" and getattr(a, "explain", False):
            print(
                f"未显示 {max(0, len(ranked_tasks) - len(tasks))} 项 · "
                f"暂停 {sum(t['paused'] for t in all_tasks)} 项"
            )
        return 0
    elif cmd == "doctor":
        print(
            "Python",
            sys.version.split()[0],
            "· SQLite",
            sqlite3.sqlite_version,
            "· Git",
            shutil.which("git") or "未安装",
        )
        print("工作区", printable(store.home))
        integrity = [row[0] for row in store.db.execute("PRAGMA quick_check")]
        foreign = store.db.execute("PRAGMA foreign_key_check").fetchall()
        print("完整性", "；".join(integrity))
        print("外键", "正常" if not foreign else f"{len(foreign)} 条异常")
        tasks = store.tasks()
        active = sum(t["stage"] not in ("delivered", "closed") and not t["paused"] for t in tasks)
        waiting = sum(t["stage"] in ("review", "decision") for t in tasks)
        unread = sum(highlighted(t, policy) for t in tasks)
        print("任务", f"共 {len(tasks)} · 活跃 {active} · 待评审/终审 {waiting} · 未读交付 {unread}")
        backups = sorted(
            path for path in (store.home / "backups").glob("state-*.sqlite3") if plain_file(path)
        )
        print("备份", f"{len(backups)} 个 · 最新 {printable(backups[-1].name)}" if backups else "无")
        for line in history_diagnostics(store.home / "history"):
            print(line)
        memory = available_memory_mb()
        print("可用内存", f"{memory} MB" if memory is not None else "当前系统无法读取")
        reason = headroom(store.home, policy.limits)
        print("资源预检", reason or "通过")
        print(resource_advice())
        print("公开检索", encode(policy.discovery))
        print("PI", *policy.leaders, "· 交接角色", *policy.workers)
        print("自动发送", "已配置开启（需自行确认零工具）" if policy.allow_send else "默认禁用")
        print("dsh", printable(shutil.which("dsh") or "未发现"), "· agy", printable(shutil.which("agy") or "未发现"))
        print("命令存在不代表已授权或有余额。默认不调用外部模型。")
        print("策略", encode(policy.limits))
        print("业务投入目标", encode(policy.targets))
        return int(integrity != ["ok"] or bool(foreign))
    elif cmd == "show":
        with store.read_snapshot():
            task, events = store.get(uid), store.events(uid)
        content = encode({"task": task, "events": events}) if a.json else markdown(task, events)
        print(terminal_output(content))
        return 0
    elif cmd == "stats":
        with store.read_snapshot():
            tasks, receipts = store.tasks(), store.receipts()
        if a.allocation:
            for name, lines in allocation(tasks, receipts, policy):
                print(f"{name} · 目标 / 实际人工分钟占比 / 实际 Token 占比")
                for line in lines:
                    print("  " + " · ".join(line))
            return 0
        values = coverage(tasks, receipts) if a.coverage else metrics(tasks, receipts)
        for k, v in values.items():
            print(f"{k}  {v}")
        return 0
    elif cmd == "history":
        print("\n".join(printable(line) for line in history_log(store).splitlines()))
        return 0
    elif cmd == "backup":
        if a.check is not None:
            return check_backup(a.check)
        print("备份已校验", store.backup())
        return 0
    elif cmd == "snapshot":
        version = snapshot(
            store, documents(store), round_name=a.round, max_bytes=policy.max_bytes
        )
        print("本地报告版本", version)
        if a.round is not None:
            print("轮次材料已保存并逐文件比对", store.home / "history" / "rounds" / a.round)
        return 0
    elif cmd in ("add", "import", "scan"):
        if cmd == "add":
            raw = {k: v for k, v in vars(a).items() if k not in ("cmd", "home") and v is not None}
        elif cmd == "import":
            raw = parse(Path(a.file), policy)
        else:
            raw = scan(a.repo, policy)
        uid, created = e.add(raw, Path(a.file).name if cmd == "import" else cmd)
        print("已新增" if created else "已存在，未重复建项")
        changed = store.get(uid)
    elif cmd == "collect":
        result = collect(a, policy, e)
        if a.preview:
            return result
    elif cmd == "plan":
        path = Path(a.assessment) if a.assessment else None
        require(path is None or path.suffix.lower() == ".json", "科研立项请提供 UTF-8 JSON 文件")
        changed = e.plan(uid, by, a.why, a.criterion, parse(path, policy) if path else None)
    elif cmd == "research":
        changed = research_dispatch(a, e)
        if changed is None:
            return 0
    elif cmd == "prepare":
        path = Path(a.file)
        require(path.suffix.lower() == ".json", "请提供仅包含 data 对象的 JSON 文件")
        changed = e.prepare(uid, by, parse(path, policy))
    elif cmd in ("pause", "resume"):
        changed = e.pause(uid, cmd == "pause", a.reason)
    elif cmd == "note":
        changed = e.note(uid, by, a.text)
    elif cmd == "assist":
        item = assist(e, uid, a.to, a.send, read_text(Path(a.excerpt), 12000) if a.excerpt else None)
        if not a.send:
            print(f"仅预览，未发送给 {a.to}。\n{item}")
            return 0
        changed = item
    elif cmd == "submit":
        changed = e.submit(uid, by, a.summary, read_text(Path(a.file), policy.max_bytes))
    elif cmd == "verify":
        changed = e.verify(uid, by, a.verdict == "pass", read_text(Path(a.proof), policy.max_bytes))
    elif cmd == "review":
        changed = e.review(uid, by, a.verdict == "pass", a.note)
    elif cmd == "decide":
        changed = e.decide(uid, by, a.choice, a.note, a.route, a.headline, a.value)
    elif cmd == "read":
        changed = e.mark_read(uid)
    elif cmd == "reuse":
        changed = e.reuse(uid, a.source, by, a.note)
    elif cmd == "feedback":
        changed = e.feedback(uid, a.ref, a.kind, amount(a.kind, a.amount), a.note)
    elif cmd == "run":
        report = run(e, a.limit, a.tokens, a.minutes, seconds=a.seconds, until_task=a.until_task,
                     until_deliveries=a.until_deliveries)
        result = batch(report)
        if report["stop"]:
            print("已保留检查点，资源恢复后再次运行即可刷新看板。")
            return result
        for t in store.tasks():
            if highlighted(t, policy):
                print(f"值得读 #{t['id']}  {printable(headline(t))}")
    elif cmd != "board":
        raise ValueError("未知命令")
    if changed:
        print_task(changed)
    path = export(store, policy, demo=(store.home / ".demo").is_file())
    return panel(path, getattr(a, "open", False)) or result


def main(argv=None):
    a = parser().parse_args(argv)
    try:
        if a.cmd == "backup" and a.check is not None:
            return check_backup(a.check)
        policy = Policy.load()
        if a.cmd == "collect" and a.preview:
            return collect(a, policy)
        home = a.home.expanduser().resolve()
        if a.cmd == "demo":
            path, report = demo(home, policy)
            code = batch(report)
            return panel(path, a.open) or code
        with Store(home) as store:
            return dispatch(a, Engine(store, policy))
    except (ValueError, OSError, sqlite3.Error, InvalidOperation, HTTPException) as exc:
        print(f"未完成 · {printable(exc)}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("已停止。已保存的阶段会保留，下一次 run 继续。", file=sys.stderr)
        return 130
