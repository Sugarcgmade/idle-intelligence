"""Deterministic fixtures. This is the only simulated review path."""

from dataclasses import replace

from tracks import MODULES

from .engine import Engine
from .inputs import linked, parse
from .policy import ROOT
from .reports import export
from .scheduler import run
from .store import Store


def demo(home, policy):
    folder = home / "demo"
    if folder.is_symlink() or (folder.exists() and (linked(folder) or not (folder / ".demo").is_file())):
        raise ValueError("demo 目录非本程序生成，请更换演示工作区")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ".demo").touch()
    policy = replace(policy, leaders=("demo-pi",))
    with Store(folder) as store:
        engine = Engine(store, policy)
        ids, created_ids = [], []
        for track in MODULES:
            if track not in policy.enabled:
                continue
            raw = parse(ROOT / "tracks" / track / "example.json", policy)
            uid, created = engine.add(raw, "内置模拟数据")
            if created:
                created_ids.append(uid)
            ids.append(uid)
            if store.get(uid)["stage"] == "new":
                engine.plan(uid, "demo-pi", "模拟演示流程", "核对示例计算或文本结构，不能做现实推断")
        result = run(engine)
        for uid in ids:
            task = store.get(uid)
            if task["stage"] == "review":
                engine.review(
                    uid, "demo-reviewer", True, "模拟意见。只确认离线示例能运行，材料未经现实核实。"
                )
            if store.get(uid)["stage"] == "decision" and store.get(uid)["review"]:
                engine.decide(uid, "demo-pi", "deliver", "模拟终审。只用于体验工作流。")
        result["added"] = created_ids
        return export(store, policy, demo=True), result
