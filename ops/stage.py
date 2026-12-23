"""Run from an extracted git archive. Linux only. Never starts Telegram."""
from pathlib import Path
import json
import os
import secrets
import shutil
import socket
import subprocess as sp
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / ".env.stage"
PROJECT = "cosa-stage"
DOCKER = ["sudo", "docker"]
COMPOSE = [*DOCKER, "compose", "--project-name", PROJECT, "--env-file", str(ENV), "-f", str(ROOT / "compose.yaml")]
PORTS = (15439, 18090, 18100, 15678, 18088, 18434)
KEYS = ("STAGE_DB_PASSWORD", "COSA_WEBHOOK_SECRET", "COSA_ADMIN_KEY", "MEMORY_API_KEY")


def run(args, capture=False, timeout=120):
    return sp.run(args, check=True, timeout=timeout, text=True, stdout=sp.PIPE if capture else None).stdout


def compose(*args, **kwargs):
    return run([*COMPOSE, *args], **kwargs)


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def prepare():
    require(not os.path.lexists(ENV), "Existing stage config. Use check or down.")
    require(shutil.disk_usage(ROOT).free > 6 * 1024**3, "Insufficient free space")
    for port in PORTS:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", port))
    existing = run([*DOCKER, "ps", "-aq", "--filter", f"label=com.docker.compose.project={PROJECT}"], True)
    volumes = run([*DOCKER, "volume", "ls", "-q"], True).splitlines()
    networks = run([*DOCKER, "network", "ls", "--format", "{{.Name}}"], True).splitlines()
    images = run([*DOCKER, "images", "-q", "cosa-local-stage:rc"], True)
    require(not existing.strip() and not images.strip() and PROJECT + "_pg" not in volumes
            and PROJECT + "_default" not in networks, "Existing stage resources. No changes.")
    fd = os.open(ENV, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as f:
        for key in KEYS:
            f.write(key + "=" + secrets.token_hex(32) + "\n")


def smoke():
    keys = dict(row.split("=", 1) for row in ENV.read_text().splitlines())
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    def api(path, payload=None):
        headers = {"X-COSA-Admin": keys["COSA_ADMIN_KEY"]} if payload is None else {
            "X-COSA-Secret": keys["COSA_WEBHOOK_SECRET"], "Content-Type": "application/json"}
        req = urllib.request.Request("http://127.0.0.1:18100" + path,
            None if payload is None else json.dumps(payload).encode(), headers)
        with client.open(req, timeout=10) as response:
            return json.load(response)
    for _ in range(25):
        try:
            status = api("/health")
            if status.get("memory") is True:
                break
        except OSError:
            pass
        time.sleep(1)
    else:
        raise RuntimeError("stage memory not ready")
    print("stage health", {k: status.get(k) is True for k in ("ollama", "memory", "n8n")})
    require(status.get("n8n") is False and status.get("ollama") is False,
            "unexpected connection to an external integration")
    data = api("/webhook/cosa-telegram", {"message": "137 * 249", "user_id": "42"})
    require(data.get("output") == "34113" and data.get("route") == "calculator", "bad calculator")
    print("stage calculator OK")
    sys.path.insert(0, str(ROOT / "tests"))
    from memory_contract import contract
    contract(18090, keys["MEMORY_API_KEY"])


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def start():
    try:
        compose("up", "--no-build", "-d", timeout=600)
        smoke()
    except (Exception, KeyboardInterrupt):
        print("Stopping only the staging project. Database volume retained.")
        compose("down")
        raise


def main(action):
    require(sys.platform == "linux" and os.getuid() != 0, "run as unprivileged Linux user")
    require(action in ("install", "check", "down", "up", "restore-test"), "unknown action")
    os.chdir(ROOT)
    os.umask(0o077)
    run(["sudo", "-v"])
    run([*DOCKER, "compose", "version"])
    if action == "install":
        prepare()
        (ROOT / "memory/schema.sql").chmod(0o644)
    require(ENV.is_file() and not ENV.is_symlink() and ENV.stat().st_mode & 0o077 == 0, "invalid stage config")
    compose("config", "--quiet")
    if action == "down":
        compose("down")
        return
    if action == "restore-test":
        # Check the authenticated stage before touching any synthetic database.
        smoke()
        sys.path.insert(0, str(ROOT / "tests"))
        from restore_contract import restore_contract
        restore_contract(COMPOSE, ROOT / "memory/schema.sql")
        return
    if action == "install":
        compose("build", "api", timeout=3600)
    if action in ("install", "up"):
        start()
    else:
        smoke()
    compose("ps")


if __name__ == "__main__":
    try:
        main(sys.argv[1] if len(sys.argv) == 2 else "check")
    except Exception as error:
        print("Stage failed:", str(error) if type(error) is RuntimeError else type(error).__name__)
        sys.exit(1)
