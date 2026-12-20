"""Black-box checks for an isolated database containing only synthetic test data."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import secrets
from urllib.error import HTTPError
from urllib.request import Request, build_opener, ProxyHandler

client = build_opener(ProxyHandler({}))


def contract(port, key):
    owner = "test-" + secrets.token_hex(8)
    other = owner + "-other"

    def request(method, path, status, data=None, auth=True):
        req = Request(f"http://127.0.0.1:{int(port)}{path}",
                      None if data is None else json.dumps(data).encode(),
                      {"Content-Type": "application/json", "X-COSA-Memory-Key": key if auth else "wrong"},
                      method=method)
        try:
            response = client.open(req, timeout=8)
        except HTTPError as exc:
            response = exc
        with response:
            if response.status not in status:
                raise RuntimeError(f"Unexpected memory status {response.status}")
            return json.load(response)

    request("GET", "/health", [401], auth=False)
    request("GET", "/health", [200])
    row = {"user_id": owner, "content": "COSA sample %_"}
    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(lambda _: request("POST", "/memories", [200, 201], row), range(4)))
    ids = {r["id"] for r in rows}
    if len(ids) != 1 or sum(r["status"] == "saved" for r in rows) != 1:
        raise RuntimeError("Concurrent insert duplicated")
    pk = ids.pop()
    path = f"/memories/{owner}/{pk}"
    request("PATCH", f"/memories/{other}/{pk}", [404], {"content": "wrong owner"})
    request("DELETE", f"/memories/{other}/{pk}", [404])
    if request("GET", f"/memories/{owner}/search?q=%25_", [200])["count"] != 1:
        raise RuntimeError("Literal query failed")
    request("PATCH", path, [200], {"content": "updated"})
    if request("GET", f"/memories/{owner}", [200])[0]["content"] != "updated":
        raise RuntimeError("Update failed")
    request("DELETE", path, [200])
    request("DELETE", path, [404])
    print("Memory contract OK")


if __name__ == "__main__":
    if os.getenv("COSA_TEST_DATABASE") != "isolated":
        raise SystemExit("Requires isolated test database")
    contract(os.environ["MEMORY_PORT"], os.environ["MEMORY_API_KEY"])
