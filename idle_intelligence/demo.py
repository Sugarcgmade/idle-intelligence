"""Deterministic fixtures. This is the only simulated review path."""

import os
from dataclasses import replace

from tracks import MODULES
from tracks.fields import require

from .engine import Engine
from .inputs import linked, parse, plain_file
from .policy import ROOT
from .reports import export
from .scheduler import run
from .store import Store


def demo(home, policy):
    folder = home / "demo"
    marker = folder / ".demo"
    if folder.is_symlink() or (folder.exists() and (linked(folder) or not plain_file(marker))):
        raise ValueError("demo 目录非本程序生成，请更换演示工作区")
    folder.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(marker):
        require(plain_file(marker), "demo 标记异常")
    marker.touch(exist_ok=True)
    policy = replace(
        policy,
        leaders=("demo-pi",),
        limits=dict(policy.limits, batch=max(1, len(policy.enabled))),
    )
    with Store(folder) as store:
        engine = Engine(store, policy)
        research_examples = ROOT / "tracks" / "research"
        ids, created_ids = [], []
        for track in MODULES:
            if track not in policy.enabled:
                continue
            raw = parse(ROOT / "tracks" / track / "example.json", policy)
            if track == "research":
                # Keep old demo reports intact when an older demo has an unfinished research item.
                legacy = [t for t in store.tasks() if t["title"] == raw["title"] and not t.get("research")]
                if legacy:
                    raw["title"] += "（科研流程演示）"
            uid, created = engine.add(raw, "内置模拟数据")
            if created:
                created_ids.append(uid)
            ids.append(uid)
            if store.get(uid)["stage"] == "new":
                assessment = parse(research_examples / "assessment-example.json", policy) if track == "research" else None
                engine.plan(uid, "demo-pi", "模拟演示流程", "核对示例计算或文本结构，不能做现实推断", assessment)
        result = run(engine)
        for uid in ids:
            task = store.get(uid)
            if task["stage"] == "review":
                engine.review(
                    uid, "demo-reviewer", True, "模拟意见。只确认离线示例能运行，材料未经现实核实。"
                )
            task = store.get(uid)
            if task["stage"] == "decision" and task["review"]:
                if task["track"] == "research" and "research_evidence" not in task:
                    engine.research.evidence(uid, "demo-pi", parse(research_examples / "validation-example.json", policy))
                engine.decide(uid, "demo-pi", "deliver", "模拟终审。只用于体验工作流。")
        result["added"] = created_ids
        return export(store, policy, demo=True), result
