import json
import shutil
import subprocess
import sys

from idle_intelligence import __version__
from idle_intelligence.cli import amount
from idle_intelligence.demo import demo
from idle_intelligence.gitops import git, history_log, scan, scan_title, snapshot
from idle_intelligence.policy import ROOT, Policy
from idle_intelligence.reports import dashboard, documents, export, markdown
from idle_intelligence.store import Store
from tests.support import Case


class Integration(Case):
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
        return proc.stdout if expected == 0 else proc.stderr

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
        self.assertIn("未找到任务", self.cli("show", "999", expected=1))
        invalid = self.base / "invalid.json"
        invalid.write_bytes(b"\xff")
        self.assertIn("未完成", self.cli("import", str(invalid), expected=1))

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

    def test_amounts_are_exact(self):
        for value in ("-1", "1.234", "1e2", "NaN", "inf", "", None):
            with self.assertRaises(ValueError):
                amount("income", value)
        self.assertEqual(amount("income", "0.29"), 29)
        self.assertEqual(amount("minutes", "19"), 19)

    def test_cli_manual_and_memory(self):
        self.cli("add", "research", "配对分析", "--brief", "素材")
        self.cli("plan", "1", "--why", "test", "--criterion", "measurement", "--by", "owner")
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

    def test_snapshot_keeps_local_changes(self):
        self.new()
        docs = documents(self.store, self.store.tasks())
        snapshot(self.store, docs)
        path = self.home / "history/task-0001.md"
        path.write_text("personal edit", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "未提交"):
            snapshot(self.store, docs)
        self.assertEqual(path.read_text(encoding="utf-8"), "personal edit")

    def test_policy_fail_closed(self):
        text = (ROOT / "config/policy.toml").read_text(encoding="utf-8")
        path = self.base / "policy.toml"
        for before, after in (
            ("extra_cost = 0", "extra_cost = 1"),
            ("parallelism = 1", "parallelism = 2"),
            ('"owner"', '"neon"'),
            ("batch = 4", "batch = true"),
        ):
            path.write_text(text.replace(before, after), encoding="utf-8")
            with self.assertRaises(ValueError):
                Policy.load(path)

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
