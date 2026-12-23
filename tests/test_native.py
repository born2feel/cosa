"""Integration tests using the compiled server and isolated HTTP peers."""
import concurrent.futures
import http.server
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import threading
import time
import unittest
import urllib.error
import urllib.request

HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))
BIN = Path("target/debug") / ("cosa.exe" if os.name == "nt" else "cosa")


class OfflineDemo(unittest.TestCase):
    def test_demo_ignores_live_settings_and_needs_no_listener(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("COSA_", "TELEGRAM_"))}
        env["COSA_LISTEN"] = "invalid"
        result = json.loads(subprocess.check_output([BIN, "demo"], env=env, timeout=10))
        self.assertEqual((result["route"], result["output"]), ("calculator", "34113"))


class Peer(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path in ("/api/tags", "/healthz", "/health") and self.server.health_barrier:
            try:
                self.server.health_barrier.wait(timeout=2.5)
            except threading.BrokenBarrierError:
                self.answer({"status": "failed"})
                return
        if self.path.startswith("/search?"):
            self.answer({"results": [{"url": "https://example.org", "content": "source"}]})
        elif self.path == "/memories/42":
            self.answer([{"content": "embedded sample"}])
        elif self.path.startswith("/memories/42/search?"):
            self.answer({"memories": [{"content": "example"}]})
        else:
            self.answer({"status": "online" if self.path == "/health" else "ok", "models": []})

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/memories":
            if data["content"] == "invalid confirmation":
                self.answer({"id": 7, "status": "error"})
                return
            self.server.saved.append(data)
            self.answer({"id": 7, "status": "saved"})
        elif self.path == "/api/chat":
            if data["messages"][-1]["content"] == "hold":
                self.server.started.set()
                self.server.release.wait(8)
            content = ("x" * 1048576 if data["messages"][-1]["content"] == "oversized"
                       else "reply")
            self.answer({"message": {"content": content}, "done": True})
        elif self.path == "/api/embed":
            self.answer({"embeddings": [[1.0, 0.5] for _ in data["input"]]})
        else:
            self.answer({"output": "workflow"})

    def answer(self, value):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(value).encode())


