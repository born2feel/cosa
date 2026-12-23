"""A real logical backup/restore drill against disposable COSA staging PostgreSQL.

Creates two uniquely named databases with synthetic data. The live staging database
is never dumped, modified or restored. No credentials or row contents are printed.
"""
import json
from pathlib import Path
import secrets
import subprocess
import tempfile


USER = "cosa_test"


def restore_contract(compose_command, schema):
    suffix = secrets.token_hex(8)
    source = f"cosa_backup_src_{suffix}"
    target = f"cosa_backup_dst_{suffix}"
    created = []
    prefix = [*compose_command, "exec", "-T", "db"]

    def run(*args, **kwargs):
        return subprocess.run([*prefix, *args], check=True, timeout=60, **kwargs)

    def sql(db, query):
        return run("psql", "-X", "-w", "-qAt", "-v", "ON_ERROR_STOP=1",
                   "-U", USER, "-d", db, input=query.encode(),
                   stdout=subprocess.PIPE).stdout

    def snapshot(db):
        return json.loads(sql(db, """
            SELECT jsonb_agg(to_jsonb(m) ORDER BY id) FROM memories m;
        """))

    def require(ok, reason):
        if not ok:
            raise RuntimeError(reason)

    try:
        for db in (source, target):
            run("createdb", "-w", "-U", USER, "-T", "template0", db)
            created.append(db)
        sql(source, Path(schema).read_text(encoding="utf-8"))
        sql(source, """
            INSERT INTO memories(user_id, content, category, importance) VALUES
              ('fixture-a', 'Проверка восстановления', 'test', 3),
              ('fixture-b', 'Literal %_ and Unicode 🧪', 'test', 5),
              ('fixture-a', 'Deleted fixture', 'test', 1);
            DELETE FROM memories WHERE id = 3;
        """)
        expected = snapshot(source)
        require(len(expected) == 2, "incorrect fixture")
        with tempfile.TemporaryDirectory(prefix="cosa-restore-") as work:
            archive = Path(work) / "fixture.dump"
            with archive.open("xb") as output:
                run("pg_dump", "-w", "-U", USER, "-Fc", "--no-owner",
                    "--no-acl", source, stdout=output)
            require(archive.stat().st_size > 0, "empty backup")
            with archive.open("rb") as backup:
                run("pg_restore", "--list", stdin=backup, stdout=subprocess.DEVNULL)
            with archive.open("rb") as backup:
                run("pg_restore", "-w", "-U", USER, "-d", target,
                    "--no-owner", "--no-acl", "--exit-on-error",
                    "--single-transaction", stdin=backup)
            require(snapshot(target) == expected, "restored rows differ")
            require(sql(target, """
                SELECT count(*) FROM pg_indexes
                WHERE schemaname = 'public' AND tablename = 'memories'
                AND indexname = 'memories_owner_time';
            """).strip() == b"1", "missing owner index")
            require(sql(target, """
                INSERT INTO memories(user_id, content) VALUES ('fixture-c', 'After restore')
                RETURNING id;
            """).strip() == b"4", "sequence was not restored")
            require(snapshot(source) == expected, "source changed during restore")
        print("PostgreSQL backup/restore contract OK: rows, metadata, index, sequence")
    finally:
        # Drop only databases this invocation successfully created, even on failure.
        cleanup_failed = False
        for db in reversed(created):
            try:
                run("dropdb", "-w", "-U", USER, db)
            except (OSError, subprocess.SubprocessError):
                cleanup_failed = True
                print("Could not remove synthetic test database:", db)
        if cleanup_failed:
            raise RuntimeError("synthetic database cleanup failed")
