import time
import unittest
from unittest.mock import Mock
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

    def test_escaped_surrogate_is_safe(self):
        self.assertEqual(list(gateway.split_text("x\ud800")), ["x�"])