class Native(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.peer = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Peer)
        cls.peer.saved = []
        cls.peer.health_barrier = None
        cls.peer.release, cls.peer.started = threading.Event(), threading.Event()
        threading.Thread(target=cls.peer.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.peer.server_close)
        cls.addClassCleanup(cls.peer.shutdown)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            addr = f"127.0.0.1:{sock.getsockname()[1]}"
        cls.base = "http://" + addr
        cls.secret, cls.admin = secrets.token_hex(24), secrets.token_hex(24)
        target = f"127.0.0.1:{cls.peer.server_port}"
        cls.env = dict(os.environ, COSA_LISTEN=addr, TELEGRAM_ALLOWED_USER_ID="42",
                       COSA_WEBHOOK_SECRET=cls.secret, COSA_ADMIN_KEY=cls.admin,
                       MEMORY_API_KEY=secrets.token_hex(24), COSA_MEMORY=target,
                       COSA_MODELS="a,b", COSA_EMBED_MODEL="test", COSA_OLLAMA=target,
                       COSA_SEARCH=target, COSA_N8N=target)
        cls.proc = subprocess.Popen([BIN, "serve"], env=cls.env)
        cls.addClassCleanup(cls.proc.wait, 8)
        cls.addClassCleanup(cls.proc.terminate)
        for _ in range(100):
            try:
                with socket.create_connection(("127.0.0.1", int(addr.split(":")[1])), 0.2):
                    return
            except OSError:
                time.sleep(.05)
        raise RuntimeError("native startup failed")

    def call(self, path, payload=None, admin=True, expected=200):
        headers = {"Content-Type": "application/json"}
        if admin is not None:
            headers.update({"X-COSA-Admin": self.admin} if admin else {"X-COSA-Secret": self.secret})
        req = urllib.request.Request(self.base + path, None if payload is None else json.dumps(payload).encode(), headers)
        try:
            with HTTP.open(req, timeout=10) as r:
                self.assertEqual(r.status, expected)
                return json.load(r)
        except urllib.error.HTTPError as e:
            with e:
                self.assertEqual(e.code, expected)

    def ask(self, message, user="42", expected=200, model=None):
        return self.call("/webhook/cosa-telegram", {"message": message, "user_id": user, "model": model}, False, expected)

    def test_roles(self):
        self.call("/jobs", admin=False, expected=401)
        self.call("/metrics", admin=None, expected=401)
        self.call("/webhook/cosa-telegram", {}, True, 401)
        self.ask("hello", "43", 403)
        self.ask("hello", model="bad", expected=422)
        self.ask("x" * 40000, expected=413)

    def test_telegram_readiness_is_scoped(self):
        path = "/webhook/cosa-telegram"
        self.call(path, admin=None, expected=401)
        self.call(path, admin=True, expected=401)
        self.assertEqual(self.call(path, admin=False), {"status": "ok"})

    def test_console_serves_only_static_assets_without_a_key(self):
        for path, kind in [("/", "text/html"), ("/console.js", "text/javascript"), ("/console.css", "text/css")]:
            with HTTP.open(self.base + path, timeout=5) as response:
                self.assertEqual(response.headers.get_content_type(), kind)
                body = response.read().decode()
                for key in (self.admin, self.secret, self.env["MEMORY_API_KEY"]):
                    self.assertNotIn(key, body)
                if path == "/":
                    self.assertNotIn("unsafe-inline", response.headers["Content-Security-Policy"])
        self.call("/ask", {"message": "hello"}, admin=None, expected=401)
        self.call("/ask", {"message": "hello", "user_id": "42"}, expected=422)
        self.assertEqual(self.call("/ask", {"message": "2+3"})["output"], "5")

    def test_local_greetings(self):
        self.assertEqual(self.ask("Hello!")["output"], "Hello! How can I help?")
        self.assertEqual(self.ask("Привет!")["output"], "Привет! Чем могу помочь?")

    def test_agents(self):
        for query, route in [("review: fn a(){}", "review"), ("security: snippet", "security"),
                             ("research: facts", "research"), ("ask: example", "knowledge"),
                             ("audit: example", "audit"), ("tool: words two words", "words"), ("monitor:", "monitor"), ("recall: example", "recall"), ("n8n: test", "workflow")]:
            self.assertEqual(self.ask(query, model="b")["route"], route)
        self.assertTrue(all(self.call("/health").values()))

    def test_health_probes_run_concurrently(self):
        self.peer.health_barrier = threading.Barrier(3)
        try:
            self.assertTrue(all(self.call("/health").values()))
        finally:
            self.peer.health_barrier = None

    def test_oversized_upstream_is_bad_gateway(self):
        self.ask("oversized", expected=502)
        self.assertEqual(self.ask("2+3")["output"], "5")

    def test_unconfirmed_save_is_not_reported_as_done(self):
        task = self.call("/jobs", {"message": "invalid confirmation", "save": True})
        self.call("/decide", dict(task, approve=True))
        for _ in range(50):
            job = next(j for j in self.call("/jobs")["jobs"] if j["id"] == task["id"])
            if job["status"] == "failed":
                self.assertEqual(job["output"], {"error": "save unconfirmed"})
                return
            time.sleep(.1)
        self.fail("invalid save confirmation did not fail the job")

    def test_generation_does_not_block_tools(self):
        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.ask, "hold")
            try:
                self.assertTrue(self.peer.started.wait(3))
                self.ask("more", expected=429)
                self.assertEqual(self.ask("137 × 249")["output"], "34113")
                self.assertTrue(self.call("/metrics")["active"])
            finally:
                self.peer.release.set()
            self.assertEqual(future.result()["output"], "reply")

    def test_cli(self):
        result = subprocess.check_output([BIN, "ask", "2+3"], env=self.env)
        self.assertEqual(json.loads(result)["output"], "5")

    def test_cli_stdin(self):
        response = subprocess.check_output([BIN, "ask", "-"], input=b"tool: words one two\n", env=self.env)
        self.assertEqual(json.loads(response)["output"], "2")

    def test_approval(self):
        task = self.call("/jobs", {"message": "sample", "save": True})
        self.assertEqual(self.call("/jobs")["jobs"][-1]["status"], "pending")
        self.assertFalse(self.peer.saved)
        decision = dict(task, approve=True)
        self.call("/decide", decision)
        self.call("/decide", decision, expected=422)
        for _ in range(50):
            if self.peer.saved:
                break
            time.sleep(.1)
        self.assertEqual(self.peer.saved, [{"user_id": "42", "content": "sample"}])
