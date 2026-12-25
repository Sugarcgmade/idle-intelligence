"""Workflow transitions. Identity is an auditable local declaration, not authentication."""

from tracks import MODULES
from tracks.fields import integer, require, string, text

from .inputs import normalize
from .policy import actor, digest
from .research import Research

STAGES = {
    "new": "待立项",
    "ready": "待执行",
    "working": "待交接",
    "checking": "待验证",
    "review": "待独立审查",
    "decision": "待终审",
    "delivered": "已交付",
    "closed": "已终止",
}
TERMINAL = {"delivered", "closed"}
ACTIONS = {
    "new": "负责人写明选题价值和验收条件",
    "ready": "运行 run 执行下一批",
    "working": "执行者用 submit 交回产物",
    "checking": "验证产物与证据",
    "review": "独立审查人给出反例和判断",
    "decision": "负责人终审，决定交付、挽救或终止",
    "delivered": "结果已归档，可登记使用反馈",
    "closed": "失败经验已保留",
}


def status(task):
    return "已暂停" if task["paused"] else STAGES[task["stage"]]


def next_action(task):
    if task["paused"]:
        return f"用 resume {task['id']} 从{STAGES[task['stage']]}继续"
    if task["stage"] == "checking":
        return "用 run 自动复核" if task["data"] else "由独立验证者用 verify 登记复核证据"
    if task["stage"] == "ready" and task["track"] == "research" and not task.get("research"):
        return "由 PI 用 research assess 补录旧科研立项"
    return ACTIONS[task["stage"]]


def at(task, *stages):
    require(not task["paused"], "任务已暂停，请先 resume")
    require(task["stage"] in stages, f"当前{status(task)}。{next_action(task)}")


