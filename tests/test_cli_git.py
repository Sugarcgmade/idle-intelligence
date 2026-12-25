import base64
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

from idle_intelligence import __version__, gitops
from idle_intelligence.cli import amount, dispatch, main, panel, print_task, printable, terminal_text
from idle_intelligence.demo import demo
from idle_intelligence.gitops import git, head_blob, history_log, scan, scan_title, snapshot
from idle_intelligence.policy import ROOT, Policy
from idle_intelligence.reports import dashboard, detail, documents, export, markdown
from idle_intelligence.store import Store
from tests.support import Case, RESEARCH_EXAMPLES


class Integration(Case):
    def research_plan(self, *args):
        return self.cli("plan", *args, "--assessment", str(RESEARCH_EXAMPLES / "assessment-example.json"))

    def cli(self, *args, home=None, expected=0):
        proc = subprocess.run(
            [sys.executable, str(ROOT / "idle.py"), "--home", str(home or self.home), *args],
            capture_output=True,
            cwd=self.base,
            encoding="utf-8",
            timeout=20,
        )
        self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        return proc.stdout + proc.stderr

    def test_cli_real_paths_encoding_and_flow(self):
        self.assertIn("待立项", self.cli("import", str(ROOT / "tracks/bounty/example.json")))
        self.cli("plan", "1", "--by", "codex", "--why", "中文", "--criterion", "保本")
        self.cli("run")
        self.assertIn("¥20.00", self.cli("show", "1"))
        self.assertIn("PI", self.cli("decide", "1", "deliver", "--by", "neon", "--note", "bad", expected=1))
        self.cli("review", "1", "pass", "--by", "peer", "--note", "谨慎")
        self.cli("decide", "1", "deliver", "--by", "codex", "--note", "边界明确")
        self.assertIn("¥20.00", self.cli("inbox"))
        self.assertIn("¥0.00", self.cli("stats"))
        self.cli("feedback", "1", "income", "--ref", "demo", "--amount", "0.29", "--note", "test")
        self.assertIn("¥0.29", self.cli("stats"))
        self.assertIn(
            "已登记",
            self.cli(
                "feedback", "1", "income", "--ref", "demo", "--amount", "0.29", "--note", "test", expected=1
            ),
        )
        self.assertIn("谨慎", self.cli("show", "1", "--json"))
        self.assertEqual(json.loads(self.cli("show", "1", "--json"))["task"]["stage"], "delivered")
        self.cli("read", "1")
        self.assertNotIn("¥20.00", self.cli("inbox"))
        self.assertTrue((self.home / "reports/task-0001.md").exists())

    def test_cli_operational_commands(self):
        self.assertIn("Python", self.cli("doctor"))
        self.assertIn("暂无待办", self.cli("next"))
        self.assertIn(__version__, self.cli("--version"))
        self.cli("add", "insight", "smoke task")
        self.assertIn("smoke task", self.cli("list"))
        self.assertIn("smoke task", self.cli("next"))
        self.cli("plan", "1", "--by", "codex", "--why", "test", "--criterion", "measure")
        self.cli("pause", "1", "--reason", "wait")
        self.assertIn("已暂停", self.cli("show", "1"))
        self.cli("resume", "1", "--reason", "continue")
        self.assertIn("处理 1 项", self.cli("run"))
        self.cli("board")
        self.assertIn("备份已校验", self.cli("backup"))
        self.assertIn("本地报告版本", self.cli("snapshot"))
        self.assertIn("Save local task reports", self.cli("history"))
        self.assertIn("开源结果反馈登记", self.cli("stats", "--coverage"))
        self.assertIn("未找到任务", self.cli("show", "999", expected=1))
        invalid = self.base / "invalid.json"
        invalid.write_bytes(b"\xff")
        self.assertIn("未完成", self.cli("import", str(invalid), expected=1))

    def test_cli_wires_note_prepare_assist_and_scan(self):
        self.cli("add", "research", "manual")
        self.cli("note", "1", "progress", "--by", "owner")
        self.research_plan("1", "--by", "codex", "--why", "test", "--criterion", "measurement")
        data = self.base / "data.json"
        data.write_text(json.dumps(self.sample()["data"]), encoding="utf-8")
        self.cli("prepare", "1", str(data), "--by", "codex")
        self.assertIn("不能覆盖", self.cli("prepare", "1", str(data), "--by", "codex", expected=1))
        self.cli("run")
        self.assertIn("仅预览", self.cli("assist", "1"))
        self.assertIn("默认禁用", self.cli("assist", "1", "--send", expected=1))

        repo = self.base / "scan-repo"
        repo.mkdir()
        git(repo, "init", "-q", "-b", "main")
        (repo / "README.md").write_text("[guide](guide.md)\n", encoding="utf-8")
        git(repo, "add", "--", "README.md")
        git(repo, "commit", "-qm", "Add example")
        self.cli("scan", str(repo))
        self.assertEqual(self.store.get(2)["track"], "opensource")

    def test_doctor_reports_foreign_key_violations(self):
        self.store.db.execute("PRAGMA foreign_keys=OFF")
        self.store.db.execute(
            "INSERT INTO receipt VALUES (?,?,?,?,?)", ("orphan", 999, "income", 100, "bad")
        )
        self.store.db.commit()
        self.store.db.execute("PRAGMA foreign_keys=ON")
        output = self.cli("doctor", expected=1)
        self.assertIn("外键", output)
        self.assertIn("异常", output)

    def test_backup_restores_into_a_clean_workspace(self):
        uid = self.delivered()
        self.engine.feedback(uid, "sale", "income", 1234, "received")
        self.engine.mark_read(uid)
        headline = self.store.get(uid)["decision"]["headline"]
        backup = self.store.backup()
        restored = self.base / "restored"
        restored.mkdir()
        shutil.copy2(backup, restored / "state.sqlite3")
        self.cli("board", home=restored)
        page = (restored / "reports" / "index.html").read_text(encoding="utf-8")
        self.assertIn(headline, page)
        self.assertNotIn("演示数据", page)
        with Store(restored) as store:
            task = store.get(uid)
            self.assertTrue(task["read"])
            self.assertEqual(task["stage"], "delivered")
            self.assertEqual(store.receipts()[0]["amount"], 1234)
            self.assertTrue(any(event["action"] == "read" for event in store.events(uid)))

    def test_backup_check_is_read_only_and_reports_details(self):
        self.delivered()
        backup = self.store.backup()
        absent = self.base / "absent"
        output = self.cli("backup", "--check", str(backup), home=absent)
        self.assertIn("备份可恢复", output)
        self.assertIn("SHA-256", output)
        self.assertIn("任务 1 · 事件", output)
        self.assertIn("inbox 和 rounds", output)
        self.assertFalse(absent.exists())

    def test_backup_check_rejects_wal_without_creating_sidecars(self):
        wal = self.base / "wal.sqlite3"
        db = sqlite3.connect(wal)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE sample(value TEXT)")
        db.commit()
        db.close()
        before = set(self.base.iterdir())
        self.assertIn("WAL", self.cli("backup", "--check", str(wal), expected=1))
        self.assertEqual(set(self.base.iterdir()), before)

    def test_backup_from_wal_source_is_converted_to_standalone_file(self):
        self.store.db.execute("PRAGMA journal_mode=WAL")
        self.delivered()
        backup = self.store.backup()
        self.assertNotIn(2, backup.read_bytes()[18:20])
        before = set((self.home / "backups").iterdir())
        self.assertIn("备份可恢复", self.cli("backup", "--check", str(backup)))
        self.assertEqual(set((self.home / "backups").iterdir()), before)

    def test_backup_check_rejects_truncated_and_wrong_version_files(self):
        backup = self.store.backup()
        truncated = self.base / "truncated.sqlite3"
        truncated.write_bytes(backup.read_bytes()[:128])
        self.assertIn("未完成", self.cli("backup", "--check", str(truncated), expected=1))
        wrong = self.base / "wrong.sqlite3"
        db = sqlite3.connect(wrong)
        db.execute("PRAGMA user_version=2")
        db.commit()
        db.close()
        self.assertIn("版本不兼容", self.cli("backup", "--check", str(wrong), expected=1))

    def test_amounts_are_exact(self):
        for value in ("-1", "1.234", "1e2", "NaN", "inf", "", None):
            with self.assertRaises(ValueError):
                amount("income", value)
        for value in ("-1", "1.0", "1_0", "+1", " 1 ", "\u0661"):
            with self.assertRaises(ValueError):
                amount("minutes", value)
        self.assertEqual(amount("income", "0.29"), 29)
        self.assertEqual(amount("minutes", "19"), 19)

    def test_terminal_output_sanitizes_control_characters(self):
        self.assertEqual(printable("a\x1bb\nc\x7fd"), "a b c d")
        self.assertEqual(terminal_text("a\x1b\nb\tc\u202ed"), "a \nb\tc d")

    def test_print_task_sanitizes_terminal_controls(self):
        uid = self.new({"track": "research", "title": "a\tb\u202ec"})
        output = StringIO()
        with redirect_stdout(output):
            print_task(self.store.get(uid))
        self.assertNotIn("\t", output.getvalue())
        self.assertNotIn("\u202e", output.getvalue())
        self.assertIn("a b c", output.getvalue())

    def test_show_json_preserves_raw_text_when_redirected(self):
        uid = self.new({"track": "research", "title": "safe\u202eRTL"})
        task = json.loads(self.cli("show", str(uid), "--json"))["task"]
        self.assertEqual(task["title"], "safe\u202eRTL")

    def test_cli_manual_and_memory(self):
        self.cli("add", "research", "配对分析", "--brief", "素材")
        self.research_plan("1", "--why", "test", "--criterion", "measurement", "--by", "owner")
        self.cli("run")
        answer, proof = self.base / "答案.md", self.base / "证据.md"
        answer.write_text("first", encoding="utf-8")
        proof.write_text("separate measurement", encoding="utf-8")
        self.cli("submit", "1", str(answer), "--summary", "结论", "--by", "worker")
        self.cli("verify", "1", "pass", "--by", "verifier", "--proof", str(proof))
        self.cli("review", "1", "fail", "--by", "peer", "--note", "too weak")
        self.cli("decide", "1", "stop", "--by", "codex", "--note", "no improvement")
        self.assertIn("配对分析", self.cli("search", "no improvement"))
        self.cli("add", "insight", "new")
        self.cli("reuse", "2", "1", "--by", "codex", "--note", "transfer")
        self.assertEqual(self.store.get(2)["links"], [1])

    def test_cli_search_uses_semantic_normalized_index(self):
        uid = self.new({"track": "research", "title": "Straße", "brief": "alpha\nbeta"})
        for note in ("old-needle", "middle-needle", "recent-needle"):
            self.engine.note(uid, "owner", note)
        for query in ("old-needle", "STRASSE", "alpha\nbeta", "alpha beta"):
            with self.subTest(query=query):
                self.assertIn("Straße", self.cli("search", query))
        self.assertIn("没有匹配的任务", self.cli("search", "问题"))

    def test_next_explain_shows_budget_and_stage_reasons(self):
        self.ready({"track": "research", "title": "affordable", "tokens": 10, "attention": 1})
        self.ready({"track": "research", "title": "expensive", "tokens": 12001, "attention": 1})
        paused = self.ready({"track": "research", "title": "paused"})
        self.engine.pause(paused, True, "wait")
        manual = self.ready({"track": "research", "title": "manual"})
        self.engine.execute(self.store.get(manual))
        verification = self.ready({"track": "research", "title": "verification"})
        self.engine.execute(self.store.get(verification))
        self.engine.submit(verification, "step-5", "summary", "artifact")
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(dispatch(SimpleNamespace(cmd="next", explain=True), self.engine), 0)
        text = output.getvalue()
        self.assertIn("优先级分数", text)
        self.assertIn("本批累计预算可执行", text)
        self.assertIn("本批累计预算不足", text)
        self.assertIn("需人工推进", text)
        self.assertIn("需独立验证者 verify", text)
        self.assertIn("暂停 1 项", text)
        default = StringIO()
        with redirect_stdout(default):
            dispatch(SimpleNamespace(cmd="next", explain=False), self.engine)
        self.assertNotIn("优先级分数", default.getvalue())

    def test_next_explain_uses_cumulative_budget(self):
        self.ready({"track": "research", "title": "first", "tokens": 7000, "attention": 5})
        self.ready({"track": "research", "title": "second", "tokens": 7000, "attention": 5})
        output = StringIO()
        with redirect_stdout(output):
            dispatch(SimpleNamespace(cmd="next", explain=True), self.engine)
        text = output.getvalue()
        self.assertEqual(text.count("本批累计预算可执行"), 1)
        self.assertEqual(text.count("本批累计预算不足"), 1)

    def test_next_explain_respects_batch_slot_limit(self):
        for index in range(5):
            self.ready({"track": "research", "title": f"task {index}", "tokens": 10, "attention": 1})
        output = StringIO()
        with redirect_stdout(output):
            dispatch(SimpleNamespace(cmd="next", explain=True), self.engine)
        text = output.getvalue()
        self.assertEqual(text.count("本批累计预算可执行"), 4)
        self.assertIn("本批数量上限已满", text)

    def test_search_handles_unicode_casefold_variants(self):
        uid = self.new({"track": "research", "title": "ΟΣ ﬁ"})
        for query in ("ΟΣ", "οσ", "ος", "ﬁ", "fi"):
            with self.subTest(query=query):
                self.assertIn("ΟΣ ﬁ", self.cli("search", query))
        task = self.store.get(uid)
        search = re.search(r'data-search="([^"]*)"', dashboard([task], self.policy, [])).group(1)
        for variant in ("οσ", "ος", "ﬁ", "fi"):
            self.assertIn(variant, search)

    def test_submit_and_verify_preserve_artifact_whitespace(self):
        self.cli("add", "research", "manual artifact")
        self.research_plan("1", "--by", "codex", "--why", "test", "--criterion", "exact bytes")
        self.cli("run")
        answer = self.base / "answer.md"
        body = "  indented code\n\n"
        answer.write_bytes(body.encode("utf-8"))
        self.cli("submit", "1", str(answer), "--summary", "结论", "--by", "worker")
        task = json.loads(self.cli("show", "1", "--json"))["task"]
        self.assertEqual(task["result"]["body"], body)
        copied = self.base / "copied.md"
        copied.write_bytes((body + "  \n").encode("utf-8"))
        self.assertIn(
            "不能直接复制",
            self.cli("verify", "1", "pass", "--by", "verifier", "--proof", str(copied), expected=1),
        )
        proof = self.base / "proof.md"
        evidence = "  independent measurement\n\n"
        proof.write_bytes(evidence.encode("utf-8"))
        self.cli("verify", "1", "pass", "--by", "verifier", "--proof", str(proof))
        task = json.loads(self.cli("show", "1", "--json"))["task"]
        self.assertEqual(task["proof"]["evidence"], evidence)

    def test_demo_isolated_reentry(self):
        self.new()
        path, first = demo(self.home, self.policy)
        _, second = demo(self.home, self.policy)
        self.assertEqual(len(first["added"]), 4)
        self.assertFalse(second["processed"])
        self.assertIn("模拟审核", path.read_text(encoding="utf-8"))
        self.assertEqual(len(self.store.tasks()), 1)
        with Store(self.home / "demo") as samples:
            self.assertEqual([t["stage"] for t in samples.tasks()], ["delivered"] * 4)
        self.assertEqual(self.store.get(1)["stage"], "new")

    def test_demo_completes_all_tracks_with_small_batch_policy(self):
        small = replace(self.policy, limits=dict(self.policy.limits, batch=1))
        demo(self.home, small)
        with Store(self.home / "demo") as samples:
            self.assertEqual([t["stage"] for t in samples.tasks()], ["delivered"] * 4)

    def test_html_and_markdown_escape(self):
        title = "<script>alert(1)</script>"
        uid = self.new({"track": "research", "title": title, "brief": "[link](https://example.test/)"})
        path = export(self.store, self.policy)
        page = path.read_text(encoding="utf-8")
        self.assertNotIn(title, page)
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn('href="https:', page)
        self.assertIn("    [link]", markdown(self.store.get(uid), self.store.events(uid)))
        self.assertIn("先收下一条想法", dashboard([], self.policy, []))

    def test_dashboard_search_index_and_accessibility(self):
        uid = self.checked()
        task = self.store.get(uid)
        task["title"] = "Straße"
        task["data"]["metric"] = "raw-needle"
        task["result"]["body"] += "needle-at-tail"
        page = dashboard([task], self.policy, [])
        search = re.search(r'data-search="([^"]*)"', page).group(1)
        self.assertIn("needle-at-tail", search)
        self.assertIn("strasse", search)
        self.assertIn("straße", search)
        self.assertIn("raw-needle", search)
        self.assertIn("独立审查人", search)
        self.assertIn("验证通过", search)
        self.assertNotIn("下一步", search)
        self.assertNotIn("markdown", search.casefold())
        self.assertIn("fold(entry.dataset.search)", page)
        self.assertIn("replace(/\\s+/g, ' ')", page)
        self.assertIn("function fold(value){ return value.toLowerCase(); }", page)
        self.assertIn("if (track && track !== item.dataset.track)", page)
        self.assertIn("link.hash === location.hash && /^#t[0-9]+$/", page)
        self.assertIn("event.preventDefault()", page)
        self.assertIn("input.focus()", page)
        self.assertIn("idleFilters", page)
        self.assertIn("popstate", page)
        self.assertGreaterEqual(page.count("openTask(location.hash)"), 2)
        self.assertIn('id="reset"', page)
        self.assertIn('role="status"', page)
        self.assertIn("skip-link", page)
        self.assertIn('id="task-pool" tabindex="-1"', page)
        self.assertIn("nav button:focus-visible", page)
        self.assertIn("input,select{font-size:16px}", page)
        self.assertIn("script-src 'sha256-", page)
        self.assertNotIn("script-src 'unsafe-inline'", page)
        script = re.search(r"<script>(.*?)</script>", page, re.S).group(1)
        digest = base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode("ascii")
        self.assertIn(digest, page)
        task["proof"]["passed"] = False
        failed_search = re.search(r'data-search="([^"]*)"', dashboard([task], self.policy, [])).group(1)
        self.assertIn("验证未通过", failed_search)
        demo_page = dashboard([], self.policy, [], demo=True)
        self.assertIn("python idle.py demo --open", demo_page)
        self.assertNotIn("python idle.py run", demo_page)
        self.assertIn("&lt;script&gt;", detail("<script>", "value"))

    def test_dashboard_escapes_bidi_controls_without_changing_markdown(self):
        uid = self.new({"track": "research", "title": "safe\u202eRTL"})
        task = self.store.get(uid)
        page = dashboard([task], self.policy, [])
        self.assertNotIn("\u202e", page)
        self.assertIn("safe\\u202eRTL", page)
        self.assertIn("\u202e", markdown(task, self.store.events(uid)))

    def test_git_snapshot_and_committed_tree_only(self):
        repo = self.base / "测试 repo"
        repo.mkdir()
        git(repo, "init", "-q", "-b", "main")
        (repo / "README.md").write_text("[guide](guide.md)\n", encoding="utf-8")
        (repo / "docs").mkdir()
        (repo / "docs/guide.md").write_text("manual\n", encoding="utf-8")
        git(repo, "add", "--", "README.md", "docs")
        git(repo, "commit", "-qm", "Add example")
        (repo / "README.md").write_text("private edit", encoding="utf-8")
        spec = scan(repo, self.policy)
        task = self.store.get(self.checked(spec))
        self.assertIn("docs/guide.md", task["result"]["patch"])
        self.assertEqual((repo / "README.md").read_text(encoding="utf-8"), "private edit")
        self.assertNotIn("private edit", str(spec))
        patch = self.base / "result.patch"
        patch.write_text(task["result"]["patch"], encoding="utf-8", newline="\n")
        git(repo, "apply", "--cached", "--check", str(patch))
        docs = documents(self.store, self.store.tasks())
        commit = snapshot(self.store, docs)
        self.assertEqual(snapshot(self.store, docs), commit)
        self.engine.note(task["id"], "owner", "new evidence")
        self.assertNotEqual(snapshot(self.store, documents(self.store, self.store.tasks())), commit)
        self.assertEqual(len(history_log(self.store).splitlines()), 2)
        self.assertEqual(git(self.home / "history", "remote"), "")

    def test_scan_title_stays_within_input_limit(self):
        title = scan_title("仓" * 141 + "\nname", "abcdef123456")
        self.assertLessEqual(len(title), 140)
        self.assertNotIn("\n", title)
        self.assertTrue(title.endswith(" · 检查文档链接 abcdef12"))

    def test_scan_accepts_repository_name_at_previous_title_limit(self):
        repo = self.base / ("r" * 123)
        repo.mkdir()
        git(repo, "init", "-q", "-b", "main")
        (repo / "README.md").write_text("[guide](guide.md)\n", encoding="utf-8")
        git(repo, "add", "--", "README.md")
        git(repo, "commit", "-qm", "Add example")
        spec = scan(repo, self.policy)
        self.assertLessEqual(len(spec["title"]), 140)
        self.assertTrue(self.engine.add(spec, "scan")[1])

    def test_scan_rejects_documents_with_terminal_controls(self):
        repo = self.base / "control-repo"
        repo.mkdir()
        git(repo, "init", "-q", "-b", "main")
        (repo / "README.md").write_text("[bad](gone\x1b.md)\n", encoding="utf-8")
        git(repo, "add", "--", "README.md")
        git(repo, "commit", "-qm", "Add control character")
        with self.assertRaisesRegex(ValueError, "控制字符"):
            self.new(scan(repo, self.policy))

    def test_snapshot_keeps_local_changes(self):
        self.new()
        docs = documents(self.store, self.store.tasks())
        snapshot(self.store, docs)
        path = self.home / "history/task-0001.md"
        path.write_text("personal edit", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "不一致"):
            snapshot(self.store, docs)
        self.assertEqual(path.read_text(encoding="utf-8"), "personal edit")

    def test_snapshot_adds_new_task_after_existing_commit(self):
        self.new()
        snapshot(self.store, documents(self.store, self.store.tasks()))
        raw = self.sample()
        raw["title"] = "Task 2"
        self.new(raw)
        docs = documents(self.store, self.store.tasks())
        snapshot(self.store, docs)
        self.assertEqual(
            (self.home / "history" / "task-0002.md").read_text(encoding="utf-8"),
            docs["task-0002.md"],
        )

    def test_head_blob_distinguishes_missing_and_empty(self):
        self.new()
        snapshot(self.store, documents(self.store, self.store.tasks()))
        history = self.home / "history"
        (history / "empty.md").write_bytes(b"")
        git(history, "add", "--", "empty.md")
        git(history, "commit", "-qm", "Add empty blob")
        head = git(history, "rev-parse", "HEAD").strip()
        self.assertEqual(head_blob(history, "empty.md", head, 1000), b"")
        self.assertIsNone(head_blob(history, "missing.md", head, 1000))

    def test_snapshot_preserves_user_created_empty_report(self):
        self.new()
        snapshot(self.store, documents(self.store, self.store.tasks()))
        raw = self.sample()
        raw["title"] = "Task 2"
        self.new(raw)
        report = self.home / "history" / "task-0002.md"
        report.write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "不一致"):
            snapshot(self.store, documents(self.store, self.store.tasks()))
        self.assertEqual(report.read_bytes(), b"")

    def test_snapshot_rejects_deep_recovery_record(self):
        docs = self.snapshot_pair()
        snapshot(self.store, docs)
        (self.home / "history" / ".git" / "idle-snapshot.json").write_text(
            "[" * 100000 + "]" * 100000, encoding="utf-8"
        )
        with self.assertRaisesRegex(ValueError, "恢复记录异常"):
            snapshot(self.store, docs)

    def test_snapshot_rejects_redirected_history_worktree(self):
        self.new()
        docs = documents(self.store, self.store.tasks())
        commit = snapshot(self.store, docs)
        history = self.home / "history"
        outside = self.base / "outside"
        outside.mkdir()
        shutil.move(history / "task-0001.md", outside / "task-0001.md")
        git(history, "config", "core.worktree", str(outside))
        head = git(history, "rev-parse", "HEAD").strip()
        self.engine.note(1, "owner", "changed")
        with self.assertRaisesRegex(ValueError, "工作树路径异常"):
            snapshot(self.store, documents(self.store, self.store.tasks()))
        self.assertEqual(git(history, "rev-parse", "HEAD").strip(), head)
        self.assertEqual((outside / "task-0001.md").read_text(encoding="utf-8"), docs["task-0001.md"])
        self.assertFalse((history / "task-0001.md").exists())

    def test_snapshot_rejects_linked_history_parent_directory(self):
        self.new()
        docs = documents(self.store, self.store.tasks())
        history = self.home / "history"
        outside = self.base / "outside-history"
        outside.mkdir()
        history.rename(self.base / "history-original")
        if os.name == "nt":
            proc = subprocess.run(
                ["cmd.exe", "/d", "/c", "mklink", "/J", str(history), str(outside)],
                capture_output=True,
                timeout=10,
            )
            if proc.returncode:
                self.skipTest("当前系统无法创建 Junction")
        else:
            os.symlink(outside, history, target_is_directory=True)

        def remove_link():
            if os.path.lexists(history):
                if os.name == "nt":
                    os.rmdir(history)
                else:
                    os.unlink(history)

        self.addCleanup(remove_link)
        with self.assertRaisesRegex(ValueError, "历史目录路径异常"):
            snapshot(self.store, docs)
        self.assertEqual(list(outside.iterdir()), [])

    def snapshot_pair(self):
        for index in range(2):
            raw = self.sample()
            raw["title"] = f"Task {index}"
            self.new(raw)
        return documents(self.store, self.store.tasks())

    def test_snapshot_recovers_from_partial_report_write(self):
        original = self.snapshot_pair()
        snapshot(self.store, original)
        head = git(self.home / "history", "rev-parse", "HEAD").strip()
        self.engine.note(1, "owner", "changed")
        changed = documents(self.store, self.store.tasks())
        real_replace = os.replace

        def fail_second(source, destination):
            if str(destination).endswith("task-0002.md"):
                raise OSError("disk full")
            return real_replace(source, destination)

        with patch("idle_intelligence.gitops.os.replace", side_effect=fail_second):
            with self.assertRaisesRegex(OSError, "disk full"):
                snapshot(self.store, changed)
        history = self.home / "history"
        self.assertEqual(git(history, "rev-parse", "HEAD").strip(), head)
        self.assertEqual((history / "task-0001.md").read_text(encoding="utf-8"), changed["task-0001.md"])
        self.assertEqual((history / "task-0002.md").read_text(encoding="utf-8"), original["task-0002.md"])
        self.assertNotEqual(snapshot(self.store, changed), head)
        self.assertIn("changed", (history / "task-0001.md").read_text(encoding="utf-8"))
        self.assertEqual(git(history, "status", "--porcelain", "--untracked-files=all"), "")

    def test_snapshot_recovers_from_git_add_failure(self):
        original = self.snapshot_pair()
        snapshot(self.store, original)
        self.engine.note(1, "owner", "changed")
        changed = documents(self.store, self.store.tasks())
        real_git = git

        def fail_add(*args, **kwargs):
            if len(args) > 1 and args[1] == "add":
                raise OSError("add failed")
            return real_git(*args, **kwargs)

        with patch("idle_intelligence.gitops.git", side_effect=fail_add):
            with self.assertRaisesRegex(OSError, "add failed"):
                snapshot(self.store, changed)
        history = self.home / "history"
        self.assertEqual((history / "task-0001.md").read_text(encoding="utf-8"), changed["task-0001.md"])
        previous = git(history, "rev-parse", "--short", "HEAD").strip()
        self.assertNotEqual(snapshot(self.store, changed), previous)
        self.assertEqual(git(history, "status", "--porcelain", "--untracked-files=all"), "")

    def test_first_snapshot_recovers_from_git_add_failure(self):
        docs = self.snapshot_pair()
        real_git = git

        def fail_add(*args, **kwargs):
            if len(args) > 1 and args[1] == "add":
                raise OSError("add failed")
            return real_git(*args, **kwargs)

        with patch("idle_intelligence.gitops.git", side_effect=fail_add):
            with self.assertRaisesRegex(OSError, "add failed"):
                snapshot(self.store, docs)
        history = self.home / "history"
        self.assertEqual(git(history, "rev-parse", "--verify", "HEAD", optional=True), "")
        self.assertTrue((history / "task-0001.md").is_file())
        snapshot(self.store, docs)
        self.assertEqual(git(history, "status", "--porcelain", "--untracked-files=all"), "")

    def test_snapshot_recovers_from_interrupted_commit(self):
        original = self.snapshot_pair()
        snapshot(self.store, original)
        self.engine.note(1, "owner", "changed")
        changed = documents(self.store, self.store.tasks())
        real_git = git

        def interrupt_commit(*args, **kwargs):
            if len(args) > 1 and args[1] == "commit":
                raise KeyboardInterrupt
            return real_git(*args, **kwargs)

        with patch("idle_intelligence.gitops.git", side_effect=interrupt_commit):
            with self.assertRaises(KeyboardInterrupt):
                snapshot(self.store, changed)
        history = self.home / "history"
        self.assertEqual((history / "task-0001.md").read_text(encoding="utf-8"), changed["task-0001.md"])
        snapshot(self.store, changed)
        self.assertEqual(git(history, "status", "--porcelain", "--untracked-files=all"), "")

    def test_snapshot_recovers_when_commit_completed_before_interruption(self):
        original = self.snapshot_pair()
        snapshot(self.store, original)
        previous = git(self.home / "history", "rev-parse", "HEAD").strip()
        self.engine.note(1, "owner", "changed")
        changed = documents(self.store, self.store.tasks())
        real_git = git

        def interrupt_after_commit(*args, **kwargs):
            result = real_git(*args, **kwargs)
            if len(args) > 1 and args[1] == "commit":
                raise KeyboardInterrupt
            return result

        with patch("idle_intelligence.gitops.git", side_effect=interrupt_after_commit):
            with self.assertRaises(KeyboardInterrupt):
                snapshot(self.store, changed)
        history = self.home / "history"
        committed = git(history, "rev-parse", "HEAD").strip()
        self.assertNotEqual(committed, previous)
        self.assertEqual((history / "task-0001.md").read_text(encoding="utf-8"), changed["task-0001.md"])
        self.assertEqual(snapshot(self.store, changed), committed[:7])
        self.assertEqual(git(history, "status", "--porcelain", "--untracked-files=all"), "")

    def test_snapshot_recovers_when_index_publish_and_reset_fail(self):
        original = self.snapshot_pair()
        snapshot(self.store, original)
        self.engine.note(1, "owner", "changed")
        changed = documents(self.store, self.store.tasks())
        real_git = git
        real_replace = os.replace

        def fail_index_replace(source, destination):
            if str(destination).endswith(".git\\index") or str(destination).endswith(".git/index"):
                raise PermissionError("index locked")
            return real_replace(source, destination)

        def fail_reset(*args, **kwargs):
            if len(args) > 1 and args[1] == "reset":
                raise PermissionError("index locked")
            return real_git(*args, **kwargs)

        with (
            patch("idle_intelligence.gitops.os.replace", side_effect=fail_index_replace),
            patch("idle_intelligence.gitops.git", side_effect=fail_reset),
        ):
            with self.assertRaises(PermissionError):
                snapshot(self.store, changed)
        history = self.home / "history"
        self.assertIn("changed", (history / "task-0001.md").read_text(encoding="utf-8"))
        snapshot(self.store, changed)
        self.assertEqual(git(history, "status", "--porcelain", "--untracked-files=all"), "")

    def test_snapshot_does_not_overwrite_user_edit_during_failed_run(self):
        original = self.snapshot_pair()
        snapshot(self.store, original)
        self.engine.note(1, "owner", "changed")
        changed = documents(self.store, self.store.tasks())
        real_git = git

        def edit_then_fail(*args, **kwargs):
            if len(args) > 1 and args[1] == "add":
                (self.home / "history" / "task-0002.md").write_text("USER EDIT", encoding="utf-8")
                raise OSError("add failed")
            return real_git(*args, **kwargs)

        with patch("idle_intelligence.gitops.git", side_effect=edit_then_fail):
            with self.assertRaisesRegex(OSError, "add failed"):
                snapshot(self.store, changed)
        with self.assertRaisesRegex(ValueError, "不一致"):
            snapshot(self.store, changed)
        self.assertEqual((self.home / "history" / "task-0002.md").read_text(encoding="utf-8"), "USER EDIT")

    def test_snapshot_rejects_ignored_report_user_edit(self):
        self.new()
        snapshot(self.store, documents(self.store, self.store.tasks()))
        history = self.home / "history"
        (history / ".gitignore").write_text("task-0002.md\n", encoding="utf-8")
        git(history, "add", "--", ".gitignore")
        git(history, "commit", "-qm", "Ignore task report")
        head = git(history, "rev-parse", "HEAD").strip()
        raw = self.sample()
        raw["title"] = "Task 2"
        self.new(raw)
        report = history / "task-0002.md"
        report.write_text("USER EDIT", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "人工修改"):
            snapshot(self.store, documents(self.store, self.store.tasks()))
        self.assertEqual(report.read_text(encoding="utf-8"), "USER EDIT")
        self.assertEqual(git(history, "rev-parse", "HEAD").strip(), head)

    def test_snapshot_rejects_user_staged_report_change(self):
        docs = self.snapshot_pair()
        snapshot(self.store, docs)
        history = self.home / "history"
        report = history / "task-0001.md"
        report.write_text("USER STAGED", encoding="utf-8")
        git(history, "add", "--", "task-0001.md")
        report.write_text(docs["task-0001.md"], encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "暂存"):
            snapshot(self.store, docs)
        self.assertEqual(git(history, "show", ":task-0001.md"), "USER STAGED")

    def test_snapshot_rechecks_report_bytes_before_replacement(self):
        original = self.snapshot_pair()
        snapshot(self.store, original)
        self.engine.note(1, "owner", "changed")
        changed = documents(self.store, self.store.tasks())
        real_allow = gitops.allow_matching_recovery

        def allow_then_edit(*args, **kwargs):
            result = real_allow(*args, **kwargs)
            (self.home / "history" / "task-0002.md").write_text("USER EDIT AFTER CHECK", encoding="utf-8")
            return result

        with patch("idle_intelligence.gitops.allow_matching_recovery", side_effect=allow_then_edit):
            with self.assertRaisesRegex(ValueError, "人工修改"):
                snapshot(self.store, changed)
        self.assertEqual(
            (self.home / "history" / "task-0002.md").read_text(encoding="utf-8"),
            "USER EDIT AFTER CHECK",
        )

    def test_snapshot_preserves_user_deletion_after_recovery_check(self):
        original = self.snapshot_pair()
        snapshot(self.store, original)
        head = git(self.home / "history", "rev-parse", "HEAD").strip()
        self.engine.note(1, "owner", "changed")
        changed = documents(self.store, self.store.tasks())
        real_allow = gitops.allow_matching_recovery

        def allow_then_delete(*args, **kwargs):
            result = real_allow(*args, **kwargs)
            (self.home / "history" / "task-0002.md").unlink()
            return result

        with patch("idle_intelligence.gitops.allow_matching_recovery", side_effect=allow_then_delete):
            with self.assertRaisesRegex(ValueError, "删除"):
                snapshot(self.store, changed)
        self.assertFalse((self.home / "history" / "task-0002.md").exists())
        self.assertEqual(git(self.home / "history", "rev-parse", "HEAD").strip(), head)

    def test_snapshot_cleans_hard_interrupted_round_staging(self):
        docs = self.snapshot_pair()
        snapshot(self.store, docs)
        staging = self.home / "history" / ".git" / "idle-round-staging"
        stale = staging / ".2026-01-01-stale" / "readme.md"
        stale.parent.mkdir(parents=True)
        stale.write_text("partial", encoding="utf-8")
        snapshot(self.store, docs)
        self.assertFalse(staging.exists())
        self.assertEqual(git(self.home / "history", "status", "--porcelain", "--untracked-files=all"), "")

    def test_snapshot_cleans_stale_temporary_files(self):
        docs = self.snapshot_pair()
        snapshot(self.store, docs)
        history = self.home / "history"
        (history / ".idle-report-stale").write_text("partial", encoding="utf-8")
        (history / ".idle-index-stale").write_text("partial", encoding="utf-8")
        snapshot(self.store, docs)
        self.assertFalse((history / ".idle-report-stale").exists())
        self.assertFalse((history / ".idle-index-stale").exists())
        self.assertEqual(git(history, "status", "--porcelain", "--untracked-files=all"), "")

    def test_snapshot_verifies_staged_document_bytes(self):
        docs = self.snapshot_pair()
        real_git = git

        def filter_blob(*args, **kwargs):
            if len(args) > 3 and args[1:3] == ("cat-file", "blob") and args[3] == ":task-0001.md":
                return "FILTERED"
            return real_git(*args, **kwargs)

        with patch("idle_intelligence.gitops.git", side_effect=filter_blob):
            with self.assertRaisesRegex(ValueError, "材料不一致"):
                snapshot(self.store, docs)

    def test_snapshot_rejects_git_filter_configuration(self):
        docs = self.snapshot_pair()
        snapshot(self.store, docs)
        history = self.home / "history"
        head = git(history, "rev-parse", "HEAD").strip()
        git(history, "config", "filter.prefix.clean", "cat")
        self.engine.note(1, "owner", "changed")
        with self.assertRaisesRegex(ValueError, "过滤器"):
            snapshot(self.store, documents(self.store, self.store.tasks()))
        self.assertEqual(git(history, "rev-parse", "HEAD").strip(), head)
        self.assertEqual((history / "task-0001.md").read_text(encoding="utf-8"), docs["task-0001.md"])

    def test_policy_fail_closed(self):
        text = (ROOT / "tests/policy_fixture.toml").read_text(encoding="utf-8")
        path = self.base / "policy.toml"
        for before, after in (
            ("extra_cost = 0", "extra_cost = 1"),
            ("parallelism = 1", "parallelism = 2"),
            ('"owner"', '"neon"'),
            ("batch = 4", "batch = true"),
            (
                'enabled = ["bounty", "opensource", "research", "insight"]',
                'enabled = ["bounty", "bounty"]',
            ),
            ('identities = ["codex", "owner"]', 'identities = ["Codex", "codex"]'),
            ("allow_send = false", 'allow_send = "yes"'),
        ):
            path.write_text(text.replace(before, after), encoding="utf-8")
            with self.assertRaises(ValueError):
                Policy.load(path)

    def test_policy_defaults_auto_send_to_disabled(self):
        text = (ROOT / "tests" / "policy_fixture.toml").read_text(encoding="utf-8")
        path = self.base / "policy.toml"
        changed = text.replace("allow_send = false\n", "")
        self.assertNotEqual(changed, text)
        path.write_text(changed, encoding="utf-8")
        self.assertFalse(Policy.load(path).allow_send)

    def test_cli_parser_uses_chinese_errors_and_stable_exit_codes(self):
        help_text = self.cli("--help")
        self.assertIn("用法:", help_text)
        self.assertIn("选项:", help_text)
        self.assertIn("显示版本号并退出", help_text)
        self.assertNotIn("usage:", help_text)
        self.assertIn("无效整数", self.cli("run", "--limit", "nope", expected=2))
        self.assertIn("无效数值", self.cli("add", "research", "x", "--chance", "nope", expected=2))
        self.assertNotIn("usage:", self.cli("run", "--limit", "nope", expected=2))
        self.assertIn("无效选项", self.cli("unknown", expected=2))
        self.assertIn("无法识别参数", self.cli("next", "extra", expected=2))
        self.assertIn("选项不明确", self.cli("--h", expected=2))
        self.assertIn("缺少必需参数", self.cli("plan", "1", expected=2))

    def test_cli_rejects_out_of_range_task_ids_without_traceback(self):
        huge = "999999999999999999999999999999"
        self.assertIn("任务编号超出有效范围", self.cli("show", huge, expected=2))
        self.assertIn("任务编号超出有效范围", self.cli("read", huge, expected=2))
        self.assertIn("任务编号超出有效范围", self.cli("reuse", "1", huge, expected=2))

    def test_cli_keyboard_interrupt_returns_130(self):
        errors = StringIO()
        with (
            patch("idle_intelligence.cli.Policy.load", side_effect=KeyboardInterrupt),
            redirect_stderr(errors),
        ):
            self.assertEqual(main(["--home", str(self.home), "next"]), 130)
        self.assertIn("已停止", errors.getvalue())

    def test_panel_reports_browser_failure(self):
        errors = StringIO()
        with (
            patch("idle_intelligence.cli.webbrowser.open", return_value=False),
            redirect_stdout(StringIO()),
            redirect_stderr(errors),
        ):
            self.assertEqual(panel(self.home / "reports" / "index.html", True), 1)
        self.assertIn("浏览器未启动", errors.getvalue())

    def test_doctor_returns_failure_for_quick_check_error(self):
        class Database:
            def execute(self, sql):
                if sql == "PRAGMA quick_check":
                    return iter([("corrupt",)])
                if sql == "PRAGMA foreign_key_check":
                    return SimpleNamespace(fetchall=lambda: [])
                raise AssertionError(sql)

        store = SimpleNamespace(home=self.home, db=Database(), tasks=lambda: [])
        engine = SimpleNamespace(store=store, policy=self.policy)
        with redirect_stdout(StringIO()):
            self.assertEqual(dispatch(SimpleNamespace(cmd="doctor"), engine), 1)

    def test_doctor_reports_tasks_backups_and_history_state(self):
        self.delivered()
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(dispatch(SimpleNamespace(cmd="doctor"), self.engine), 0)
        text = output.getvalue()
        self.assertIn("未读交付 1", text)
        self.assertIn("备份 无", text)
        self.assertIn("历史 尚未初始化", text)

        snapshot(self.store, documents(self.store, self.store.tasks()))
        self.store.backup()
        output = StringIO()
        with redirect_stdout(output):
            dispatch(SimpleNamespace(cmd="doctor"), self.engine)
        text = output.getvalue()
        self.assertIn("备份 1 个", text)
        self.assertIn("历史 干净", text)

        (self.home / "history" / "task-0001.md").write_text("changed", encoding="utf-8")
        output = StringIO()
        with redirect_stdout(output):
            dispatch(SimpleNamespace(cmd="doctor"), self.engine)
        self.assertIn("历史 有未提交修改", output.getvalue())

    def test_doctor_reports_pending_snapshot_and_remote_history(self):
        self.new()
        snapshot(self.store, documents(self.store, self.store.tasks()))
        history = self.home / "history"
        (history / ".git" / "idle-snapshot.json").write_text(
            json.dumps({"version": 1, "original_head": "", "hashes": {}}), encoding="utf-8"
        )
        git(history, "remote", "add", "origin", "https://example.test/history.git")
        output = StringIO()
        with redirect_stdout(output):
            dispatch(SimpleNamespace(cmd="doctor"), self.engine)
        text = output.getvalue()
        self.assertIn("有待恢复快照", text)
        self.assertIn("已配置远端", text)
        (history / ".git" / "idle-snapshot.json").write_text("{}", encoding="utf-8")
        output = StringIO()
        with redirect_stdout(output):
            dispatch(SimpleNamespace(cmd="doctor"), self.engine)
        self.assertIn("恢复记录异常", output.getvalue())

    def test_doctor_reports_resource_preflight_without_changing_exit_semantics(self):
        output = StringIO()
        with (
            patch("idle_intelligence.cli.headroom", return_value="磁盘余量不足"),
            redirect_stdout(output),
        ):
            self.assertEqual(dispatch(SimpleNamespace(cmd="doctor"), self.engine), 0)
        self.assertIn("资源预检 磁盘余量不足", output.getvalue())

    def test_all_functional_directories_have_guides(self):
        paths = [
            ROOT,
            ROOT / "tracks",
            ROOT / "workspace",
            ROOT / "config",
            ROOT / "idle_intelligence",
            ROOT / "tests",
            *[p.parent for p in (ROOT / "tracks").glob("*/example.json")],
        ]
        for directory in paths:
            for name in ("readme.md", "agent.md"):
                self.assertTrue((directory / name).is_file(), f"{directory} missing {name}")
