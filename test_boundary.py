import time
import unittest
from unittest.mock import Mock, patch
import gateway
from test_gateway import update


class BoundaryTests(unittest.TestCase):
    def test_reject_mismatched_chat_and_invalid_ids(self):
        api = Mock()
        bot = gateway.Gateway(api, 42)
        for field, value in (("id", 123), ("id", True)):
            event = update(1, "/start")
            event["message"]["chat"][field] = value
            bot.handle_update(event, time.monotonic())
        bot.handle_update(update(2, "/start", message_id=0), time.monotonic())
        api.send.assert_not_called()

    def test_native_is_opt_in(self):
        with patch.object(gateway, "request_json", return_value={"output": "ok"}) as post:
            for mode, port in (("n8n", 5678), ("native", 8100)):
                self.assertEqual(gateway.Api("test", "mock", mode).ask("q", 42), "ok")
                self.assertEqual(post.call_args.args[1], f"http://127.0.0.1:{port}/webhook/cosa-telegram")
                self.assertEqual(post.call_args.kwargs["json"], {"message": "q", "user_id": "42"})

    def test_escaped_surrogate_is_safe(self):
        self.assertEqual(list(gateway.split_text("x\ud800")), ["x�"])

    def test_native_status_uses_the_same_listener_as_ask(self):
        api = gateway.Api("dummy", "mock", "native", listen="[::1]:18100",
                          ollama="127.0.0.1:12345", model="small")
        models = {"models": [{"name": "small:latest", "context_length": 4096}]}
        with patch.object(gateway, "request_json",
                          side_effect=[{"status": "ok"}, models, models, {"output": "ok"}]) as http:
            self.assertIn("Rust API: доступен", api.status())
            self.assertIn("small:latest в RAM", api.model())
            self.assertEqual(api.ask("test", 42), "ok")
        check, tags, ps, ask = http.call_args_list
        self.assertEqual(check.args[1], "http://[::1]:18100/webhook/cosa-telegram")
        self.assertEqual(check.args[1], ask.args[1])
        self.assertEqual(check.kwargs["headers"], {"X-COSA-Secret": "mock"})
        self.assertEqual(tags.args[1], "http://127.0.0.1:12345/api/tags")
        self.assertEqual(ps.args[1], "http://127.0.0.1:12345/api/ps")
        self.assertFalse(tags.kwargs.get("headers"))
        self.assertFalse(ps.kwargs.get("headers"))

    def test_only_local_numeric_endpoints(self):
        for addr in ("0.0.0.0:8100", "[::]:8100", "example.org:8100",
                     "127.0.0.1:0", "127.0.0.1:8100/path", "127.0.0.1:65536"):
            with self.subTest(addr=addr), self.assertRaises(ValueError):
                gateway.Api("dummy", "mock", "native", listen=addr)
