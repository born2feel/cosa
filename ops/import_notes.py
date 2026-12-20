"""Stage selected Markdown or text as pending memory. No automatic approvals."""
import argparse
import os
from pathlib import Path
import re
import sys
from urllib.parse import quote
import requests

LIMIT = 24_000
SECRET = re.compile(r"(?i)(BEGIN [ A-Z]*PRIVATE KEY|gh[pousr]_|github_pat_|\d{7,}:[\w-]{30,}|(?:api[_-]?key|token|secret|password)\s*[:=])")


def chunks(name, data):
    if len(data) > LIMIT or Path(name).suffix.lower() not in {".md", ".txt"}:
        raise ValueError("only small Markdown or plain text")
    body = data.decode("utf-8-sig").strip()
    if not body or "\0" in body or SECRET.search(body) or SECRET.search(name):
        raise ValueError("empty, binary or possibly sensitive input")
    return [f"{Path(name).name[:120]} (part {1 + i // 1800})\n{body[i:i+1800]}"
            for i in range(0, len(body), 1800)]


def source(client, args):
    if not args.github:
        path = Path(args.document)
        if path.is_symlink() or not path.is_file():
            raise ValueError("select a regular file")
        with path.open("rb") as file:
            return file.read(LIMIT + 1)
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", args.github) or not all(
            re.fullmatch(r"[\w. -]+", part) and part not in {".", ".."}
            for part in (args.github + "/" + args.document).split("/")):
        raise ValueError("invalid GitHub source")
    url = f"https://api.github.com/repos/{args.github}/contents/{quote(args.document)}"
    with client.get(url, headers={"Accept": "application/vnd.github.raw+json"}, stream=True,
                    allow_redirects=False, timeout=(3, 15)) as response:
        if response.status_code != 200:
            raise ValueError("public document not available")
        return response.raw.read(LIMIT + 1, decode_content=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("document")
    parser.add_argument("--github", help="public owner/repo to read")
    parser.add_argument("--submit", action="store_true")
    parser.add_argument("--port", type=int, default=8100)
    args = parser.parse_args()
    with requests.Session() as client:
        client.trust_env = False
        parts = chunks(args.document, source(client, args))
        if not args.submit:
            print("Dry run. Pending saves:", len(parts))
            return
        for part in parts:
            response = client.post(f"http://127.0.0.1:{args.port}/jobs",
                                   headers={"X-COSA-Admin": os.environ["COSA_ADMIN_KEY"]},
                                   json={"message": part, "save": True}, timeout=5, allow_redirects=False)
            if response.status_code != 200:
                raise ValueError("submission rejected")
            print("Pending job", int(response.json()["id"]))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, requests.RequestException):
        sys.exit("Import stopped. Check pending jobs before retrying.")
