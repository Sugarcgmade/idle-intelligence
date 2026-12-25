"""PI admissions, topic checkpoints, and evidence on versioned research tasks."""

import re
import unicodedata
from datetime import date

from tracks.fields import integer, keys, number, require, string

from .policy import digest
from .rounds import round_key

DIRECTIONS = {
    "deepen": ("现有路线深挖", 40),
    "new-route": ("主线新路线", 30),
    "cross-field": ("跨学科探索", 20),
    "free": ("自由探索", 10),
}
RISKS = {
    "steady": ("相对确定", 20),
    "original": ("高水平原创", 40),
    "high": ("高风险高回报", 30),
    "unknown": ("完全未知", 10),
}
WEIGHTS = {"value": 25, "originality": 20, "depth": 20, "relevance": 15, "testability": 10, "extension": 10}
TIERS = {"core": "核心攻关", "potential": "潜力", "probe": "初探", "idea": "灵感"}
TOPIC_STATUS = {"active": "推进中", "paused": "已暂停", "answered": "已有答案", "impossible": "路线不可行"}
KNOWLEDGE = {"question": "问题", "method": "理论方法", "failure": "反例失败", "result": "科研成果"}
RELATIONS = {"source": "来源", "supports": "支撑", "refutes": "反驳", "revises": "修正", "follow-up": "后续问题"}
CERTAINTY = {"proved": "已证明", "experimental": "实验支持", "observed": "有限证据支持", "conjecture": "猜想"}
FINDINGS = (
    "finding", "failure-condition", "upper-bound", "refuted-assumption", "new-question", "equivalence",
    "conjecture", "internal",
)
LAYERS = {
    "L1": "逻辑自检",
    "L2": "主动证伪",
    "L3": "独立模型对抗复核",
    "L4": "可复现对照与消融",
    "L5": "创新声明原文核查",
    "L6": "重要数学命题形式化",
}


def choice(value, name, allowed):
    require(isinstance(value, str) and value in allowed, f"{name} 可用值为 " + ", ".join(allowed))
    return value


def fields(data, *names):
    return {name: string(data[name], name, 6000) for name in names}


def flag(value, name):
    require(type(value) is bool, f"{name} 必须为 true 或 false")
    return value


def iso_date(value, name):
    value = string(value, name, 10)
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{name} 需要 YYYY-MM-DD 日期") from exc
    require(parsed.isoformat() == value, f"{name} 需要 YYYY-MM-DD 日期")
    return parsed


def literature(data):
    keys(data, ("searched_at", "records", "gap", "gap_state"))
    gap_state = choice(data["gap_state"], "gap_state", ("open", "pending", "answered"))
    require(gap_state != "answered", "已有充分答案，保留问题与原文证据，不重复立项")
    searched = iso_date(data["searched_at"], "searched_at")
    require(searched <= date.today(), "检索日期不能晚于今天")
    records = data["records"]
    require(isinstance(records, list) and 3 <= len(records) <= 60, "records 需提供 3–60 条文献核查记录")
    checked = []
    for record in records:
        keys(record, ("domain", "query", "source", "gap", "status"), ("location", "overlap", "preprint"))
        domain = choice(record["domain"], "domain", ("field", "adjacent", "math"))
        status = choice(record["status"], "status", ("verified", "no-match", "unchecked"))
        item = dict(fields(record, "query", "source", "gap"), domain=domain, status=status)
        if status == "verified":
            for name in ("location", "overlap"):
                item[name] = string(record.get(name), name, 6000)
            item["preprint"] = flag(record.get("preprint"), "preprint")
        else:
            require(not {"location", "overlap", "preprint"} & record.keys(), "仅已查阅原文的记录填写文献位置、重合点和预印本状态")
        checked.append(item)
    require({item["domain"] for item in checked} == {"field", "adjacent", "math"}, "查重须覆盖本领域、相邻领域和数学")
    return dict(fields(data, "gap"), searched_at=searched.isoformat(), records=checked, gap_state=gap_state)


