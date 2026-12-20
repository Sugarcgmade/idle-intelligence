import os

from idle_intelligence.demo import demo
from idle_intelligence.inputs import plain_file, read_text
from idle_intelligence.scheduler import exclusive
from tests.support import Case


class InputSafety(Case):
    def test_read_text_rejects_hardlinked_private_file(self):
        private = self.base / "private.txt"
        private.write_text("PRIVATE-SECRET", encoding="utf-8")
        linked = self.home / "inbox" / "secret.md"
        self.hardlink(private, linked)
        self.assertFalse(plain_file(linked))
        with self.assertRaisesRegex(ValueError, "普通文件"):
            read_text(linked, 1000)
        self.assertEqual(private.read_text(encoding="utf-8"), "PRIVATE-SECRET")

    def test_lock_rejects_hardlinked_file(self):
        private = self.base / "private.txt"
        private.write_text("PRIVATE-SECRET", encoding="utf-8")
        self.hardlink(private, self.home / ".run.lock")
        with self.assertRaisesRegex(ValueError, "锁文件异常"):
            with exclusive(self.home):
                self.fail("硬链接锁文件不应进入临界区")
        self.assertEqual(private.read_text(encoding="utf-8"), "PRIVATE-SECRET")

    def test_demo_rejects_hardlinked_marker(self):
        private = self.base / "private.txt"
        private.write_text("PRIVATE-SECRET", encoding="utf-8")
        folder = self.home / "demo"
        folder.mkdir()
        self.hardlink(private, folder / ".demo")
        with self.assertRaisesRegex(ValueError, "demo"):
            demo(self.home, self.policy)
        self.assertEqual(private.read_text(encoding="utf-8"), "PRIVATE-SECRET")

    def test_plain_file_accepts_regular_file(self):
        path = self.base / "ordinary.txt"
        path.write_text("ok", encoding="utf-8")
        self.assertTrue(plain_file(path))
        self.assertEqual(os.lstat(path).st_nlink, 1)
