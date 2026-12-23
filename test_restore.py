"""Exercise failure cleanup without a Docker daemon; CI runs the real restore."""
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent / "tests"))
from restore_contract import restore_contract


class RestoreTests(unittest.TestCase):
    def test_create_collision_only_cleans_owned_database(self):
        calls = []

        def fake(args, **kwargs):
            calls.append(args)
            if args[-1].startswith("cosa_backup_dst_"):
                raise subprocess.CalledProcessError(1, args)

        with patch("restore_contract.subprocess.run", side_effect=fake):
            with self.assertRaises(subprocess.CalledProcessError):
                restore_contract(["docker", "compose"], Path("memory/schema.sql"))
        self.assertEqual([c[5] for c in calls], ["createdb", "createdb", "dropdb"])
        self.assertEqual(calls[0][-1], calls[-1][-1])
        self.assertNotEqual(calls[1][-1], calls[-1][-1])

    def test_failed_restore_cleans_both_test_databases(self):
        calls = []

        def fake(args, **kwargs):
            calls.append(args)
            command = args[5]
            if command == "psql":
                return subprocess.CompletedProcess(args, 0, stdout=b'[{},{}]')
            if command == "pg_dump":
                kwargs["stdout"].write(b"fake archive")
            if command == "pg_restore" and "--single-transaction" in args:
                raise subprocess.CalledProcessError(1, args)
            return subprocess.CompletedProcess(args, 0)

        with patch("restore_contract.subprocess.run", side_effect=fake):
            with self.assertRaises(subprocess.CalledProcessError):
                restore_contract(["docker", "compose"], Path("memory/schema.sql"))
        created = [c[-1] for c in calls if c[5] == "createdb"]
        dropped = [c[-1] for c in calls if c[5] == "dropdb"]
        self.assertEqual(dropped, list(reversed(created)))
        self.assertEqual(len(created), 2)