def assessment(data):
    keys(data, (
        "direction", "risk", "origin", "contribution", "driver", "rationale", "change", "scores", "premises",
        "assumptions", "baseline", "falsifier", "budget", "literature", "deep_learning", "claims_novelty",
        "important_math",
    ), ("experiment", "exception", "pi_override", "topic", "basis", "tier", "observation", "competing", "derivation", "scope"))
    direction = choice(data["direction"], "direction", DIRECTIONS)
    driver = choice(data["driver"], "driver", ("theory", "phenomenon"))
    result = dict(
        fields(data, "rationale", "change", "assumptions", "baseline", "falsifier", "budget"),
        direction=direction,
        risk=choice(data["risk"], "risk", RISKS),
        driver=driver,
        origin=choice(data["origin"], "origin", (
            "classic", "anomaly", "transfer", "first-principles", "contradiction", "historical-gap",
            "engineering-tension", "open-problem",
        )),
        contribution=choice(data["contribution"], "contribution", (
            "new-finding", "new-method", "new-theory", "new-question", "first-application", "local-improvement",
        )),
        literature=literature(data["literature"]),
        claims_novelty=flag(data["claims_novelty"], "claims_novelty"),
        important_math=flag(data["important_math"], "important_math"),
    )
    require(
        result["contribution"] not in ("new-finding", "new-method", "new-theory") or result["claims_novelty"],
        "新发现、新方法或新理论贡献必须同时声明创新并完成原文核查",
    )
    if result["claims_novelty"]:
        records = result["literature"]["records"]
        require(
            all(row["status"] != "unchecked" for row in records)
            and any(row["status"] == "verified" for row in records),
            "创新声明须在立项时完成三个检索范围的核查，并至少核对一条原文",
        )
    require(not result["claims_novelty"] or result["literature"]["gap_state"] == "open",
             "文献缺口待核查时只可试探，不可声明创新")
    if driver == "phenomenon":
        require("derivation" not in data, "现象驱动请写 observation 和 competing")
        for name in ("observation", "competing"):
            result[name] = string(data.get(name), name, 6000)
    else:
        require(not {"observation", "competing"} & data.keys(), "只有现象驱动填写 observation 和 competing")
        result["derivation"] = string(data.get("derivation"), "从假设出发的推导", 6000)
    main = direction in ("deepen", "new-route")
    if main or "scope" in data:
        scope = data.get("scope")
        keys(scope, ("single_frame", "optical", "unknown_noise", "position_and_separation"))
        scope = {name: flag(scope[name], name) for name in scope}
        require(
            not main or all(scope.values()),
            "主线范围必须为单帧光学、定位与分离，不固定噪声分布",
        )
        result["scope"] = scope
    premises = data["premises"]
    allowed = ("local-sparse", "structured-background")
    require(
        isinstance(premises, list) and len(premises) <= 12
        and all(isinstance(p, str) and (not main or p in allowed) for p in premises)
        and len(premises) == len(set(premises)),
        "premises 需为不重复的列表，主线只可用 local-sparse 和 structured-background",
    )
    result["premises"] = [string(premise, "先验", 300) for premise in premises]
    weights = {key: weight for key, weight in WEIGHTS.items() if direction != "free" or key != "relevance"}
    keys(data["scores"], weights)
    scored = {}
    for key, weight in weights.items():
        score = data["scores"][key]
        keys(score, ("points", "why"))
        scored[key] = dict(points=number(score["points"], key, 0, weight), **fields(score, "why"))
    result["scores"] = scored
    result["score"] = round(100 * sum(s["points"] for s in scored.values()) / sum(weights.values()), 2)
    result["deep_learning"] = flag(data["deep_learning"], "deep_learning")
    if result["deep_learning"]:
        require(direction == "free", "深度学习例外仅适用于自由探索")
        exception = data.get("exception")
        keys(exception, ("relevance_evidence", "venue_evidence", "publication_source", "published_at"))
        published = iso_date(exception["published_at"], "published_at")
        searched = date.fromisoformat(result["literature"]["searched_at"])
        try:
            earliest = searched.replace(year=searched.year - 1)
        except ValueError:
            earliest = searched.replace(year=searched.year - 1, day=28)
        require(earliest <= published <= searched, "深度学习例外要求正式发表不超过检索日前一年")
        result["exception"] = dict(fields(exception, "relevance_evidence", "venue_evidence", "publication_source"),
                                   published_at=published.isoformat())
        require(
            any(
                row["status"] == "verified" and not row["preprint"]
                and row["source"] == result["exception"]["publication_source"]
                for row in result["literature"]["records"]
            ),
            "深度学习例外须关联一条已核实、非预印本且来源一致的正式发表记录",
        )
    else:
        require("exception" not in data, "只有深度学习例外需要 exception")
    if "experiment" in data:
        names = ("samples", "metrics", "controls", "comparison_budget", "stop_condition")
        keys(data["experiment"], names)
        result["experiment"] = fields(data["experiment"], *names)
    if "pi_override" in data:
        result["pi_override"] = string(data["pi_override"], "PI 取舍理由", 6000)
    if "topic" in data:
        require("tier" not in data, "沿用课题层级，请用 research tier 调整")
        result["topic"] = integer(data["topic"], "课题编号", 1, 2**63 - 1)
        result["basis"] = string(data.get("basis"), "推进课题的新依据", 6000)
    else:
        require("basis" not in data, "新课题无需填写已有课题的推进依据")
        result["tier"] = choice(data.get("tier", "probe"), "tier", TIERS)
    return result


