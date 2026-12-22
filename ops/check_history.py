"""Offline checks. Report blob, path and rule only. No file contents."""
import hashlib
import re
import subprocess
import sys
from pathlib import PurePosixPath

RULES = {
    "telegram": rb"\b\d{7,12}:[A-Za-z0-9_-]{32,}",
    "provider-token": rb"\b(?:github_pat_|gh[pousr]_|sk-|xox[baprs]-|AKIA)[\w-]{16,}",
    "pem": rb"-{5}BEGIN [A-Z ]*PRIVATE KEY-{5}",
    "credential URL": rb"https?://[^/\s:@]+:[^/\s]+@|postgres(?:ql)?://[^/\s]+@",
    "personal path": rb"(?i)(?:[a-z]:[\\/]+Users[\\/]+|/home/[\w.-]+/)",
    "personal mail": rb"[\w.+-]+@(?:gmail|yandex|mail|outlook)\.[a-z]+",
    "credential assignment": rb"""(?i)(?:api[_-]?key|password|webhook_secret|bot_token)\s*[:=]\s*['"][\w./+-]{18,}['"]""",
}
FORBIDDEN = {".zip", ".key", ".pem", ".dump", ".gpg", ".sqlite", ".bak", ".tar", ".log"}


# Reviewed capture from an isolated demo. Any replacement must be reviewed again.
REVIEWED_IMAGES = {
    "docs/console.png": "dac93cf7030cc77a7e83ba1784e16f7e6f50b0bb2f3b1ddb595fc985b1fe2e31",
}


def git(*args):
    return subprocess.check_output(["git", *args])


def main():
    count = 0
    found = 0
    for row in git("rev-list", "--objects", "--all").splitlines():
        oid, _, raw = row.partition(b" ")
        if not raw or git("cat-file", "-t", oid.decode()).strip() != b"blob":
            continue
        name = PurePosixPath(raw.decode())
        count += 1
        content = git("cat-file", "blob", oid.decode())
        flags = [label for label, rx in RULES.items() if re.search(rx, content)]
        if name.suffix in FORBIDDEN or (name.name.startswith(".env") and name.name != ".env.example"):
            flags.append("forbidden file")
        if b"\0" in content and REVIEWED_IMAGES.get(str(name)) != hashlib.sha256(content).hexdigest():
            flags.append("binary")
        for ip in re.findall(rb"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])", content):
            if ip not in (b"127.0.0.1", b"0.0.0.0"):
                flags.append("review IP")
        if flags:
            print(oid[:10].decode(), name, sorted(set(flags)))
            found += 1
    print(f"Scanned {count} distinct historical blobs, {found} flagged")
    return int(bool(found))


if __name__ == "__main__":
    sys.exit(main())