class Engine:
    def __init__(self, store, policy):
        self.store = store
        self.policy = policy
        self.research = Research(store, policy)

    def add(self, raw, origin="命令行"):
        return self.store.discover(normalize(raw, self.policy), origin)

    def plan(self, uid, by, why, criterion, assessment=None):
        by = self.policy.leader(by)
        task = self.store.get(uid)
        at(task, "new")
        require(task["track"] in self.policy.enabled, "此方向已停用")
        dependency = None
        if task["track"] == "research":
            require(assessment is not None, "科研立项需要 --assessment FILE，见 tracks/research/readme.md")
            dependency = self.research.bind(task, assessment)
        else:
            require(assessment is None, "--assessment 只适用于科研立项")
        task["plan"] = dict(by=by, why=string(why, "选题理由"), criterion=string(criterion, "验收条件"))
        task["stage"] = "ready"
        detail = dict(task["plan"])
        if assessment is not None:
            detail["research"] = task["research"]
        return self.store.update(task, by, "planned", task["plan"]["why"], detail, dependency=dependency)

    def prepare(self, uid, by, data):
        by = self.policy.leader(by)
        task = self.store.get(uid)
        at(task, "ready")
        require(task["track"] in self.policy.enabled, "此方向已停用")
        require(task["data"] is None and not task["rescues"], "不能覆盖原有材料或挽救路线")
        require(task["track"] != "research" or task.get("research"), "绑定材料前请用 research assess 补录旧科研立项")
        dependency = self.research.active(task)
        if task.get("research"):
            require("experiment" in task["research"], "请先冻结实验方案，原立项保留，可另开科研任务")
        spec = {k: task[k] for k in ("title", "track", "brief", "value", "chance", "attention")}
        if task["source"]:
            spec["source"] = task["source"]
        bound = normalize(dict(spec, data=data), self.policy)
        task["data"] = bound["data"]
        previous = task["tokens"]
        task["tokens"] = 0  # The selected deterministic processor uses no model tokens.
        return self.store.update(
            task,
            by,
            "prepared",
            "已绑定本地计算材料，原问题和验收条件保留",
            {"digest": digest(task["data"]), "previous_tokens": previous},
            dependency=dependency,
        )

    def pause(self, uid, paused, reason):
        task = self.store.get(uid)
        require(task["stage"] not in TERMINAL, "已归档，无需暂停或恢复")
        require(paused != task["paused"], "已处于该状态，不重复操作")
        dependency = None if paused else self.research.active(task)
        task["paused"] = paused
        return self.store.update(task, "owner", "paused" if paused else "resumed", string(reason, "备注"),
                                 dependency=dependency)

    def note(self, uid, by, note):
        task = self.store.get(uid)
        return self.store.update(task, actor(by), "note", string(note, "记录", 6000))

    def reuse(self, uid, source, by, note):
        task = self.store.get(uid)
        ref = self.store.get(source)
        require(ref["stage"] in TERMINAL and uid != source, "只能引用其他已归档的经验")
        require(source not in task["links"], "已经引用这条经验")
        task["links"].append(source)
        return self.store.update(task, actor(by), "reuse", string(note, "复用说明"), {"from": source})

    def execute(self, task):
        at(task, "ready")
        require(task["track"] in self.policy.enabled, "此方向已停用")
        require(task["track"] != "research" or task.get("research"), "首次执行前请用 research assess 补录旧科研立项")
        dependency = self.research.active(task)
        if task["data"] is None:
            task["stage"] = "working"
            return self.store.update(task, "system", "handoff", "已生成执行交接单，等待执行者返回产物",
                                     dependency=dependency)
        result = MODULES[task["track"]].work(task["data"])
        return self._submit(task, "python", result, dependency)

    def _submit(self, task, by, result, dependency):
        task.update(executor=by, result=result, stage="checking")
        return self.store.update(task, by, "submitted", result["summary"], {"digest": digest(result)},
                                 dependency=dependency)

    def submit(self, uid, by, summary, body, expected=None):
        task = self.store.get(uid)
        require(expected is None or task["rev"] == expected, "交接期间任务已更新，原回答未写入")
        at(task, "working")
        by = self._independent(task, by)
        result = {
            "summary": string(summary, "结论", 300),
            "body": text(body, "产物", self.policy.max_bytes, byte_limit=self.policy.max_bytes),
        }
        return self._submit(task, by, result, self.research.active(task))

    def _independent(self, task, by, *excluded):
        by = actor(by)
        historical_pi = {task["plan"]["by"]} if task["plan"] else set()
        historical_pi.update(
            event["actor"]
            for event in self.store.events(task["id"])
            if event["action"] in ("planned", "prepared", "rescued", "research-assessed", "research-evidence")
        )
        require(
            by not in (*self.policy.leaders, *historical_pi, "system", "python", *excluded),
            "请使用独立角色，PI、执行者、验证者和审查人不得相互代签",
        )
        return by

    def check(self, task):
        at(task, "checking")
        require(task["data"] is not None, "自定义任务需提供独立验证证据")
        dependency = self.research.active(task)
        ok, note = MODULES[task["track"]].check(task["data"], task["result"])
        return self._verify(task, "system", ok, note, dependency)

    def verify(self, uid, by, ok, evidence):
        task = self.store.get(uid)
        at(task, "checking")
        require(task["data"] is None, "此任务需运行 run 做自动复核")
        by = self._independent(task, by, task["executor"])
        evidence = text(evidence, "复核记录", self.policy.max_bytes, byte_limit=self.policy.max_bytes)
        require(
            evidence.split() != task["result"]["body"].split(),
            "请提供独立复核记录，不能直接复制产物",
        )
        return self._verify(task, by, ok, evidence, self.research.active(task))

    def _verify(self, task, by, ok, evidence, dependency):
        require(type(ok) is bool, "复核需明确通过或失败")
        task["proof"] = dict(by=by, passed=ok, evidence=evidence, digest=digest(task["result"]))
        task["stage"] = "review" if ok else "decision"
        return self.store.update(task, by, "verified" if ok else "failed", evidence, {"passed": ok},
                                 dependency=dependency)

    def review(self, uid, by, ok, note, expected=None):
        task = self.store.get(uid)
        require(expected is None or task["rev"] == expected, "交接期间任务已更新，原意见未写入")
        at(task, "review")
        by = self._independent(task, by, task["executor"], task["proof"]["by"])
        require(type(ok) is bool, "审查需明确通过或拒绝")
        require(task["proof"]["digest"] == digest(task["result"]), "产物发生变化，不能沿用旧验证")
        task["review"] = dict(
            by=by, passed=ok, note=string(note, "反例与审查意见", 6000), digest=digest(task["result"])
        )
        task["stage"] = "decision"
        return self.store.update(task, by, "approved" if ok else "rejected", task["review"]["note"],
                                 dependency=self.research.active(task))

    def decide(self, uid, by, choice, note, route=None, headline=None, value=None):
        task = self.store.get(uid)
        by = self.research.pi(task, by)
        note = string(note, "终审依据", 6000)
        require(choice in ("deliver", "rescue", "stop"), "未知终审操作")
        require(choice == "rescue" or route is None, "只有挽救时才填写 --route")
        require(choice == "deliver" or (headline is None and value is None), "只有交付时才填写摘要或评级")
        dependency = None
        if choice == "stop":
            at(task, *[s for s in STAGES if s not in TERMINAL])
            task["stage"] = "closed"
        else:
            at(task, "decision")
            dependency = self.research.active(task)
        if choice == "deliver":
            for check in (task["proof"], task["review"]):
                require(
                    check and check["passed"] and check["digest"] == digest(task["result"]),
                    "证据或独立审查未通过，不能交付",
                )
            if task["track"] == "research":
                self.research.deliver(task)
            task["stage"] = "delivered"
        if choice == "rescue":
            require(task["track"] != "research" or task.get("research"), "旧科研任务请留档，新路线可另开任务并预先冻结方案")
            require(task["rescues"] == 0, "挽救机会已用完，请记录结论并终止")
            route = string(route, "挽救的新路线", 2000)
            previous = {k: task[k] for k in ("result", "executor", "proof", "review", "data", "plan")}
            if "research_evidence" in task:
                previous["research_evidence"] = task.pop("research_evidence")
            task["plan"] = dict(task["plan"], rescue=route)
            # Return as an explicit handoff, never rerun the identical failed recipe.
            task.update(
                stage="ready",
                rescues=1,
                result=None,
                executor=None,
                proof=None,
                review=None,
                data=None,
                tokens=max(1, task["tokens"] or 2000),
            )
            return self.store.update(task, by, "rescued", note, {"route": route, "previous": previous},
                                     dependency=dependency)
        task["decision"] = {"by": by, "note": note, "choice": choice}
        if choice == "deliver":
            task["decision"]["headline"] = (
                task["result"]["summary"] if headline is None else string(headline, "交付摘要", 300)
            )
            task["decision"]["value"] = task["value"] if value is None else integer(value, "评级", 1, 5)
        return self.store.update(task, by, choice, note, task["decision"], dependency=dependency)

    def mark_read(self, uid):
        task = self.store.get(uid)
        at(task, "delivered")
        require(not task["read"], "已经读过")
        task["read"] = True
        return self.store.update(task, "owner", "read", "已读")

    def feedback(self, uid, ref, kind, amount, note):
        task = self.store.get(uid)
        ref = string(ref, "唯一凭据编号", 128).casefold()
        integer(amount, "数值", 0, 10**12)
        note = string(note, "依据", 2000)
        flags = {"accepted", "declined", "replicated", "refuted", "overrated", "missed"}
        require(kind in flags | {"income", "tokens", "minutes", "cost"}, "未知反馈类别")
        if kind in flags:
            require(amount == 0, "此类反馈不填写金额或数量")
        if kind in ("income", "accepted", "declined", "replicated", "refuted"):
            at(task, "delivered")
        if kind in ("accepted", "declined", "replicated", "refuted"):
            expected = "opensource" if kind in ("accepted", "declined") else "research"
            require(task["track"] == expected, "业务线与反馈类别不符")
        if kind in ("overrated", "missed"):
            require(task["stage"] in TERMINAL, "请在归档后记录判断偏差")
        if kind == "income":
            require(amount > 0, "到账金额须为正")
        return self.store.update(
            task, "owner", "feedback", note, {"ref": ref, "kind": kind, "amount": amount}, (ref, kind, amount)
        )
