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
