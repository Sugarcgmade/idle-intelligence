import os
import shutil
import stat
import unittest
import uuid

from idle_intelligence.engine import Engine
from idle_intelligence.inputs import parse
from idle_intelligence.policy import ROOT, Policy
from idle_intelligence.store import Store

RESEARCH_EXAMPLES = ROOT / "tracks" / "research"


def remove_fixture(folder):
    # Git marks its object files read-only on Windows.
    if os.name == "nt":
        for path in folder.rglob("*"):
            if path.is_file() and not path.is_symlink():
                path.chmod(stat.S_IWRITE | stat.S_IREAD)
    shutil.rmtree(folder)


class Case(unittest.TestCase):
    def setUp(self):
        self.base = ROOT / ".tmp" / uuid.uuid4().hex
        self.base.mkdir(parents=True)
        self.addCleanup(remove_fixture, self.base)
        self.home = self.base / "工作 区"
        self.policy = Policy.load(ROOT / "tests" / "policy_fixture.toml")
        self.store = Store(self.home)
        self.addCleanup(self.store.db.close)
        self.engine = Engine(self.store, self.policy)

    def sample(self, track="research"):
        return parse(ROOT / "tracks" / track / "example.json", self.policy)

    def hardlink(self, source, target):
        try:
            os.link(source, target)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"当前文件系统不支持硬链接：{exc}")

    def new(self, raw=None):
        return self.engine.add(raw or self.sample())[0]

    def ready(self, raw=None):
        raw = raw or self.sample()
        uid = self.new(raw)
        assessment = self.assessment() if raw["track"] == "research" else None
        self.engine.plan(uid, "codex", "worth testing", "compare with baseline", assessment)
        return uid

    def assessment(self):
        return parse(RESEARCH_EXAMPLES / "assessment-example.json", self.policy)

    def research_evidence(self, uid, reviewer):
        evidence = parse(RESEARCH_EXAMPLES / "validation-example.json", self.policy)
        evidence["l3_reviewer"] = reviewer
        return self.engine.research.evidence(uid, "codex", evidence)

    def checked(self, raw=None):
        uid = self.ready(raw)
        task = self.engine.execute(self.store.get(uid))
        self.engine.check(task)
        return uid

    def delivered(self, raw=None):
        uid = self.checked(raw)
        self.engine.review(uid, "external", True, "limited evidence")
        if self.store.get(uid)["track"] == "research":
            self.research_evidence(uid, "external")
        self.engine.decide(uid, "codex", "deliver", "limited scope")
        return uid