def validation(data, task):
    keys(data, ("kind", "certainty", "layers", "reading"), ("skipped", "l3_reviewer", "l3_model", "revision_reason"))
    kind = choice(data["kind"], "kind", FINDINGS)
    certainty = choice(data["certainty"], "certainty", CERTAINTY)
    require((kind == "conjecture") == (certainty == "conjecture"), "猜想的成果类型及证据状态须一致")
    reading_keys = ("one_minute", "five_minutes", "deep_reading")
    keys(data["reading"], reading_keys)
    required = set() if kind in ("conjecture", "internal") else {"L1", "L2", "L3"}
    admitted = task["research"]
    if required:
        if "experiment" in admitted or certainty == "experimental" or task["data"] is not None:
            required.add("L4")
            require("experiment" in admitted, "实验结论须有立项时冻结的实验方案")
        if admitted["claims_novelty"]:
            required.add("L5")
            sources = admitted["literature"]["records"]
            require(any(row["status"] == "verified" for row in sources)
                    and {row["domain"] for row in sources if row["status"] != "unchecked"} == {"field", "adjacent", "math"},
                    "创新声明需要核对原文，并完成三个检索范围的核查")
    keys(data["layers"], required, LAYERS.keys() - required)
    absent = LAYERS.keys() - data["layers"].keys()
    skipped = data.get("skipped", {})
    keys(skipped, {"L6"} if required and admitted["important_math"] and "L6" in absent else (), absent)
    record = dict(
        kind=kind, certainty=certainty, layers=fields(data["layers"], *data["layers"]), skipped=fields(skipped, *skipped),
        reading=fields(data["reading"], *reading_keys), digest=digest(task["result"]),
    )
    if "L3" in record["layers"]:
        reviewer = string(data.get("l3_reviewer"), "独立模型审查署名", 64).casefold()
        require(task["review"] and task["review"]["passed"] and task["review"]["by"] == reviewer,
                "L3 需先由对应独立角色通过 review 登记，署名必须一致")
        record.update(l3_reviewer=reviewer, l3_model=string(data.get("l3_model"), "实际独立审查模型", 128))
    else:
        require(not {"l3_reviewer", "l3_model"} & data.keys(), "未登记 L3 时无需填写模型或独立审查署名")
    prior = task.get("research_evidence")
    if prior == record:
        return record
    if prior is not None:
        record["revision_reason"] = string(data.get("revision_reason"), "证据修正理由", 6000)
    else:
        require("revision_reason" not in data, "首次登记证据无需填写修正理由")
    return record


