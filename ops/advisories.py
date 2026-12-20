"""Query OSV with registry names and pinned versions only. Fail closed on errors."""
import json
from pathlib import Path
import tomllib
from urllib.request import Request, urlopen


def packages():
    lock = tomllib.loads(Path("Cargo.lock").read_text(encoding="utf-8"))
    for pkg in lock["package"]:
        if pkg.get("source", "").startswith("registry+"):
            yield "crates.io", pkg["name"], pkg["version"]
    for line in Path("requirements.txt").read_text().splitlines():
        if line.strip():
            name, version = line.split("==")
            yield "PyPI", name, version


def main():
    entries = list(packages())
    count = 0
    for offset in range(0, len(entries), 100):
        batch = entries[offset:offset + 100]
        queries = [{"package": {"ecosystem": e, "name": n}, "version": v} for e, n, v in batch]
        request = Request("https://api.osv.dev/v1/querybatch", json.dumps({"queries": queries}).encode(),
                          {"Content-Type": "application/json"})
        with urlopen(request, timeout=30) as response:
            results = json.load(response)["results"]
        for package, row in zip(batch, results, strict=True):
            if row.get("next_page_token"):
                raise RuntimeError("Incomplete OSV result")
            for item in row.get("vulns", []):
                print(*package, item["id"])
                count += 1
    print(f"OSV packages={len(entries)} findings={count}")
    return int(count > 0)


if __name__ == "__main__":
    raise SystemExit(main())
