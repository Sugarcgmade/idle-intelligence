import os
import shutil
import subprocess

from idle_intelligence.policy import ROOT
from tests.support import Case


class Launchers(Case):
    def test_windows_launchers_fall_back_to_py_when_python_is_broken(self):
        if os.name != "nt":
            self.skipTest("Windows 启动器测试")
        where = shutil.which("where.exe")
        if not where or not shutil.which("py.exe"):
            self.skipTest("需要 where.exe 与 py.exe 验证回退")
        shim = self.base / "shim"
        shim.mkdir()
        shutil.copy2(where, shim / "python.exe")
        project = self.base / "launcher project"
        project.mkdir()
        (project / "idle.py").write_text(
            "import os, sys\n"
            "from pathlib import Path\n"
            "Path(os.environ['IDLE_TEST_LAUNCH_LOG']).write_text(' '.join(sys.argv[1:]), encoding='utf-8')\n",
            encoding="utf-8",
        )
        env = dict(os.environ)
        env["PATH"] = str(shim) + os.pathsep + env.get("PATH", "")
        env["IDLE_TEST_LAUNCH_LOG"] = str(self.base / "launcher.log")
        for filename, command in (("看演示.cmd", "demo --open"), ("打开闲置智能.cmd", "board --open")):
            with self.subTest(filename=filename):
                shutil.copy2(ROOT / filename, project / filename)
                log = self.base / "launcher.log"
                log.unlink(missing_ok=True)
                proc = subprocess.run(
                    [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c", str(project / filename)],
                    cwd=ROOT.parent,
                    env=env,
                    capture_output=True,
                    timeout=15,
                )
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                self.assertEqual(log.read_text(encoding="utf-8"), command)

        shutil.copy2(where, shim / "py.exe")
        for filename in ("看演示.cmd", "打开闲置智能.cmd"):
            with self.subTest(filename=filename, missing=True):
                log.unlink(missing_ok=True)
                proc = subprocess.run(
                    [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c", str(project / filename)],
                    cwd=project,
                    env=env,
                    input=b"\n",
                    capture_output=True,
                    timeout=15,
                )
                self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
                self.assertIn("未找到可用的 Python 3.11".encode("utf-8"), proc.stdout)
                self.assertFalse(log.exists())
