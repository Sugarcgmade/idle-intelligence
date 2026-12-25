"""Derived views of the research pool, knowledge map, reading periods and measured effort."""

from datetime import date, datetime, timedelta

from tracks import LABELS

from .research import DIRECTIONS, KNOWLEDGE, RELATIONS, RISKS, TIERS, TOPIC_STATUS


def pool(tasks):
    return sorted(
        (task for task in tasks if "topic_state" in task),
        key=lambda task: (
            task["topic_state"]["status"] != "active",
            tuple(TIERS).index(task["topic_state"]["tier"]),
            task["id"],
        ),
    )


def topic_line(task):
    state = task["topic_state"]
    return (
        f"#{task['id']} {task['title']} · {TIERS[state['tier']]} · {TOPIC_STATUS[state['status']]} · "
        f"连续 {state['dry_rounds']} 轮无新增"
    )


def knowledge_map(tasks):
    return {kind: [(task, task["knowledge"][kind]) for task in tasks if kind in task.get("knowledge", {})]
            for kind in KNOWLEDGE}


def map_lines(tasks):
    for kind, nodes in knowledge_map(tasks).items():
        yield KNOWLEDGE[kind]
        for task, content in nodes:
            yield f"  #{task['id']} {task['title']} · {content}"
    yield "关联"
    for task in tasks:
        for link in task.get("research_links", []):
            yield f"  #{task['id']} {RELATIONS[link['relation']]} #{link['to']} · {link['note']}"


def period_window(period, today=None):
    today = today or date.today()
    if period == "week":
        end = today - timedelta(days=today.weekday())
        return end - timedelta(days=7), end
    end = today.replace(day=1)
    return (end - timedelta(days=1)).replace(day=1), end


def brief(tasks, deliveries, policy, period, *, today=None):
    start, end = period_window(period, today)
    selected = []
    for task in tasks:
        evidence = task.get("research_evidence")
        if task["stage"] != "delivered" or not evidence or task["decision"]["value"] < policy.highlight:
            continue
        at = deliveries.get(task["id"])
        if at and start <= datetime.fromisoformat(at).astimezone().date() < end:
            selected.append(task)
    selected.sort(key=lambda task: (-task["decision"]["value"], -task["id"]))
    return start, end - timedelta(days=1), selected[:3 if period == "week" else 6]


def allocation(tasks, receipts, policy):
    """Compare targets with actual reported time and tokens, with an explicit unknown bucket."""
    by_id = {task["id"]: task for task in tasks}
    groups = (
        ("业务", {key: (LABELS[key], target) for key, target in policy.targets.items()}, lambda task: task["track"]),
        ("科研方向", DIRECTIONS, lambda task: task.get("research", {}).get("direction")),
        ("科研风险", RISKS, lambda task: task.get("research", {}).get("risk")),
    )
    for name, targets, categorize in groups:
        records = [
            row for row in receipts if row["kind"] in ("minutes", "tokens")
            and (name == "业务" or by_id[row["task"]]["track"] == "research")
        ]
        totals = {kind: sum(row["amount"] for row in records if row["kind"] == kind) for kind in ("minutes", "tokens")}
        lines = []
        for key, (label, target) in (*targets.items(), (None, ("未分类历史投入", None))):
            selected = [row for row in records if categorize(by_id[row["task"]]) == key]
            if key is None and not selected:
                continue
            shares = []
            for kind in ("minutes", "tokens"):
                read = sum(row["amount"] for row in selected if row["kind"] == kind)
                shares.append(f"{100 * read / totals[kind]:.1f}%" if totals[kind] else "未形成可统计分布")
            lines.append((label, "—" if target is None else f"{target}%", *shares))
        yield name, lines
