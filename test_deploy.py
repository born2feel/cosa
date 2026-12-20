import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ops import deploy as d


class InstallerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        original = root / "gateway.py"
        original.write_bytes(b"old")
        self.stage = root / "stage"
        (self.stage / "ops").mkdir(parents=True)
        for name in d.FILES:
            (self.stage / name).write_text(name)
        patches = patch.multiple(d, APP=root, LIVE=original, UNIT=root / "cosa-warmup.service",
                                 OPS=root / "ops", BACKUP=root / "backup", OLD=d.digest(original),
                                 run=self.execute, check_api=lambda: None)
        patches.start()
        self.addCleanup(patches.stop)
        sleep = patch.object(d.time, "sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    def execute(self, *cmd):
        if cmd[0] == "sudo":
            cmd = cmd[1:]
        op = cmd[0]
        if op == "systemctl":
            if cmd[1] == "is-active":
                return "active"
            if "Result" in cmd:
                return "success"
            return "123"
        if op == "mktemp":
            return tempfile.mkdtemp(dir=d.APP)
        if op in ("install", "cp"):
            shutil.copy2(cmd[-2], cmd[-1])
        elif op == "sha256sum":
            return d.digest(cmd[-1])
        elif op == "mkdir":
            cmd[-1].mkdir()
        elif op == "mv":
            cmd[-2].replace(cmd[-1])
        elif op == "rmdir":
            cmd[-1].rmdir()
        elif op == "cmp":
            self.assertEqual(d.digest(cmd[-2]), d.digest(cmd[-1]))
        elif op != "systemd-analyze":
            self.fail(op)

    def test_roundtrip(self):
        d.install(self.stage)
        self.assertEqual(d.LIVE.read_bytes(), b"gateway.py")
        self.assertTrue(d.UNIT.exists())
        d.undo(self.stage)
        self.assertEqual(d.LIVE.read_bytes(), b"old")
        self.assertFalse(d.UNIT.exists())

    def test_failure_after_restart(self):
        with patch.object(d, "check_api", side_effect=RuntimeError("probe")):
            with self.assertRaisesRegex(RuntimeError, "probe"):
                d.install(self.stage)
        self.assertEqual(d.LIVE.read_bytes(), b"old")
        self.assertFalse(d.OPS.exists())

    def test_protect_changed_source(self):
        d.LIVE.write_bytes(b"other")
        with self.assertRaisesRegex(RuntimeError, "differs"):
            d.preflight(self.stage)
        self.assertFalse(d.BACKUP.exists())
