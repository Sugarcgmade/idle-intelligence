import os
import sqlite3

from idle_intelligence.engine import Engine
from idle_intelligence.store import SCHEMA, Store
from tests.support import Case


class StoreSafety(Case):
    def test_incompatible_version_zero_database_is_unchanged(self):
        target = self.base / "target"
        target.mkdir()
        path = target / "state.sqlite3"
        db = sqlite3.connect(path)
        db.execute("CREATE TABLE task(wrong TEXT)")
        db.commit()
        before = db.execute("SELECT sql FROM sqlite_master WHERE name='task'").fetchone()[0]
        db.close()
        with self.assertRaisesRegex(ValueError, "结构不兼容"):
            Store(target)
        db = sqlite3.connect(path)
        self.addCleanup(db.close)
        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 0)
        self.assertEqual(db.execute("SELECT sql FROM sqlite_master WHERE name='task'").fetchone()[0], before)

    def test_incomplete_version_one_database_is_rejected(self):
        target = self.base / "target"
        target.mkdir()
        path = target / "state.sqlite3"
        db = sqlite3.connect(path)
        db.execute("PRAGMA user_version=1")
        db.commit()
        db.close()
        with self.assertRaisesRegex(ValueError, "结构不兼容"):
            Store(target)
        db = sqlite3.connect(path)
        self.addCleanup(db.close)
        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 1)
        self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(), [])

    def test_version_zero_database_with_only_a_view_is_rejected_unchanged(self):
        target = self.base / "target"
        target.mkdir()
        path = target / "state.sqlite3"
        db = sqlite3.connect(path)
        db.execute("CREATE VIEW leftover AS SELECT 1")
        db.commit()
        db.close()
        with self.assertRaisesRegex(ValueError, "结构不兼容"):
            Store(target)
        db = sqlite3.connect(path)
        self.addCleanup(db.close)
        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 0)
        self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE type='view'").fetchall(), [("leftover",)])

    def test_version_zero_database_with_sqlite_prefixed_name_is_rejected(self):
        target = self.base / "target"
        target.mkdir()
        path = target / "state.sqlite3"
        db = sqlite3.connect(path)
        db.execute("CREATE TABLE sqliteevil(value TEXT)")
        db.commit()
        db.close()
        with self.assertRaisesRegex(ValueError, "结构不兼容"):
            Store(target)
        db = sqlite3.connect(path)
        self.addCleanup(db.close)
        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 0)
        self.assertEqual(
            db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(),
            [("sqliteevil",)],
        )

    def test_schema_validation_requires_amount_check(self):
        target = self.base / "target"
        target.mkdir()
        db = sqlite3.connect(target / "state.sqlite3")
        db.executescript(SCHEMA.replace("CHECK(amount >= 0)", ""))
        db.close()
        with self.assertRaisesRegex(ValueError, "结构不兼容"):
            Store(target)

    def test_schema_validation_ignores_check_text_in_comments(self):
        target = self.base / "target"
        target.mkdir()
        db = sqlite3.connect(target / "state.sqlite3")
        db.executescript(
            SCHEMA.replace(
                "amount INTEGER NOT NULL CHECK(amount >= 0),",
                "amount INTEGER NOT NULL, -- check(amount>=0)",
            )
        )
        db.close()
        with self.assertRaisesRegex(ValueError, "结构不兼容"):
            Store(target)

    def test_schema_validation_ignores_deferrable_text_in_comments(self):
        target = self.base / "target"
        target.mkdir()
        db = sqlite3.connect(target / "state.sqlite3")
        db.executescript(SCHEMA.replace("body TEXT NOT NULL", "body TEXT NOT NULL -- deferrable"))
        db.close()
        with Store(target) as store:
            self.assertEqual(store.db.execute("PRAGMA user_version").fetchone()[0], 1)

    def test_schema_validation_rejects_deferrable_foreign_key(self):
        target = self.base / "target"
        target.mkdir()
        db = sqlite3.connect(target / "state.sqlite3")
        db.executescript(
            SCHEMA.replace(
                "REFERENCES task(id)",
                "REFERENCES task(id) DEFERRABLE INITIALLY DEFERRED",
            )
        )
        db.close()
        with self.assertRaisesRegex(ValueError, "结构不兼容"):
            Store(target)

    def test_schema_validation_rejects_without_rowid_receipt(self):
        target = self.base / "target"
        target.mkdir()
        db = sqlite3.connect(target / "state.sqlite3")
        db.executescript(
            SCHEMA.replace("  note TEXT NOT NULL\n);", "  note TEXT NOT NULL\n) WITHOUT ROWID;")
        )
        db.close()
        with self.assertRaisesRegex(ValueError, "结构不兼容"):
            Store(target)

    def test_schema_validation_rejects_extra_check_constraints(self):
        target = self.base / "target"
        target.mkdir()
        db = sqlite3.connect(target / "state.sqlite3")
        db.executescript(SCHEMA.replace("body TEXT NOT NULL", "body TEXT NOT NULL CHECK(length(body)>1000)"))
        db.close()
        with self.assertRaisesRegex(ValueError, "结构不兼容"):
            Store(target)

    def test_schema_validation_requires_foreign_key_actions(self):
        target = self.base / "target"
        target.mkdir()
        db = sqlite3.connect(target / "state.sqlite3")
        db.executescript(SCHEMA.replace("REFERENCES task(id)", "REFERENCES task(id) ON DELETE CASCADE"))
        db.close()
        with self.assertRaisesRegex(ValueError, "结构不兼容"):
            Store(target)

    def test_compatible_version_zero_database_is_adopted_without_data_loss(self):
        target = self.base / "target"
        with Store(target) as store:
            uid = Engine(store, self.policy).add(self.sample())[0]
        db = sqlite3.connect(target / "state.sqlite3")
        db.execute("PRAGMA user_version=0")
        db.commit()
        db.close()
        with Store(target) as reopened:
            self.assertEqual(reopened.get(uid)["title"], self.sample()["title"])
            self.assertEqual(reopened.db.execute("PRAGMA user_version").fetchone()[0], 1)

    def test_hardlinked_state_database_is_rejected_without_writing_source(self):
        source = self.base / "source"
        with Store(source) as store:
            Engine(store, self.policy).add(self.sample())
        target = self.base / "target"
        target.mkdir()
        self.hardlink(source / "state.sqlite3", target / "state.sqlite3")
        with self.assertRaisesRegex(ValueError, "状态库路径异常"):
            Store(target)
        self.assertEqual(os.lstat(source / "state.sqlite3").st_nlink, 2)
        (target / "state.sqlite3").unlink()
        with Store(source) as reopened:
            self.assertEqual(len(reopened.tasks()), 1)

    def test_read_snapshot_isolates_concurrent_writer(self):
        uid = self.new()
        self.store.db.execute("PRAGMA journal_mode=WAL")
        with Store(self.home) as writer:
            engine = Engine(writer, self.policy)
            with self.store.read_snapshot():
                before = self.store.get(uid)
                engine.note(uid, "owner", "concurrent")
                self.assertEqual(self.store.get(uid), before)
            self.assertGreater(self.store.get(uid)["rev"], before["rev"])
