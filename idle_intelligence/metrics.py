"""Outcomes, explicit denominators, and actual costs only."""

from .engine import STAGES


def metrics(tasks, receipts):
    done = {t["id"] for t in tasks if t["stage"] == "delivered"}
    records = {(r["task"], r["kind"]): r for r in receipts}

    def total(kind):
        return sum(r["amount"] for r in receipts if r["kind"] == kind)

    def ratio(track, yes, no):
        relevant = {t["id"] for t in tasks if t["track"] == track and t["id"] in done}
        outcomes = {}
        conflicts = set()
        for r in receipts:
            if r["kind"] in (yes, no) and r["task"] in relevant:
                previous = outcomes.get(r["task"])
                if previous is not None and previous != r["kind"]:
                    conflicts.add(r["task"])
                outcomes[r["task"]] = r["kind"]
        if conflicts:
            return "反馈冲突"
        positive = sum(k == yes for k in outcomes.values())
        return f"{positive}/{len(outcomes)}" if outcomes else "待反馈"

    def logged(kind):
        return total(kind) if any(k == kind for _, k in records) else "未记录"

    def efficiency(kind, scale):
        observed = {uid for uid in done if (uid, kind) in records}
        if not observed:
            return "未记录"
        if observed != done:
            return f"已记 {len(observed)}/{len(done)} 项"
        effort = sum(r["amount"] for r in receipts if r["kind"] == kind and r["task"] in done)
        if not effort:
            return "分母为零"
        return f"{len(done) * scale / effort:.3g}"

    return {
        "任务": len(tasks),
        "已交付": len(done),
        "已终止": sum(t["stage"] == "closed" for t in tasks),
        "实际到账": f"¥{total('income') / 100:.2f}",
        "额外支出": f"¥{total('cost') / 100:.2f}",
        "已记分钟": logged("minutes"),
        "已记 Token": logged("tokens"),
        "交付 / 人时": efficiency("minutes", 60),
        "交付 / 万 Token": efficiency("tokens", 10000),
        "开源采纳 / 已反馈": ratio("opensource", "accepted", "declined"),
        "研究复核成功 / 已反馈": ratio("research", "replicated", "refuted"),
        "高估案例": sum(k == "overrated" for _, k in records),
        "漏判案例": sum(k == "missed" for _, k in records),
        "知识复用": sum(len(t["links"]) for t in tasks),
    }


def coverage(tasks, receipts):
    delivered = {t["id"] for t in tasks if t["stage"] == "delivered"}
    result = {}
    for track, yes, no in (
        ("opensource", "accepted", "declined"),
        ("research", "replicated", "refuted"),
    ):
        relevant = {t["id"] for t in tasks if t["track"] == track and t["id"] in delivered}
        outcomes = {}
        conflicts = set()
        for receipt in receipts:
            uid = receipt["task"]
            if uid not in relevant or receipt["kind"] not in (yes, no):
                continue
            previous = outcomes.get(uid)
            if previous is not None and previous != receipt["kind"]:
                conflicts.add(uid)
            outcomes[uid] = receipt["kind"]
        total = len(relevant)
        if not total:
            value = "暂无交付"
        else:
            rate = len(outcomes) / total
            value = f"{len(outcomes)}/{total}（{rate:.0%}）"
            if conflicts:
                value += f" · 冲突 {len(conflicts)}"
        result["开源结果反馈登记" if track == "opensource" else "研究结果反馈登记"] = value
    for kind, label in (("minutes", "交付分钟登记覆盖"), ("tokens", "交付 Token 登记覆盖")):
        observed = {r["task"] for r in receipts if r["kind"] == kind and r["task"] in delivered}
        total = len(delivered)
        result[label] = (
            f"{len(observed)}/{total}（{len(observed) / total:.0%}）" if total else "暂无交付"
        )
    stages = ("new", "ready", "working", "checking", "review", "decision", "delivered", "closed")
    result["阶段分布"] = " · ".join(
        f"{STAGES[stage]} {sum(t['stage'] == stage for t in tasks)}" for stage in stages
    )
    return result
