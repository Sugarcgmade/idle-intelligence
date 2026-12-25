"""Regression tests from the first non-demo queue run."""

import re
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from idle_intelligence.cli import dispatch, main
from idle_intelligence.discovery import candidates
from idle_intelligence.engine import Engine
from idle_intelligence.gitops import git, snapshot
from idle_intelligence.inputs import parse
from idle_intelligence.metrics import metrics
from idle_intelligence.policy import ROOT, digest
from idle_intelligence.reports import dashboard, documents, export
from idle_intelligence.rounds import archive_round, latest_round, read_round, round_key
from idle_intelligence.scheduler import run
from idle_intelligence.store import Store
from tests.support import Case
from tracks import bounty, insight, research


class RealRound(Case):
    def test_export_uses_one_database_snapshot(self):
        uid = self.new()
        self.store.db.execute("PRAGMA journal_mode=WAL")
        before = self.store.get(uid)
        real_tasks = Store.tasks
        with Store(self.home) as writer:
            engine = Engine(writer, self.policy)

            def tasks_then_note(store):
                tasks = real_tasks(store)
                engine.note(uid, "owner", "new-note")
                return tasks

            with patch.object(Store, "tasks", tasks_then_note):
                path = export(self.store, self.policy)
        document = (path.parent / "task-0001.md").read_text(encoding="utf-8")
        self.assertIn(f"版本 {before['rev']}", document)
        self.assertNotIn("new-note", document)
        self.assertEqual(self.store.events(uid)[-1]["note"], "new-note")

    def test_unknown_usage_does_not_become_zero_or_raise_unit_yield(self):
        a = self.delivered()
        b = self.delivered(self.sample("insight"))

        def current():
            return metrics(self.store.tasks(), self.store.receipts())

        self.assertEqual(current()["已记 Token"], "未记录")
        self.assertEqual(current()["交付 / 人时"], "未记录")
        self.engine.feedback(a, "first", "minutes", 30, "observed")
        self.assertEqual(current()["交付 / 人时"], "已记 1/2 项")
        self.engine.feedback(b, "second", "minutes", 10, "observed")
        self.assertEqual(current()["交付 / 人时"], "3")
        for uid in (a, b):
            self.engine.feedback(uid, f"local-{uid}", "tokens", 0, "confirmed zero")
        self.assertEqual(current()["已记 Token"], 0)
        self.assertEqual(current()["交付 / 万 Token"], "分母为零")

    def test_board_shows_latest_notes_escaped(self):
        uid = self.delivered()
        for text in ("outdated-note", "second-note", "<p>new-note</p>"):
            self.engine.note(uid, "codex", text)
        page = export(self.store, self.policy).read_text(encoding="utf-8")
        self.assertIn("outdated-note", page)
        visible = re.sub(r' data-search="[^"]*"', "", page)
        self.assertNotIn("outdated-note", visible)
        self.assertIn("second-note", visible)
        self.assertIn("&lt;p&gt;new-note&lt;/p&gt;", visible)
        self.assertNotIn("<p>new-note</p>", visible)

    def test_prepare_keeps_plan_budget_and_evidence(self):
        source = "https://example.org/q"
        uid = self.ready({"track": "research", "title": "Question", "source": source, "attention": 7})
        before = self.store.get(uid)
        data = self.sample()["data"]
        with self.assertRaises(ValueError):
            self.engine.prepare(uid, "step-5", data)
        with self.assertRaises(ValueError):
            self.engine.prepare(uid, "codex", self.sample("insight")["data"])
        self.assertEqual(self.store.get(uid), before)
        result = self.engine.prepare(uid, "codex", data)
        self.assertEqual(result["plan"], before["plan"])
        self.assertEqual((result["source"], result["attention"], result["tokens"]), (source, 7, 0))
        self.assertEqual(self.store.events(uid)[-1]["detail"]["digest"], digest(data))
        with self.assertRaises(ValueError):
            self.engine.prepare(uid, "codex", data)
        self.assertEqual(run(self.engine, minutes=6)["processed"], [])
        self.assertEqual(run(self.engine, tokens=0)["processed"], [uid])
        self.assertEqual(self.store.get(uid)["stage"], "review")
        with self.assertRaises(ValueError):
            self.engine.prepare(uid, "codex", data)

    def test_prepare_is_only_for_newly_approved_questions(self):
        uid = self.new({"track": "research", "title": "No plan"})
        with self.assertRaises(ValueError):
            self.engine.prepare(uid, "owner", self.sample()["data"])
        self.engine.plan(uid, "owner", "value", "goal", self.assessment())
        run(self.engine)
        with self.assertRaises(ValueError):
            self.engine.prepare(uid, "codex", self.sample()["data"])
        structured = self.ready()
        with self.assertRaises(ValueError):
            self.engine.prepare(structured, "codex", self.sample()["data"])

    def test_preview_writes_no_items_or_reports(self):
        args = SimpleNamespace(cmd="collect", preview=True, track="bounty", count=1)
        item = {"track": "bounty", "title": "Review first", "source": "https://github.com/a/b/issues/1"}
        buf = StringIO()
        with patch("idle_intelligence.cli.candidates", return_value=[item]), redirect_stdout(buf):
            self.assertEqual(dispatch(args, self.engine), 0)
        self.assertIn(item["source"], buf.getvalue())
        self.assertFalse(self.store.tasks())
        self.assertFalse(list((self.home / "reports").iterdir()))
        absent = self.base / "unused"
        with patch("idle_intelligence.cli.candidates", return_value=[item]), redirect_stdout(buf):
            self.assertEqual(main(["--home", str(absent), "collect", "bounty", "--preview"]), 0)
        self.assertFalse(absent.exists())

    def test_collect_all_continues_after_one_source_fails(self):
        args = SimpleNamespace(cmd="collect", preview=True, track="all", count=1)
        calls = []

        def candidates(track, count, **settings):
            calls.append(track)
            if track == "bounty":
                raise ValueError("公开源 JSON 嵌套过深")
            return [{"track": track, "title": "Review first", "source": "https://example.test/1"}]

        errors = StringIO()
        with (
            patch("idle_intelligence.cli.candidates", side_effect=candidates),
            redirect_stdout(StringIO()),
            redirect_stderr(errors),
        ):
            self.assertEqual(dispatch(args, self.engine), 1)
        self.assertEqual(calls, list(self.policy.enabled))
        self.assertIn("嵌套过深", errors.getvalue())

    def test_collect_validates_count_once_before_sources(self):
        absent = self.base / "unused"
        errors = StringIO()
        with (
            patch("idle_intelligence.cli.candidates") as caller,
            redirect_stderr(errors),
        ):
            self.assertEqual(
                main(["--home", str(absent), "collect", "all", "--count", "0", "--preview"]), 1
            )
        caller.assert_not_called()
        self.assertEqual(errors.getvalue().count("候选数"), 1)
        self.assertFalse(absent.exists())

    def test_collect_non_preview_writes_candidates_and_report(self):
        item = {
            "track": "bounty",
            "title": "Review first",
            "source": "https://github.com/a/b/issues/1",
            "brief": "Check terms",
        }
        with (
            patch("idle_intelligence.cli.candidates", return_value=[item]),
            redirect_stdout(StringIO()),
        ):
            self.assertEqual(main(["--home", str(self.home), "collect", "bounty", "--count", "1"]), 0)
        self.assertEqual(self.store.get(1)["track"], "bounty")
        self.assertTrue((self.home / "reports" / "index.html").is_file())

    def test_insight_check_preserves_all_three_claims(self):
        data = self.sample("insight")["data"]
        draft = insight.work(data)
        self.assertTrue(insight.check(data, draft)[0])
        for key in ("observation", "mechanism", "boundary"):
            broken = dict(draft, brief=draft["brief"].replace(data[key], "changed"))
            self.assertFalse(insight.check(data, broken)[0])
        self.assertFalse(insight.check(data, dict(draft, body=draft["body"].replace(data["common"], "")))[0])

    def round_dir(self, name):
        folder = self.home / "rounds" / name
        folder.mkdir(parents=True)
        for file in ("index.html", "readme.md", "agent.md", "research-input.json"):
            (folder / file).write_bytes("本地材料\r\n".encode())
        return folder

    def test_latest_reviewed_page_respects_date_suffix_and_demo(self):
        self.assertIsNone(latest_round(self.home))
        for name in ("2026-02-28", "2026-02-28-09", "2026-02-28-10", "2026-02-30", "unrelated"):
            self.round_dir(name)
        self.round_dir("2026-03-01").joinpath("agent.md").unlink()
        page = export(self.store, self.policy).read_text(encoding="utf-8")
        self.assertIn('href="../rounds/2026-02-28-10/index.html"', page)
        self.assertNotIn("rounds/", export(self.store, self.policy, demo=True).read_text(encoding="utf-8"))
        self.assertNotIn("rounds/", dashboard([], self.policy, [], round_name='x" onclick="x'))
        for bad in ("../2026-01-01", "2026-01-01-01", "2026-02-29", "2026-03-01/.."):
            self.assertIsNone(round_key(bad))

    def test_round_snapshot_is_private_replayable_and_immutable(self):
        name = "2026-02-01"
        folder = self.round_dir(name)
        self.new()
        docs = documents(self.store, self.store.tasks())
        first = snapshot(self.store, docs)
        history = self.home / "history"
        self.assertFalse((history / "rounds").exists())
        second = snapshot(self.store, docs, round_name=name)
        self.assertNotEqual(first, second)
        self.assertEqual(snapshot(self.store, docs, round_name=name), second)
        self.assertEqual(git(history, "remote"), "")
        path = "rounds/" + name + "/research-input.json"
        self.assertEqual(git(history, "show", "HEAD:" + path), "本地材料\r\n")
        (folder / "research-input.json").write_text("edit", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "有变化"):
            snapshot(self.store, docs, round_name=name)
        self.assertEqual(git(history, "status", "--porcelain"), "")
        self.assertEqual((history / path).read_bytes(), "本地材料\r\n".encode())

    def test_round_snapshot_rejects_synchronized_source_and_history_edits(self):
        name = "2026-02-01"
        folder = self.round_dir(name)
        self.new()
        docs = documents(self.store, self.store.tasks())
        snapshot(self.store, docs, round_name=name)
        history = self.home / "history"
        head = git(history, "rev-parse", "HEAD").strip()
        source = folder / "research-input.json"
        copied = history / "rounds" / name / "research-input.json"
        source.write_text("v2", encoding="utf-8")
        copied.write_text("v2", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "已归档"):
            snapshot(self.store, docs, round_name=name)
        self.assertEqual(git(history, "rev-parse", "HEAD").strip(), head)
        self.assertEqual(
            git(history, "show", f"HEAD:rounds/{name}/research-input.json"), "本地材料\r\n"
        )

    def test_interrupted_round_archive_leaves_no_partial_history(self):
        name = "2026-02-01"
        self.round_dir(name)
        history = self.base / "history"
        real_open = Path.open

        def fail_material_write(path, mode="r", *args, **kwargs):
            if mode == "xb" and path.name == "research-input.json":
                raise OSError("disk full")
            return real_open(path, mode, *args, **kwargs)

        with patch("pathlib.Path.open", fail_material_write):
            with self.assertRaisesRegex(OSError, "disk full"):
                archive_round(history, self.home, name, 200)
        self.assertFalse((history / "rounds" / name).exists())
        self.assertEqual(list((history / "rounds").iterdir()), [])

    def test_round_refuses_unrelated_files_links_and_invalid_text(self):
        name = "2026-02-01"
        folder = self.round_dir(name)
        for filename, value in (
            (".env", b"private"),
            ("research-test.csv", b"\x00"),
            ("agent.py", b"script"),
            ("research-x.txt", b"\xff"),
            ("insight-long.txt", b"!" * 201),
        ):
            path = folder / filename
            path.write_bytes(value)
            with self.assertRaises(ValueError):
                read_round(self.home, name, 200)
            path.unlink()
        with self.assertRaises(ValueError):
            read_round(self.home, "../rounds/" + name, 200)
        for target in (folder.parent, folder, folder / "index.html"):
            with patch("idle_intelligence.rounds.linked", side_effect=lambda p, t=target: p == t):
                self.assertIsNone(latest_round(self.home))
                with self.assertRaises(ValueError):
                    read_round(self.home, name, 200)
        (folder / "research-test.csv").mkdir()
        with self.assertRaises(ValueError):
            read_round(self.home, name, 200)

    def test_skip_synthetic_bounties_and_previously_curated_sources(self):
        url = "https://github.com/a/b/issues/1"
        items = [
            {"title": t, "state": "open", "html_url": url}
            for t in ["[TEST BOUNTY] pretend", "[demo bounty] title", "Demo parser regression"]
        ]
        result = candidates("bounty", 3, lambda _: {"items": items})
        self.assertEqual([x["title"] for x in result], ["Demo parser regression"])
        first = self.new(dict(result[0], title="Curated title"))
        self.assertEqual(self.engine.add(result[0], "公开发现"), (first, False))

    def test_missing_probability_and_currency_are_never_converted(self):
        raw = parse(ROOT / "tracks/bounty/screen.json", self.policy)
        data = raw["data"]
        for label in ("conflict", "documented", "unverified"):
            task = dict(data, status=label, currency="EUR")
            bounty.validate(task)
            output = bounty.work(task)
            self.assertIn("EUR 50", output["summary"])
            self.assertNotIn("balance", output)
            self.assertEqual("暂缓" in output["summary"], label != "documented")
            self.assertTrue(bounty.check(task, output)[0])
            self.assertFalse(bounty.check(task, dict(output, body="no sources"))[0])
        for change in (
            {"refs": ["http://example.org", "https://example.org"]},
            {"refs": ["https://example.org", "https://example.org/"]},
            {"currency": "¥"},
            {"as_of": "tomorrow"},
            {"status": "confirmed"},
            {"probability": 1},
            {"refs": ["https://example.org/a\nb", "https://example.org/c"]},
            {"refs": ["https://example.org/a\tb", "https://example.org/c"]},
            {"refs": ["https://example.org:bad/a", "https://example.org/c"]},
            {"refs": [" https://example.org/a", "https://example.org/c"]},
            {"refs": ["https://user@example.org/a", "https://example.org/c"]},
        ):
            with self.assertRaises(ValueError):
                bounty.validate(dict(data, **change))
        self.assertEqual(self.store.get(self.checked(raw))["stage"], "review")
        self.assertEqual(self.store.receipts(), [])

    def test_bounty_accepts_valid_explicit_ports_and_ipv6_sources(self):
        data = parse(ROOT / "tracks/bounty/screen.json", self.policy)["data"]
        for ref in ("https://example.org:443/a?x=1#frag", "https://[::1]:443/a"):
            task = dict(data, refs=[ref, "https://example.org/other"])
            bounty.validate(task)
            result = bounty.work(task)
            self.assertTrue(bounty.check(task, result)[0])

    def test_descriptive_pairing_preserves_sample_ids_and_withholds_inference(self):
        data = dict(
            self.sample()["data"],
            independent=False,
            baseline=[1, 0],
            candidate=[1, 1],
            higher_is_better=True,
            sample_ids=["frame1", "frame2"],
        )
        research.validate(data)
        for ids in (["x", "x"], ["x"], ["x", " x"]):
            with self.assertRaises(ValueError):
                research.validate(dict(data, sample_ids=ids))
        for value in ("false", 1):
            with self.assertRaises(ValueError):
                research.validate(dict(data, independent=value))
        for _ in range(2):
            output = research.work(data)
            self.assertIsNone(output["p"])
            self.assertNotIn("p =", output["body"])
            self.assertIn("frame2 +1", output["body"])
            self.assertTrue(research.check(data, output)[0])
            self.assertFalse(research.check(data, dict(output, p=1))[0])
            data.pop("independent", None)
        self.assertEqual(research.work(dict(data, independent=True))["p"], 1)
