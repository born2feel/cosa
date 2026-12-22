"""Start an isolated PostgreSQL cluster for a real Rust memory test. Requires psycopg 3."""
import os
from pathlib import Path
import secrets
import socket
import subprocess
import tempfile
import time
import psycopg
from memory_contract import contract


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def run(tmp):
    pg = Path(os.environ["PG_BIN"])
    dbport, apiport = port(), port()
    key, password = secrets.token_hex(32), secrets.token_hex(32)
    data = tmp / "db"
    pw = tmp / "pw"
    pw.write_text(password + "\n")
    subprocess.run([pg / "initdb", "-D", data, "-U", "tester", "--pwfile", pw,
                    "-A", "scram-sha-256", "-E", "UTF8", "--locale=C"], check=True)
    pw.unlink()
    # This test only uses TCP. Never create a socket in the host's shared directory.
    if os.name == "posix":
        with (data / "postgresql.conf").open("a", encoding="ascii") as config:
            config.write("\nunix_socket_directories = ''\n")
    subprocess.run([pg / "pg_ctl", "-D", data, "-l", tmp / "server.log",
                    "-o", f"-h 127.0.0.1 -p {dbport}", "-w", "start"], check=True)
    try:
        with psycopg.connect(host="127.0.0.1", port=dbport, user="tester",
                             password=password, dbname="postgres") as conn:
            conn.execute(Path("memory/schema.sql").read_text())
        env = dict(os.environ, DB_HOST="127.0.0.1", DB_PORT=str(dbport), DB_USER="tester",
                   DB_NAME="postgres", DB_PASSWORD=password, MEMORY_PORT=str(apiport), MEMORY_API_KEY=key)
        exe = Path("target/debug") / ("cosa-memory.exe" if os.name == "nt" else "cosa-memory")
        p = subprocess.Popen([exe.resolve()], env=env, cwd=tmp)
        try:
            for _ in range(100):
                if p.poll() is not None:
                    raise RuntimeError("Memory stopped")
                try:
                    with socket.create_connection(("127.0.0.1", apiport), .2):
                        break
                except OSError:
                    time.sleep(.05)
            contract(apiport, key)
        finally:
            p.terminate()
            p.wait(10)
    finally:
        subprocess.run([pg / "pg_ctl", "-D", data, "-m", "fast", "-w", "stop"], check=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        run(Path(work))
