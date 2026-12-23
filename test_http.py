import gzip
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import gateway
from gateway import Api, RemoteError, RemoteTimeout


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.received.append((self.client_address, self.path, data))
        status, result, *encoding = self.server.results.pop(0)
        body = result if isinstance(result, bytes) else json.dumps(result).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        if encoding:
            self.send_header("Content-Encoding", encoding[0])
        self.end_headers()
        self.wfile.write(body)


class HTTPTests(unittest.TestCase):
    def test_pool_rate_limit_and_webhook(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.received = []
        ok = {"ok": True, "result": True}
        server.results = [(429, {"parameters": {"retry_after": 1}}), (200, ok),
                          (200, ok), (200, {"output": "answer"})]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        api = Api("dummy", "test")
        api.telegram_url = f"http://127.0.0.1:{server.server_port}"
        with patch.object(gateway, "_clients", threading.local()), patch.dict(
            "os.environ", {"NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}
        ), patch.object(gateway, "WEBHOOK_URL", api.telegram_url + "/hook"):
            with patch.object(gateway.time, "sleep") as sleep:
                api.send(42, "one")
                sleep.assert_called_once_with(1)
            api.send(42, "two")
            self.assertEqual(api.ask("question", 42), "answer")
            for local in (True, False):
                gateway.client(local).close()
        self.assertEqual(server.received[0][0], server.received[2][0])
        self.assertEqual(server.received[3][2], {"message": "question", "user_id": "42"})

    def test_bounded_decompressed_response_and_recovery(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.received = []
        oversized = json.dumps({"output": "x" * gateway.RESPONSE_LIMIT}).encode()
        server.results = [(200, gzip.compress(oversized), "gzip"),
                          (200, b'{"incomplete":'),
                          (200, {"output": "next"})]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}"
        with patch.object(gateway, "_clients", threading.local()):
            try:
                with self.assertRaisesRegex(RemoteError, "слишком большой ответ"):
                    gateway.request_json("POST", url, (2, 2), local=True, json={})
                with self.assertRaisesRegex(RemoteError, "некорректный JSON"):
                    gateway.request_json("POST", url, (2, 2), local=True, json={})
                self.assertEqual(gateway.request_json("POST", url, (2, 2), local=True, json={}),
                                 {"output": "next"})
            finally:
                gateway.client(True).close()

    def test_no_retry_on_ambiguous_delivery(self):
        api = Api("dummy", "test")
        with patch.object(api, "telegram", side_effect=RemoteTimeout("таймаут")) as send:
            with self.assertRaises(RemoteError):
                api.send(42, "test")
            self.assertEqual(send.call_count, 1)
