from contextlib import redirect_stdout
from copy import deepcopy
from dataclasses import replace
from datetime import date, datetime, timedelta
from io import StringIO
from unittest.mock import patch

from idle_intelligence.cli import main
from idle_intelligence.discovery import endpoint
from idle_intelligence.engine import Engine
from idle_intelligence.inputs import parse
from idle_intelligence.policy import ROOT, Policy
from idle_intelligence.research import assessment
from idle_intelligence.research_views import allocation, brief
from idle_intelligence.scheduler import run
from idle_intelligence.store import Store
from tests.support import Case, RESEARCH_EXAMPLES


class ResearchWorkflow(Case):
    def records(self):
        return parse(RESEARCH_EXAMPLES / "validation-example.json", self.policy)

    def test_plan_requires_freeze_and_scores_free_exploration(self):
        uid = self.new()
        with self.assertRaisesRegex(ValueError, "--assessment"):
            self.engine.plan(uid, "codex", "why", "goal")
        data = self.assessment()
        data["contribution"] = "new-theory"
        with self.assertRaisesRegex(ValueError, "必须同时声明创新"):
            self.engine.plan(uid, "codex", "why", "goal", data)
        data["contribution"] = "new-question"
        disputed = deepcopy(data)
        disputed["literature"]["gap_state"] = "answered"
        with self.assertRaisesRegex(ValueError, "已有充分答案"):
            self.engine.plan(uid, "codex", "why", "goal", disputed)
        displaced = deepcopy(data)
        displaced.pop("experiment")
        with self.assertRaisesRegex(ValueError, "冻结实验"):
            self.engine.plan(uid, "codex", "why", "goal", displaced)
        self.assertEqual(len(self.store.events(uid)), 1)
        ready = self.engine.plan(uid, "codex", "why", "goal", data)
        self.assertAlmostEqual(ready["research"]["score"], round(100 * 38 / 85, 2))
        self.assertEqual(ready["research"]["direction"], "free")
        self.assertEqual(ready["research"]["risk"], "steady")
        self.assertEqual(self.store.events(uid)[-1]["detail"]["research"], ready["research"])

    def test_deep_learning_exception_scope_and_calendar_anniversary(self):
        data = self.assessment()
        data["literature"]["searched_at"] = "2025-06-18"
        data["deep_learning"] = True
        data["exception"] = dict(relevance_evidence="example link", venue_evidence="venue standing",
                                 publication_source="formal version", published_at="2024-06-18")
        with self.assertRaisesRegex(ValueError, "正式发表记录"):
            assessment(data)
        formal = data["literature"]["records"][0]
        formal.update(status="verified", location="section 2", overlap="formal publication",
                      preprint=False, source="formal version")
        self.assertTrue(assessment(data)["deep_learning"])
        formal["preprint"] = True
        with self.assertRaisesRegex(ValueError, "正式发表记录"):
            assessment(data)
        formal["preprint"] = False
        formal["source"] = "different version"
        with self.assertRaisesRegex(ValueError, "来源一致"):
            assessment(data)
        formal["source"] = "formal version"
        data["exception"]["published_at"] = "2024-06-17"
        with self.assertRaisesRegex(ValueError, "正式发表"):
            assessment(data)
        data["exception"]["published_at"] = "2024-06-18"
        data["direction"] = "deepen"
        data["scope"] = dict(single_frame=True, optical=True, unknown_noise=True, position_and_separation=True)
        data["scores"]["relevance"] = dict(points=12, why="single frame")
        data["premises"] = ["local-sparse"]
        with self.assertRaisesRegex(ValueError, "自由探索"):
            assessment(data)
        data["deep_learning"] = False
        del data["exception"]
        data["scope"]["unknown_noise"] = False
        with self.assertRaisesRegex(ValueError, "不固定噪声分布"):
            assessment(data)

    def test_non_main_scope_preserves_actual_boolean_limits(self):
        data = self.assessment()
        data["scope"] = dict(single_frame=True, optical=False, unknown_noise=True, position_and_separation=False)
        self.assertEqual(assessment(data)["scope"], data["scope"])
        data["scope"]["optical"] = "false"
        with self.assertRaisesRegex(ValueError, "optical 必须为 true 或 false"):
            assessment(data)

    def test_legacy_database_can_view_and_assess_a_ready_task(self):
        uid = self.new()
        task = self.store.get(uid)
        task.update(stage="ready", plan={"by": "codex", "why": "legacy", "criterion": "frozen"})
        self.store.update(task, "codex", "planned", "legacy")
        self.assertEqual(run(self.engine)["deferred"], [uid])
        with Store(self.home) as second:
            engine = Engine(second, self.policy)
            engine.research.assess_existing(uid, "codex", self.assessment())
            self.assertEqual(run(engine)["processed"], [uid])
        self.assertEqual(self.store.get(uid)["plan"]["why"], "legacy")

    def test_unassessed_legacy_executed_task_can_archive_a_new_route_without_rescuing(self):
        uid = self.new()
        task = self.store.get(uid)
        task.update(stage="decision", plan={"by": "codex", "why": "legacy", "criterion": "frozen"})
        self.store.update(task, "codex", "historical-fixture", "legacy")
        with self.assertRaisesRegex(ValueError, "另开任务"):
            self.engine.decide(uid, "codex", "rescue", "legacy", route="new route")
        self.assertEqual(self.engine.decide(uid, "codex", "stop", "new route archived")["stage"], "closed")

    def child(self, root, title="follow-up"):
        uid = self.new({"track": "research", "title": title, "tokens": 0, "attention": 0})
        data = self.assessment()
        del data["tier"]
        data.update(topic=root, basis="New boundary sample")
        self.engine.plan(uid, "codex", "test", "compare", data)
        return uid

    def round(self, uid, name, *, gain=None):
        return self.engine.research.round(
            uid, "codex", name, [uid], knowledge=gain, no_gain=None if gain else "same obstacle",
            obstacle="missing pairs", next_step="check logs", recovery="new sample evidence",
        )

    def test_three_dry_rounds_block_topic_while_restarting_preserves_task(self):
        root = self.ready()
        child = self.child(root)
        self.round(root, "2025-01-01")
        with self.assertRaisesRegex(ValueError, "重复计数"):
            self.round(root, "2025-01-01")
        self.round(root, "2025-01-01-02", gain="failed in a previously unknown regime")
        self.round(root, "2025-01-01-03")
        self.round(root, "2025-01-01-04")
        terminal_round = self.round(root, "2025-01-01-05")
        self.assertEqual(terminal_round["topic_state"]["status"], "paused")
        self.assertEqual(run(self.engine)["processed"], [])
        self.engine.pause(child, True, "manual pause")
        with self.assertRaisesRegex(ValueError, "课题.*已暂停"):
            self.engine.pause(child, False, "would bypass topic stop")
        restarted = self.engine.research.control(root, "codex", "restart", "independent observations", "evidence")
        self.assertNotIn("reason", restarted["topic_state"])
        self.assertEqual(restarted["topic_state"]["dry_rounds"], 0)
        self.engine.pause(child, False, "topic resumed")
        self.assertEqual(self.store.get(child)["rescues"], 0)
        self.assertIn(child, run(self.engine)["processed"])

    def test_restart_reason_rejects_case_and_punctuation_variants(self):
        root = self.ready()
        self.round(root, "2025-01-01")
        self.round(root, "2025-01-02")
        self.round(root, "2025-01-03")
        self.engine.research.control(root, "owner", "restart", "same evidence", "evidence")
        self.engine.research.control(root, "owner", "pause", "pause again", "new sample")
        with self.assertRaisesRegex(ValueError, "已用于重启"):
            self.engine.research.control(root, "owner", "restart", "SAME evidence.", "evidence")
        with self.assertRaisesRegex(ValueError, "已用于重启"):
            self.engine.research.control(root, "owner", "restart", "ＳＡＭＥ evidence.", "evidence")
        restarted = self.engine.research.control(root, "owner", "restart", "new independent sample", "evidence")
        self.assertEqual(restarted["topic_state"]["status"], "active")

    def test_changed_topic_revision_rejects_pending_child_write(self):
        root = self.ready()
        uid = self.child(root)
        task = self.store.get(uid)
        dependency = self.engine.research.active(task)
        with Store(self.home) as second:
            Engine(second, self.policy).research.control(root, "owner", "pause", "pause now", "new evidence")
        with self.assertRaisesRegex(ValueError, "所属课题刚被更新"):
            self.store.update(task, "system", "handoff", "test", dependency=dependency)
        self.assertEqual(self.store.get(uid), task)
        self.assertNotIn("handoff", [event["action"] for event in self.store.events(uid)])

    def test_delivery_requires_layers_and_matching_adversarial_reviewer(self):
        uid = self.checked()
        self.engine.review(uid, "outside", True, "independent challenge")
        with self.assertRaisesRegex(ValueError, "分层验证"):
            self.engine.decide(uid, "codex", "deliver", "valid")
        data = self.records()
        del data["layers"]["L4"]
        with self.assertRaisesRegex(ValueError, "L4"):
            self.engine.research.evidence(uid, "codex", data)
        with self.assertRaisesRegex(ValueError, "署名"):
            self.engine.research.evidence(uid, "codex", self.records())
        conjecture = dict(kind="conjecture", certainty="conjecture", layers={}, reading=data["reading"])
        self.engine.research.evidence(uid, "codex", conjecture)
        with self.assertRaisesRegex(ValueError, "猜想"):
            self.engine.decide(uid, "codex", "deliver", "valid")
        validated = self.records()
        validated["l3_reviewer"] = "outside"
        validated["revision_reason"] = "Replace the preview with fully validated evidence"
        self.engine.research.evidence(uid, "codex", validated)
        delivered = self.engine.decide(uid, "codex", "deliver", "valid")
        self.assertIn("result", delivered["knowledge"])

    def test_claimed_novelty_and_optional_formalization_need_records(self):
        uid = self.new()
        data = self.assessment()
        data["claims_novelty"] = data["important_math"] = True
        data["literature"]["gap_state"] = "open"
        for row in data["literature"]["records"]:
            row["status"] = "unchecked"
        with self.assertRaisesRegex(ValueError, "创新声明.*核查"):
            self.engine.plan(uid, "codex", "test", "goal", data)
        for row in data["literature"]["records"]:
            row["status"] = "no-match"
        with self.assertRaisesRegex(ValueError, "创新声明.*核查"):
            self.engine.plan(uid, "codex", "test", "goal", data)
        first = data["literature"]["records"][0]
        first.update(status="verified", location="section 2", overlap="same metric", preprint=False)
        self.engine.plan(uid, "codex", "test", "goal", data)
        run(self.engine)
        self.engine.review(uid, "demo-reviewer", True, "challenge")
        proof = self.records()
        proof["layers"]["L5"] = "original evidence from source and explicit comparison"
        with self.assertRaisesRegex(ValueError, "L6"):
            self.engine.research.evidence(uid, "codex", proof)
        proof["skipped"] = {"L6": "formalization unavailable with these measured inputs"}
        self.engine.research.evidence(uid, "codex", proof)

    def test_evidence_revision_requires_reason_and_preserves_prior_event(self):
        uid = self.checked()
        self.engine.review(uid, "outside", True, "independent challenge")
        first = self.records()
        first["l3_reviewer"] = "outside"
        with self.assertRaisesRegex(ValueError, "首次登记"):
            self.engine.research.evidence(uid, "codex", dict(first, revision_reason="not a revision"))
        self.engine.research.evidence(uid, "codex", first)
        revised = deepcopy(first)
        revised["reading"]["one_minute"] = "Revised after an independent measurement"
        with self.assertRaisesRegex(ValueError, "修正理由"):
            self.engine.research.evidence(uid, "codex", revised)
        revised["revision_reason"] = "Independent measurement changed the reported boundary"
        updated = self.engine.research.evidence(uid, "codex", revised)
        self.assertEqual(updated["research_evidence"]["revision_reason"], revised["revision_reason"])
        events = self.store.events(uid)
        self.assertEqual(events[-2]["detail"]["reading"]["one_minute"], first["reading"]["one_minute"])
        self.assertEqual(events[-1]["detail"]["revision_reason"], revised["revision_reason"])
        with self.assertRaisesRegex(ValueError, "同一份"):
            self.engine.research.evidence(uid, "codex", revised)

    def test_pi_cannot_sign_task_after_serving_as_reviewer(self):
        uid = self.checked()
        self.engine.review(uid, "outside", True, "independent challenge")
        self.engine.policy = replace(self.policy, leaders=("outside",))
        self.engine.research.policy = self.engine.policy
        data = self.records()
        data["l3_reviewer"] = "outside"
        with self.assertRaisesRegex(ValueError, "PI 不得签署"):
            self.engine.research.evidence(uid, "outside", data)
        with self.assertRaisesRegex(ValueError, "PI 不得签署"):
            self.engine.decide(uid, "outside", "deliver", "would self-review")
        self.assertEqual(self.store.get(uid)["stage"], "decision")

    def test_pi_cannot_sign_task_after_serving_as_executor(self):
        uid = self.new({"track": "research", "title": "manual task", "brief": "manual artifact", "tokens": 0, "attention": 0})
        self.engine.plan(uid, "codex", "test", "compare", self.assessment())
        self.engine.execute(self.store.get(uid))
        self.engine.submit(uid, "step-5", "actual result", "independent artifact")
        self.engine.verify(uid, "verifier", True, "independent measurement record")
        self.engine.review(uid, "outside", True, "independent challenge")
        self.engine.policy = replace(self.policy, leaders=("step-5",))
        self.engine.research.policy = self.engine.policy
        data = self.records()
        data["l3_reviewer"] = "outside"
        with self.assertRaisesRegex(ValueError, "PI 不得签署"):
            self.engine.research.evidence(uid, "step-5", data)
        with self.assertRaisesRegex(ValueError, "PI 不得签署"):
            self.engine.decide(uid, "step-5", "deliver", "would self-review")
        self.assertEqual(self.store.get(uid)["stage"], "decision")

    def test_passive_board_and_map_escaping_and_links(self):
        root = self.ready()
        followup = self.child(root)
        self.engine.research.knowledge(followup, "codex", "failure", "<script>diff</script>")
        self.engine.research.link(followup, "codex", "refutes", root, "same baseline")
        (self.home / "inbox" / "research-next.md").write_text("# candidate", encoding="utf-8")
        with redirect_stdout(StringIO()):
            self.assertEqual(main(["--home", str(self.home), "board"]), 0)
        self.assertEqual(self.store.get(root)["stage"], "ready")
        self.assertEqual(len(self.store.tasks()), 2)
        page = self.home / "reports" / "research-map.html"
        output = page.read_text(encoding="utf-8")
        self.assertIn("&lt;script&gt;diff", output)
        self.assertNotIn("<script>diff", output)
        self.assertIn(f"index.html#t{root}", output)
        self.assertTrue((self.home / "reports" / "research-week.html").is_file())

    def test_week_brief_scope_and_allocation_use_actual_receipts(self):
        uid = self.delivered()
        task = self.store.get(uid)
        other = self.ready(self.sample("bounty"))
        self.engine.feedback(uid, "tokens-r", "tokens", 500, "observed")
        self.engine.feedback(other, "tokens-b", "tokens", 500, "observed")
        report = dict(allocation(self.store.tasks(), self.store.receipts(), self.policy))
        research = next(row for row in report["业务"] if row[1] == "80%")
        self.assertEqual(research[-1], "50.0%")
        self.assertEqual(len(report["科研方向"]), 4)
        self.assertEqual(len(report["科研风险"]), 4)
        today = date(2025, 2, 10)
        delivered_at = datetime(2025, 2, 6, 12).astimezone().isoformat()
        _, _, selected = brief([task], {uid: delivered_at}, self.policy, "week", today=today)
        self.assertEqual([item["id"] for item in selected], [uid])
        _, _, selected = brief([task], {uid: delivered_at}, self.policy, "week", today=today + timedelta(days=7))
        self.assertEqual(selected, [])

    def test_cli_month_brief_includes_related_topics_and_next_steps(self):
        uid = self.delivered()
        self.round(uid, "2025-01-01", gain="A new boundary condition")
        today = date.today()
        window = (today.replace(day=1), today + timedelta(days=1))
        output = StringIO()
        with patch("idle_intelligence.research_views.period_window", return_value=window), redirect_stdout(output):
            self.assertEqual(main(["--home", str(self.home), "research", "brief", "--period", "month"]), 0)
        text = output.getvalue()
        self.assertIn("科研月报", text)
        self.assertIn("相关课题和下一步", text)
        self.assertIn(f"#{uid}", text)
        self.assertIn("check logs", text)
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["--home", str(self.home), "research", "brief"]), 0)
        self.assertNotIn("相关课题和下一步", output.getvalue())

    def test_batch_stop_option_and_policy_checks(self):
        first = self.ready()
        second = self.child(first)
        result = run(self.engine, until_task=first)
        self.assertEqual(result["processed"], [first])
        self.assertIn("指定任务", result["target_stop"])
        self.assertEqual(self.store.get(second)["stage"], "ready")
        self.assertEqual(run(self.engine)["processed"], [second])
        policy = Policy.load()
        self.assertEqual(policy.limits["workspace_mb"], 20 * 1024)
        self.assertEqual(policy.targets, {"research": 80, "insight": 10, "opensource": 5, "bounty": 5})
        self.assertIn("weak+optical+signal+detection", endpoint("research", 2))
        self.assertGreater(policy.score(self.store.get(first)), policy.score(dict(self.store.get(first), track="bounty")))
        default = (ROOT / "config" / "policy.toml").read_text(encoding="utf-8")
        for invalid in (default.replace("research = 80", "research = 79"), default.replace("20480", "20481")):
            path = self.base / "invalid.toml"
            path.write_text(invalid, encoding="utf-8")
            with self.assertRaises(ValueError):
                Policy.load(path)
