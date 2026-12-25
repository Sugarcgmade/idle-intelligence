import os
import sqlite3
import unittest
from contextlib import contextmanager
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from datetime import UTC, datetime
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from idle_intelligence.cli import batch
from idle_intelligence.engine import Engine
from idle_intelligence.metrics import coverage, metrics
from idle_intelligence.reports import highlighted
from idle_intelligence.scheduler import exclusive, headroom, ranked, run
from idle_intelligence.store import Store
from tests.support import Case


class Workflow(Case):
    def test_delivery_stop_baseline_is_read_after_batch_lock(self):
        entered = []

        @contextmanager
        def locked(_):
            entered.append(True)
            yield

        def deliveries():
            return 1 if entered else 0

        with (
            patch("idle_intelligence.scheduler.exclusive", side_effect=locked),
            patch.object(self.store, "delivery_count", side_effect=deliveries),
        ):
            report = run(self.engine, until_deliveries=1)
        self.assertNotIn("target_stop", report)

    def test_batch_controlled_stop_returns_zero_and_errors_return_one(self):
        report = dict(added=[], processed=[], deferred=[], errors=[], stop="时间已用完", stop_kind="controlled")
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(batch(report), 0)
            report["errors"] = ["bad input"]
            self.assertEqual(batch(report), 1)
        report = dict(added=[], processed=[], deferred=[], errors=[],
                      stop="工作区容量检查失败", stop_kind="error")
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(batch(report), 1)

    def test_pi_only(self):
        uid = self.new()
        for key in ("step-5", "neon", "helium", "other", "python"):
            with self.assertRaises(ValueError):
                self.engine.plan(uid, key, "why", "criterion")
        self.assertEqual(self.store.get(uid)["stage"], "new")
        self.assertEqual(run(self.engine)["processed"], [])

    def test_origin_metadata_rejects_control_characters(self):
        for origin in ("bad\x1bname", "bad\nname", "bad\tname"):
            with self.subTest(origin=origin):
                with self.assertRaisesRegex(ValueError, "控制字符"):
                    self.engine.add(self.sample(), origin)
        self.assertEqual(len(self.store.tasks()), 0)

    def test_independent_then_pi(self):
        uid = self.checked()
        for actor in ("python", "system", "Codex"):
            with self.assertRaises(ValueError):
                self.engine.review(uid, actor, True, "valid")
        for actor in ("codex", "step-5"):
            with self.assertRaises(ValueError):
                self.engine.decide(uid, actor, "deliver", "valid")
        self.engine.review(uid, "peer", True, "weak external validity")
        with self.assertRaises(ValueError):
            self.engine.decide(uid, "peer", "deliver", "ok")
        self.assertFalse(highlighted(self.store.get(uid), self.policy))
        self.research_evidence(uid, "peer")
        t = self.engine.decide(uid, "codex", "deliver", "within scope")
        self.assertTrue(highlighted(t, self.policy))
        self.assertFalse(highlighted(self.engine.mark_read(uid), self.policy))
        with self.assertRaises(ValueError):
            self.engine.decide(uid, "owner", "stop", "retry")

    def test_interruption_between_work_and_check(self):
        uid = self.ready()
        submitted = self.engine.execute(self.store.get(uid))
        with Store(self.home) as reopened:
            engine = Engine(reopened, self.policy)
            self.assertEqual(run(engine, tokens=0, minutes=0)["processed"], [uid])
            self.assertEqual(reopened.get(uid)["result"], submitted["result"])
            self.assertEqual(reopened.get(uid)["stage"], "review")
        self.assertEqual(sum(e["action"] == "submitted" for e in self.store.events(uid)), 1)

    def test_pause_repeated_resume(self):
        uid = self.ready()
        self.engine.pause(uid, True, "wait")
        self.assertEqual(run(self.engine)["processed"], [])
        self.assertEqual(self.engine.pause(uid, False, "go")["stage"], "ready")
        with self.assertRaises(ValueError):
            self.engine.pause(uid, False, "again")
        self.assertEqual(run(self.engine)["processed"], [uid])
        self.assertEqual(run(self.engine)["processed"], [])

    def test_failed_proof_blocks_delivery(self):
        raw = self.sample("insight")
        with patch("tracks.insight.check", return_value=(False, "failed proof")):
            uid = self.checked(raw)
        self.assertEqual(self.store.get(uid)["stage"], "decision")
        with self.assertRaises(ValueError):
            self.engine.decide(uid, "owner", "deliver", "invalid")
        self.assertEqual(self.engine.decide(uid, "codex", "stop", "failed proof")["stage"], "closed")

    def test_rescue_requires_new_work_and_fresh_proof(self):
        uid = self.checked()
        self.engine.review(uid, "outside", False, "weak baseline")
        with self.assertRaises(ValueError):
            self.engine.decide(uid, "codex", "deliver", "ignore")
        with self.assertRaises(ValueError):
            self.engine.decide(uid, "codex", "rescue", "again")
        task = self.engine.decide(uid, "codex", "rescue", "try", "strong baseline")
        self.assertIsNone(task["review"])
        self.assertIsNone(task["proof"])
        self.assertTrue(self.store.events(uid)[-1]["detail"]["previous"]["result"])
        self.engine.pause(uid, True, "rest")
        self.engine.pause(uid, False, "resume")
        run(self.engine)
        self.engine.submit(uid, "step-5", "answer", "work")
        self.engine.verify(uid, "checker", False, "independent measurements")
        with self.assertRaises(ValueError):
            self.engine.decide(uid, "codex", "rescue", "second", "more")
        self.engine.decide(uid, "codex", "stop", "negative result")
        self.assertEqual(self.store.get(uid)["rescues"], 1)

    def test_manual_work_separates_all_roles(self):
        uid = self.ready({"track": "research", "title": "custom"})
        run(self.engine)
        with self.assertRaises(ValueError):
            self.engine.submit(uid, "owner", "title", "answer")
        self.engine.submit(uid, "step-5", "title", "answer")
        self.assertEqual(run(self.engine)["processed"], [])
        for by, text in (("Step-5", "tests"), ("verifier", "answer")):
            with self.assertRaises(ValueError):
                self.engine.verify(uid, by, True, text)
        self.engine.verify(uid, "verifier", True, "tests")
        for by in ("step-5", "verifier", "owner"):
            with self.assertRaises(ValueError):
                self.engine.review(uid, by, True, "opinion")
        self.engine.review(uid, "neon", True, "counterargument")
        self.research_evidence(uid, "neon")
        self.assertEqual(self.engine.decide(uid, "codex", "deliver", "ok")["stage"], "delivered")

    def test_former_pi_cannot_take_independent_roles_after_policy_change(self):
        uid = self.ready({"track": "research", "title": "manual"})
        run(self.engine)
        changed = Engine(self.store, replace(self.policy, leaders=("owner",)))
        with self.assertRaisesRegex(ValueError, "独立角色"):
            changed.submit(uid, "codex", "summary", "artifact")
        self.engine.submit(uid, "step-5", "summary", "artifact")
        with self.assertRaisesRegex(ValueError, "独立角色"):
            changed.verify(uid, "codex", True, "independent evidence")
        self.engine.verify(uid, "verifier", True, "independent evidence")
        with self.assertRaisesRegex(ValueError, "独立角色"):
            changed.review(uid, "codex", True, "independent review")

    def test_all_historical_pi_roles_remain_excluded_after_rescue(self):
        uid = self.checked()
        self.engine.review(uid, "outside", False, "weak baseline")
        self.engine.decide(uid, "owner", "rescue", "try again", "stronger baseline")
        changed = Engine(self.store, replace(self.policy, leaders=("other",)))
        run(changed)
        for actor in ("codex", "owner"):
            with self.subTest(actor=actor):
                with self.assertRaisesRegex(ValueError, "独立角色"):
                    changed.submit(uid, actor, "summary", "artifact")

    def test_preparing_pi_remains_excluded_after_policy_change(self):
        uid = self.ready({"track": "research", "title": "manual"})
        owner = Engine(self.store, replace(self.policy, leaders=("owner",)))
        owner.prepare(uid, "owner", self.sample()["data"])
        changed = Engine(self.store, replace(self.policy, leaders=("other",)))
        run(changed)
        with self.assertRaisesRegex(ValueError, "独立角色"):
            changed.review(uid, "owner", True, "independent review")

    def test_wrong_artifact_digest(self):
        uid = self.checked()
        self.engine.review(uid, "peer", True, "valid")
        t = self.store.get(uid)
        t["result"]["body"] += " changed"
        self.store.update(t, "system", "tampered", "test")
        with self.assertRaises(ValueError):
            self.engine.decide(uid, "codex", "deliver", "no")

    def test_feedback_requires_real_delivery_and_unique_reference(self):
        one = self.checked()
        with self.assertRaises(ValueError):
            self.engine.feedback(one, "sale", "income", 9, "not yet")
        two = self.delivered(self.sample("bounty"))
        self.engine.feedback(two, "sale", "income", 1234, "receipt")
        count = len(self.store.events(two))
        with Store(self.home) as second, self.assertRaises(ValueError):
            Engine(second, self.policy).feedback(two, "Sale", "income", 888, "duplicate")
        self.assertEqual(len(self.store.events(two)), count)
        self.engine.feedback(two, "hours", "minutes", 30, "review")
        self.engine.feedback(two, "tokens", "tokens", 5000, "worker")
        m = metrics(self.store.tasks(), self.store.receipts())
        self.assertEqual((m["实际到账"], m["交付 / 人时"], m["交付 / 万 Token"]), ("¥12.34", "2", "2"))

    def test_outcome_and_knowledge_counts(self):
        a = self.delivered(self.sample("opensource"))
        b = self.delivered()
        c = self.new(self.sample("insight"))
        for uid, kind in [(a, "accepted"), (b, "replicated"), (a, "overrated")]:
            self.engine.feedback(uid, kind, kind, 0, "new evidence")
        with self.assertRaisesRegex(ValueError, "相反反馈"):
            self.engine.feedback(a, "declined", "declined", 0, "conflict")
        with self.assertRaisesRegex(ValueError, "相反反馈"):
            self.engine.feedback(b, "refuted", "refuted", 0, "conflict")
        self.engine.reuse(c, b, "codex", "reused")
        with self.assertRaises(ValueError):
            self.engine.reuse(c, b, "codex", "duplicate")
        with self.assertRaises(ValueError):
            self.engine.feedback(b, "different", "accepted", 0, "wrong track")
        m = metrics(self.store.tasks(), self.store.receipts())
        self.assertEqual(m["开源采纳 / 已反馈"], "1/1")
        self.assertEqual(m["研究复核成功 / 已反馈"], "1/1")
        self.assertEqual((m["高估案例"], m["知识复用"]), (1, 1))

    def test_metrics_reports_legacy_conflicting_outcomes(self):
        uid = self.delivered(self.sample("opensource"))
        self.store.db.execute(
            "INSERT INTO receipt VALUES (?,?,?,?,?)", ("accepted-old", uid, "accepted", 0, "old")
        )
        self.store.db.execute(
            "INSERT INTO receipt VALUES (?,?,?,?,?)", ("declined-old", uid, "declined", 0, "old")
        )
        self.store.db.commit()
        self.assertEqual(
            metrics(self.store.tasks(), self.store.receipts())["开源采纳 / 已反馈"], "反馈冲突"
        )

    def test_coverage_shows_feedback_and_usage_denominators(self):
        delivered = []
        for index in range(5):
            raw = self.sample("opensource")
            raw["title"] = f"OpenSource {index}"
            delivered.append(self.delivered(raw))
        self.engine.feedback(delivered[0], "accepted", "accepted", 0, "accepted")
        self.engine.feedback(delivered[0], "minutes", "minutes", 30, "observed")
        report = coverage(self.store.tasks(), self.store.receipts())
        self.assertEqual(report["开源结果反馈登记"], "1/5（20%）")
        self.assertEqual(report["交付分钟登记覆盖"], "1/5（20%）")
        self.assertEqual(report["交付 Token 登记覆盖"], "0/5（0%）")
        self.assertIn("已交付 5", report["阶段分布"])

    def test_efficiency_excludes_effort_from_non_delivered_tasks(self):
        delivered = self.delivered()
        closed = self.new(self.sample("insight"))
        active = self.new({"track": "bounty", "title": "still active"})
        self.engine.decide(closed, "codex", "stop", "not viable")
        self.engine.feedback(delivered, "delivered-time", "minutes", 30, "observed")
        self.engine.feedback(closed, "closed-time", "minutes", 90, "observed")
        self.engine.feedback(active, "active-time", "minutes", 120, "observed")
        self.assertEqual(metrics(self.store.tasks(), self.store.receipts())["交付 / 人时"], "2")

    def test_artifacts_enforce_byte_limits_and_preserve_whitespace(self):
        self.engine.policy = replace(self.policy, limits=dict(self.policy.limits, max_input_kb=1))
        uid = self.ready({"track": "research", "title": "manual artifact"})
        run(self.engine)
        body = "  indented code\n\n"
        self.assertEqual(self.engine.submit(uid, "step-5", "summary", body)["result"]["body"], body)
        with self.assertRaisesRegex(ValueError, "超出"):
            self.engine.verify(uid, "verifier", True, "中" * 1024)

        ascii_uid = self.ready({"track": "research", "title": "ascii boundary"})
        run(self.engine)
        self.assertEqual(
            self.engine.submit(ascii_uid, "step-5", "summary", "a" * 1024)["result"]["body"],
            "a" * 1024,
        )
        chinese_uid = self.ready({"track": "research", "title": "Chinese boundary"})
        run(self.engine)
        with self.assertRaisesRegex(ValueError, "超出"):
            self.engine.submit(chinese_uid, "step-5", "summary", "中" * 1024)

    def test_concurrent_revision_rollback_includes_receipt(self):
        uid = self.delivered()
        stale = self.store.get(uid)
        self.engine.note(uid, "owner", "concurrent")
        with self.assertRaisesRegex(ValueError, "更新"):
            self.store.update(stale, "owner", "feedback", "test", receipt=("r1", "income", 300))
        self.assertEqual(self.store.receipts(), [])
        self.assertEqual(self.store.events(uid)[-1]["note"], "concurrent")

    def test_event_failure_rolls_back_receipt_and_task_update(self):
        uid = self.delivered()
        before = self.store.get(uid)
        events = self.store.events(uid)
        with patch.object(self.store, "_record", side_effect=OSError("event failed")):
            with self.assertRaisesRegex(OSError, "event failed"):
                self.engine.feedback(uid, "sale", "income", 100, "receipt")
        self.assertEqual(self.store.receipts(), [])
        self.assertEqual(self.store.get(uid), before)
        self.assertEqual(self.store.events(uid), events)

    def test_backup_matches_committed_state(self):
        uid = self.delivered()
        path = self.store.backup()
        self.engine.mark_read(uid)
        db = sqlite3.connect(path)
        self.addCleanup(db.close)
        self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(
            db.execute("SELECT revision FROM task").fetchone()[0], self.store.get(uid)["rev"] - 1
        )

    def test_backup_names_do_not_collide_at_the_same_timestamp(self):
        fixed = datetime(2020, 1, 1, tzinfo=UTC)
        with patch("idle_intelligence.store.datetime") as clock:
            clock.now.return_value = fixed
            first = self.store.backup()
            second = self.store.backup()
        self.assertNotEqual(first, second)
        self.assertTrue(first.is_file())
        self.assertTrue(second.is_file())

    def test_failed_backup_leaves_no_partial_file(self):
        with patch("idle_intelligence.store.sqlite3.connect", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(OSError, "disk full"):
                self.store.backup()
        self.assertEqual(list((self.home / "backups").iterdir()), [])

    def test_backup_does_not_publish_final_name_before_validation(self):
        observed = []

        def fail_connect(path):
            observed.extend((self.home / "backups").iterdir())
            raise OSError("disk full")

        with patch("idle_intelligence.store.sqlite3.connect", side_effect=fail_connect):
            with self.assertRaisesRegex(OSError, "disk full"):
                self.store.backup()
        self.assertTrue(observed)
        self.assertFalse(any(path.name.startswith("state-") for path in observed))
        self.assertEqual(list((self.home / "backups").iterdir()), [])

    def test_interrupted_backup_leaves_no_partial_file(self):
        with patch("idle_intelligence.store.sqlite3.connect", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.store.backup()
        self.assertEqual(list((self.home / "backups").iterdir()), [])

    def test_failed_integrity_check_leaves_no_backup(self):
        class FailedIntegrityConnection(sqlite3.Connection):
            def execute(self, sql, *args, **kwargs):
                if sql == "PRAGMA integrity_check":
                    return type("Result", (), {"fetchone": lambda self: ("bad",)})()
                return super().execute(sql, *args, **kwargs)

        real_connect = sqlite3.connect

        def connect(path, *args, **kwargs):
            return real_connect(path, *args, factory=FailedIntegrityConnection, **kwargs)

        with patch("idle_intelligence.store.sqlite3.connect", side_effect=connect):
            with self.assertRaisesRegex(ValueError, "完整性检查失败"):
                self.store.backup()
        self.assertEqual(list((self.home / "backups").iterdir()), [])

    def test_explicit_lock_rejects_second_batch(self):
        with exclusive(self.home), self.assertRaisesRegex(ValueError, "已有批次"):
            run(self.engine)
        self.assertFalse(run(self.engine)["errors"])

    def test_batch_bounds_priority_and_disabled_directions(self):
        low = self.ready(dict(self.sample("insight"), value=1))
        high = self.ready(dict(self.sample(), value=5, chance=1))
        custom = self.ready({"track": "bounty", "title": "manual"})
        self.assertEqual(ranked(self.store.tasks(), self.policy)[0]["id"], high)
        with self.assertRaises(ValueError):
            run(self.engine, limit=5)
        self.assertEqual(run(self.engine, limit=1)["processed"], [high])
        report = run(self.engine, tokens=0, minutes=0)
        self.assertCountEqual(report["deferred"], [low, custom])
        policy = replace(self.policy, enabled=("insight",))
        report = run(Engine(self.store, policy))
        self.assertEqual(report["processed"], [low])
        self.assertEqual(report["deferred"], [custom])

    def test_batch_budget_is_cumulative_across_tasks(self):
        first = self.ready(dict(self.sample(), title="first", tokens=5000, attention=5))
        second = self.ready(dict(self.sample(), title="second", tokens=8000, attention=10))
        report = run(self.engine, tokens=6000, minutes=6)
        self.assertEqual(report["processed"], [first])
        self.assertEqual(report["deferred"], [second])

    def test_no_work_on_low_disk_or_timeout(self):
        self.ready()
        with patch("idle_intelligence.scheduler.headroom", return_value="low disk"):
            report = run(self.engine)
            self.assertEqual(report["stop"], "low disk")
            self.assertEqual(report["stop_kind"], "error")
        with patch("idle_intelligence.scheduler.time.monotonic", side_effect=[0, 1900]):
            report = run(self.engine)
            self.assertIn("时间", report["stop"])
            self.assertEqual(report["stop_kind"], "controlled")
        self.assertEqual(self.store.tasks()[0]["stage"], "ready")

    def test_timeout_is_detected_after_slow_headroom(self):
        self.ready()
        self.engine.policy = replace(self.policy, limits=dict(self.policy.limits, seconds=1))
        clock = [0.0]

        def slow_headroom(*_):
            clock[0] = 2.0
            return None

        with (
            patch("idle_intelligence.scheduler.headroom", side_effect=slow_headroom),
            patch("idle_intelligence.scheduler.time.monotonic", side_effect=lambda: clock[0]),
        ):
            report = run(self.engine)
        self.assertIn("时间", report["stop"])

    def test_timeout_is_detected_after_last_inbox_file(self):
        self.engine.policy = replace(self.policy, limits=dict(self.policy.limits, seconds=1))
        (self.home / "inbox" / "research-note.md").write_text("# note\n", encoding="utf-8")
        clock = [0.0]
        from idle_intelligence.scheduler import parse

        real_parse = parse

        def slow_parse(*args, **kwargs):
            result = real_parse(*args, **kwargs)
            clock[0] = 2.0
            return result

        with (
            patch("idle_intelligence.scheduler.parse", side_effect=slow_parse),
            patch("idle_intelligence.scheduler.time.monotonic", side_effect=lambda: clock[0]),
        ):
            report = run(self.engine)
        self.assertIn("时间", report["stop"])
        self.assertEqual(report["processed"], [])

    def test_run_tolerates_inbox_removed_after_startup(self):
        uid = self.ready()
        real_iterdir = Path.iterdir

        def iterdir(path):
            if path == self.home / "inbox":
                raise FileNotFoundError
            return real_iterdir(path)

        with patch.object(Path, "iterdir", iterdir):
            report = run(self.engine)
        self.assertEqual(report["processed"], [uid])

    def test_headroom_tolerates_directories_disappearing_during_scan(self):
        def walk(_, **kwargs):
            yield str(self.home), ["gone"], []

        with (
            patch("idle_intelligence.scheduler.os.walk", side_effect=walk),
            patch("idle_intelligence.scheduler.linked", side_effect=FileNotFoundError),
        ):
            self.assertIsNone(headroom(self.home, self.policy.limits))

    def test_headroom_reports_permission_errors_as_stop_reason(self):
        self.ready()
        with patch("idle_intelligence.scheduler.os.lstat", side_effect=PermissionError("denied")):
            reason = headroom(self.home, self.policy.limits)
        with patch("idle_intelligence.scheduler.headroom", return_value=reason):
            report = run(self.engine)
        self.assertIn("容量检查失败", reason)
        self.assertEqual(report["stop"], reason)
        self.assertEqual(self.store.get(1)["stage"], "ready")

    @unittest.skipUnless(os.name == "nt", "Windows 锁错误测试")
    def test_lock_io_error_is_not_reported_as_concurrency(self):
        with patch("msvcrt.locking", side_effect=OSError("lock I/O failure")):
            with self.assertRaisesRegex(OSError, "lock I/O failure"):
                with exclusive(self.home):
                    self.fail("锁 I/O 故障不应进入临界区")

    def test_empty_batch_checks_resources_once_regardless_of_backlog(self):
        for i in range(25):
            self.new({"track": "insight", "title": f"candidate {i}"})
        self.ready()
        with patch("idle_intelligence.scheduler.headroom", return_value=None) as probe:
            report = run(self.engine, minutes=0)
        self.assertEqual(report["processed"], [])
        probe.assert_called_once()

    def test_low_memory_preserves_checkpoint(self):
        self.engine.policy = replace(
            self.policy,
            limits=dict(self.policy.limits, min_available_memory_mb=1024),
        )
        uid = self.ready()
        with patch("idle_intelligence.scheduler.available_memory_mb", return_value=32):
            self.assertIn("可用内存", run(self.engine)["stop"])
        self.assertEqual(self.store.get(uid)["stage"], "ready")
        with patch("idle_intelligence.scheduler.available_memory_mb", return_value=4096):
            self.assertEqual(run(self.engine)["processed"], [uid])
