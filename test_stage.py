from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock
from ops import stage


class StageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.env = Path(tmp.name) / ".env.stage"
        for ctx in (patch.object(stage, "ENV", self.env), patch.object(stage, "run", return_value=""),
                    patch.object(stage.socket, "socket"), patch.object(stage.shutil, "disk_usage", return_value=Mock(free=9*1024**3))):
            ctx.start()
            self.addCleanup(ctx.stop)

    def test_non_destructive_setup(self):
        stage.prepare()
        keys = dict(row.split("=",1) for row in self.env.read_text().splitlines())
        self.assertEqual(len(set(keys.values())), 4)
        self.assertNotIn("TELEGRAM_BOT_TOKEN", keys)
        self.assertEqual(self.env.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(RuntimeError):
            stage.prepare()

    def test_existing_resources(self):
        stage.run.return_value = "cosa-stage_pg"
        with self.assertRaises(RuntimeError):
            stage.prepare()
        self.assertFalse(self.env.exists())

    def test_failed_smoke_down_has_no_volume_flag(self):
        with patch.object(stage, "compose") as cli, patch.object(stage, "smoke", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                stage.start()
            cli.assert_called_with("down")

    def test_archive_whitelist(self):
        self.assertNotIn("gateway.py", Path("ops/stage.ps1").read_text().split("git -C $root archive")[1].splitlines()[0])
        compose = Path("compose.yaml").read_text()
        self.assertNotIn("TELEGRAM_BOT_TOKEN", compose)
        self.assertIn("COSA_OLLAMA: 127.0.0.1:18434", compose)
        self.assertIn(18434, stage.PORTS)
        self.assertIn("tests/restore_contract.py", Path("ops/stage.ps1").read_text())