class Research:
    def __init__(self, store, policy):
        self.store = store
        self.policy = policy

    def task(self, uid):
        task = self.store.get(uid)
        require(task["track"] == "research", "此操作只适用于科研任务")
        return task

    def pi(self, task, by):
        by = self.policy.leader(by)
        roles = {task.get("executor"), (task.get("proof") or {}).get("by"),
                 (task.get("review") or {}).get("by")}
        roles.update(
            event["actor"] for event in self.store.events(task["id"])
            if event["action"] in ("submitted", "verified", "failed", "approved", "rejected")
        )
        require(
            by not in {role.casefold() for role in roles if isinstance(role, str)},
            "PI 不得签署自己参与执行、验证或审查的任务",
        )
        return by

    def root(self, uid):
        task = self.task(uid)
        require("topic_state" in task, "请提供科研课题的根任务编号，可用 research pool 查看")
        return task

    def active(self, task):
        admitted = task.get("research")
        if admitted is None:
            return None
        root_id = admitted["topic"]
        root = task if root_id == task["id"] else self.root(root_id)
        require(root["topic_state"]["status"] == "active", f"课题 #{root_id} 当前{TOPIC_STATUS[root['topic_state']['status']]}，请查看 research pool")
        return None if root_id == task["id"] else (root_id, root["rev"])

    def bind(self, task, data):
        require("research" not in task, "科研立项依据已冻结，请保留原方案并另开任务")
        admitted = assessment(data)
        if task["data"] is not None:
            require("experiment" in admitted, "结构化实验任务须冻结实验方案")
        dependency = None
        if "topic" in admitted:
            root = self.root(admitted["topic"])
            require(root["topic_state"]["status"] == "active", "已暂停或归档的课题不能新增任务")
            dependency = (root["id"], root["rev"])
        else:
            task["topic_state"] = dict(status="active", tier=admitted.pop("tier"), dry_rounds=0)
            admitted["topic"] = task["id"]
        task["research"] = admitted
        task.setdefault("knowledge", {}).setdefault("question", admitted["change"])
        return dependency

    def assess_existing(self, uid, by, data):
        task = self.task(uid)
        require(task["stage"] == "ready" and not task["rescues"], "只可为尚未首次执行的旧立项补录，已执行的记录留档")
        by = self.pi(task, by)
        dependency = self.bind(task, data)
        return self.store.update(task, by, "research-assessed", "补录科研立项依据", task["research"], dependency=dependency)

    def evidence(self, uid, by, data):
        task = self.task(uid)
        require(task.get("research") and task["result"], "请先完成科研立项与产物登记")
        require(task["stage"] not in ("delivered", "closed"), "已归档的产物证据不能改写")
        require(not task["paused"], "任务已暂停，请先 resume")
        by = self.pi(task, by)
        dependency = self.active(task)
        record = validation(data, task)
        require(task.get("research_evidence") != record, "已登记同一份分层证据")
        task["research_evidence"] = record
        return self.store.update(task, by, "research-evidence", "登记分层验证与阅读稿", record, dependency=dependency)

    def deliver(self, task):
        record = task.get("research_evidence")
        require(task.get("research") and record, "交付科研成果前请完成科研立项与 research evidence 分层验证")
        require(record["kind"] not in ("conjecture", "internal"), "猜想及内部试探只做本地预览，不能进入已验证交付")
        require(record["digest"] == digest(task["result"]), "产物版本已变，请重新登记分层验证")
        task.setdefault("knowledge", {}).setdefault("result", record["reading"]["one_minute"])

    def round(self, uid, by, name, tasks, *, knowledge=None, no_gain=None, obstacle, next_step, recovery):
        task = self.root(uid)
        by = self.policy.leader(by)
        state = task["topic_state"]
        self.active(task)
        stamp = round_key(name)
        require(stamp is not None and stamp[0] <= date.today(), "轮次需用有效日期，如 YYYY-MM-DD 或 YYYY-MM-DD-02")
        require(not state.get("last_round") or stamp > round_key(state["last_round"]), "轮次须按时间登记，已登记的轮次不会重复计数")
        require((knowledge is None) != (no_gain is None), "请明确登记新增认识或无增量原因，二者选一")
        require(tasks and len(tasks) == len(set(tasks)), "至少关联一条课题任务，不可重复")
        for task_id in tasks:
            related = self.task(task_id)
            require(related.get("research", {}).get("topic") == uid, f"#{task_id} 不属于课题 #{uid}")
        finding = string(knowledge if knowledge is not None else no_gain, "轮次结论", 6000)
        state.update(
            last_round=name, dry_rounds=(0 if knowledge is not None else state["dry_rounds"] + 1),
            obstacle=string(obstacle, "障碍或失败路线", 6000), next_step=string(next_step, "下一步", 6000),
            recovery=string(recovery, "恢复条件", 6000), last_finding=finding,
        )
        if state["dry_rounds"] >= 3:
            state["status"] = "paused"
            state["reason"] = "连续三轮无实质认知增量"
        details = dict(state, tasks=tasks, gained=knowledge is not None)
        return self.store.update(task, by, "research-round", finding, details)

    def control(self, uid, by, operation, reason, option=None):
        task = self.root(uid)
        by = self.policy.leader(by)
        state = task["topic_state"]
        reason = string(reason, "操作依据", 6000)
        if operation == "tier":
            tier = choice(option, "tier", TIERS)
            require(state["tier"] != tier, "课题已经处于该层级")
            state["tier"] = tier
        elif operation == "restart":
            require(state["status"] == "paused", "只有暂停的课题可以重启")
            basis = choice(option, "basis", ("theory", "evidence", "path"))
            normalized = re.sub(
                r"[\W_]+", " ", unicodedata.normalize("NFKC", reason).casefold(), flags=re.UNICODE
            ).strip()
            prior = {
                re.sub(
                    r"[\W_]+", " ", unicodedata.normalize("NFKC", event["note"]).casefold(), flags=re.UNICODE
                ).strip()
                for event in self.store.events(uid) if event["action"] == "research-restart"
            }
            require(normalized not in prior,
                    "这项依据已用于重启，请提供新的理论、证据或路径")
            state.pop("reason", None)
            state.update(status="active", dry_rounds=0, restart_basis=basis, restart_note=reason)
        elif operation == "pause":
            self.active(task)
            state.update(status="paused", reason=reason, recovery=string(option, "恢复条件", 6000))
        elif operation == "close":
            require(state["status"] in ("active", "paused"), "课题已经归档")
            state.update(status=choice(option, "结论", ("answered", "impossible")), reason=reason)
        else:
            raise ValueError("未知课题操作")
        return self.store.update(task, by, f"research-{operation}", reason, state)

    def knowledge(self, uid, by, kind, content):
        task = self.task(uid)
        by = self.policy.leader(by)
        kind = choice(kind, "知识类别", KNOWLEDGE)
        require(kind != "result" or task["stage"] == "delivered", "科研成果须完成验证和终审交付，猜想可用问题或理论方法保存")
        content = string(content, "知识摘要", 6000)
        existing = task.setdefault("knowledge", {})
        require(existing.get(kind) != content, "已登记相同的知识摘要")
        prior = existing.get(kind)
        existing[kind] = content
        return self.store.update(task, by, "research-knowledge", content, dict(kind=kind, previous=prior))

    def link(self, uid, by, relation, target, note):
        task = self.task(uid)
        by = self.policy.leader(by)
        self.task(target)
        require(uid != target, "知识关联需要两个不同的任务")
        relation = choice(relation, "关联关系", RELATIONS)
        link = dict(to=target, relation=relation, note=string(note, "关联根据", 6000))
        links = task.setdefault("research_links", [])
        require(link not in links, "已登记相同的关联")
        links.append(link)
        return self.store.update(task, by, "research-link", link["note"], link)
