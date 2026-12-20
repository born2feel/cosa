"""Run as cosa from the packaged .pyz. Uses sudo only for system files and units."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

APP = Path("/opt/cosa/services/telegram")
LIVE = APP / "gateway.py"
PYTHON = APP / ".venv/bin/python3"
OPS = Path("/opt/cosa/ops-v03")
UNIT = Path("/etc/systemd/system/cosa-warmup.service")
BACKUP = Path("/var/backups/cosa-v03-before")
OLD = "8431f99bf500cf050cb82f410517e0a43bdb0858ed26f4093c89f7359bccc915"
SERVICE = "cosa-telegram.service"
FILES = ("gateway.py", "test_gateway.py", "test_http.py", "test_ops.py",
         "ops/cosa_ops.py", "ops/audit_workflow.py", "ops/cosa-warmup.service")


def run(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.DEVNULL, timeout=200).strip()


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def active():
    return run("systemctl", "is-active", SERVICE) == "active"


def check_api():
    http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for url, expected in (("http://127.0.0.1:5678/healthz", 200),
                          ("http://127.0.0.1:11434/api/ps", 200),
                          ("http://127.0.0.1:8090/health", 401)):
        try:
            with http.open(url, timeout=5) as response:
                status = response.status
        except urllib.error.HTTPError as error:
            status = error.code
        require(status == expected, f"{url}: HTTP {status}, expected {expected}")
        print(url, status)


def preflight(stage):
    require(LIVE.is_file() and not LIVE.is_symlink() and digest(LIVE) == OLD,
            "Gateway differs from audited VPS version. Stopped.")
    require(active(), "Gateway inactive")
    pid = int(run("systemctl", "show", SERVICE, "-p", "MainPID", "--value"))
    args = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    cwd = Path(f"/proc/{pid}/cwd").resolve()
    require(any((cwd / os.fsdecode(arg)).resolve() == LIVE for arg in args if arg.endswith(b"gateway.py")),
            "Cannot confirm running gateway path")
    require(run("systemctl", "is-active", "ollama") == "active", "Ollama inactive")
    state = subprocess.run(["systemctl", "show", UNIT.name, "-p", "LoadState", "--value"],
                           capture_output=True, text=True, timeout=10)
    require(state.stdout.strip() == "not-found",
            "Existing warmup unit needs review")
    for path in (OPS, UNIT, BACKUP):
        require(not os.path.lexists(path), f"Existing path: {path}")
    check_api()
    run(PYTHON, "-B", "-c", "import requests, dotenv")
    subprocess.run([PYTHON, "-B", "-m", "unittest", "-q", "test_gateway", "test_http", "test_ops"],
                   cwd=stage, check=True, timeout=90)
    print("Preflight OK", flush=True)


def swap(source):
    scratch = Path(run("sudo", "mktemp", "-d", APP / ".v03-XXXXXXXX"))
    new = scratch / "gateway.py"
    run("sudo", "cp", "-a", BACKUP / "gateway.py", new)
    run("sudo", "cp", "--", source, new)
    run("sudo", "cmp", source, new)
    run("sudo", "mv", "-T", new, LIVE)
    run("sudo", "rmdir", scratch)
    run("sudo", "systemctl", "restart", SERVICE)
    pid = run("systemctl", "show", SERVICE, "-p", "MainPID", "--value")
    time.sleep(9)
    require(active() and pid != "0" and pid == run("systemctl", "show", SERVICE, "-p", "MainPID", "--value"),
            "Unstable Gateway process")


def undo(stage, *, restore_gateway=True, restore_unit=True, restore_ops=True):
    require(run("sudo", "sha256sum", BACKUP / "gateway.py").split()[0] == OLD, "Backup mismatch")
    if restore_gateway and digest(LIVE) != OLD:
        require(digest(LIVE) == digest(stage / "gateway.py"), "Gateway changed since install")
        swap(BACKUP / "gateway.py")
    if restore_unit and UNIT.exists():
        run("sudo", "cmp", UNIT, stage / "ops" / UNIT.name)
        run("sudo", "systemctl", "disable", "--now", UNIT.name)
        run("sudo", "mv", "-T", UNIT, BACKUP / UNIT.name)
        run("sudo", "systemctl", "daemon-reload")
    if restore_ops and OPS.exists():
        script = OPS / "cosa_ops.py"
        if script.exists():
            run("sudo", "cmp", script, stage / "ops" / script.name)
            run("sudo", "mv", "-T", script, BACKUP / script.name)
        run("sudo", "rmdir", OPS)
    require(active() and digest(LIVE) == OLD, "Check Gateway after rollback")
    print("Rollback OK. Backup retained:", BACKUP)


def install(stage):
    run("sudo", "mkdir", "-m", "0700", BACKUP)
    run("sudo", "cp", "-a", LIVE, BACKUP / "gateway.py")
    require(run("sudo", "sha256sum", BACKUP / "gateway.py").split()[0] == OLD, "Backup mismatch")
    print("Verified backup:", BACKUP, flush=True)
    made_ops = made_unit = switching = False
    try:
        run("sudo", "mkdir", "-m", "0755", OPS)
        made_ops = True
        run("sudo", "install", "-m", "0644", stage / "ops/cosa_ops.py", OPS / "cosa_ops.py")
        require(not os.path.lexists(UNIT), "Unit appeared during install")
        run("sudo", "install", "-m", "0644", stage / "ops" / UNIT.name, UNIT)
        made_unit = True
        run("sudo", "systemd-analyze", "verify", UNIT)
        run("sudo", "systemctl", "daemon-reload")
        run("sudo", "systemctl", "enable", "--now", UNIT.name)
        require(run("systemctl", "show", UNIT.name, "-p", "Result", "--value") == "success",
                "Warmup failed")
        require(digest(LIVE) == OLD, "Gateway changed during install")
        switching = True
        swap(stage / "gateway.py")
        check_api()
        require(digest(LIVE) == digest(stage / "gateway.py"), "Installed file mismatch")
    except (Exception, KeyboardInterrupt):
        print("Install failed, attempting rollback", flush=True)
        undo(stage, restore_gateway=switching, restore_unit=made_unit, restore_ops=made_ops)
        raise
    print("Installed COSA Gateway v0.3-rc and warmup. Check /metrics and /model.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("check", "install", "rollback"), nargs="?", default="check")
    args = parser.parse_args()
    require(sys.platform == "linux" and os.geteuid() != 0, "Run on Ubuntu as cosa, without sudo")
    with tempfile.TemporaryDirectory() as folder:
        stage = Path(folder)
        with zipfile.ZipFile(sys.argv[0]) as archive:
            for name in FILES:
                archive.extract(name, stage)
        if args.action != "rollback":
            preflight(stage)
        if args.action != "check":
            subprocess.run(["sudo", "-v"], check=True)
            if args.action == "install":
                install(stage)
            else:
                undo(stage)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(f"Command failed ({error.returncode}): {' '.join(map(str, error.cmd[:3]))}")
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        sys.exit(str(error))
