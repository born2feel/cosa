import json
import logging
import signal
import time
import unittest
from queue import Empty, Queue
from threading import Event
from unittest.mock import patch

import requests

import gateway

USER = 42
TOKEN = "test-token-do-not-log"
SECRET = "test-secret-do-not-log"


def update(number, text, *, user=USER, chat_type="private", message_id=None):
    return {
        "update_id": number,
        "message": {
            "message_id": number if message_id is None else message_id,
            "from": {"id": user},
            "chat": {"id": USER, "type": chat_type},
            "text": text,
        },
    }


class FakeServices:
    def __init__(self):
        self.batches = Queue()
        self.calls = Queue()
        self.answers = Queue()
        self.ai_started = Queue()
        self.offsets = Queue()
        self.messages = Queue()
        self.poll_error = None
        self.poll_failed = Event()
        self.n8n_health = {"status": "ok"}
        self.ollama_health = {"models": []}

    def request(self, method, url, **kwargs):
        self.calls.put((method, url, kwargs))
        self.assert_transport(kwargs)
        if url.endswith("/getUpdates"):
            self.offsets.put(kwargs["json"].get("offset"))
            error, self.poll_error = self.poll_error, None
            if error is not None:
                self.poll_failed.set()
                raise error
            try:
                result = self.batches.get(timeout=0.025)
            except Empty:
                result = []
        elif url.endswith("/sendMessage"):
            self.messages.put(kwargs["json"])
            result = True
        elif url.endswith("/sendChatAction"):
            result = True
        elif url == gateway.WEBHOOK_URL:
            self.ai_started.put(kwargs["json"]["message"])
            result = self.answers.get(timeout=5)
            if isinstance(result, Exception):
                raise result
            return self.response(result)
        elif url.endswith("/healthz"):
            return self.response(self.n8n_health)
        elif url == gateway.OLLAMA_URL:
            return self.response(self.ollama_health)
        else:
            raise AssertionError("unexpected URL")
        return self.response({"ok": True, "result": result})

    @staticmethod
    def assert_transport(kwargs):
        if kwargs["allow_redirects"] is not False or not kwargs["timeout"]:
            raise AssertionError("missing HTTP safety defaults")

    @staticmethod
    def response(value):
        status, value = value if isinstance(value, tuple) else (200, value)
        response = requests.Response()
        response.status_code = status
        response._content = value if isinstance(value, bytes) else json.dumps(value).encode()
        response._content_consumed = True
        return response


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.services = FakeServices()
        self.api = gateway.Api(TOKEN, SECRET)
        self.bot = gateway.Gateway(self.api, USER)
        self.addCleanup(self.bot.close)
        mock = patch.object(requests.Session, "request", side_effect=self.services.request)
        self.addCleanup(mock.stop)
        mock.start()
        self.bot.start()
        # Unblock worker requests even if an assertion fails before supplying a result.
        self.addCleanup(self.release_worker)

    def release_worker(self):
        self.bot.stop.set()
        self.services.answers.put({"output": "cleanup"})
        with self.bot.work:
            self.bot.work.notify_all()
        for thread in self.bot.threads:
            thread.join(2)

    def text(self):
        return self.services.messages.get(timeout=2)["text"]

    def send(self, *updates):
        self.services.batches.put(list(updates))

    def wait_offset(self, expected):
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if self.services.offsets.get(timeout=2) == expected:
                return
        self.fail(f"Offset {expected} never reached")

    def test_busy_model_does_not_block_commands_or_polling(self):
        self.send(update(1, "first"))
        self.assertIn("принят", self.text())
        self.assertEqual(self.services.ai_started.get(timeout=2), "first")
        self.send(update(2, "/status"), update(3, "/start"), update(4, "second"))
        self.assertIn("n8n: доступен\nOllama: доступен", self.text())
        self.assertIn("/cancel", self.text())
        self.assertIn("принят", self.text())
        self.wait_offset(5)
        self.assertTrue(self.services.ai_started.empty())
        self.services.answers.put({"output": "answer one"})
        self.assertEqual(self.text(), "answer one")
        self.assertEqual(self.services.ai_started.get(timeout=2), "second")
        self.services.answers.put({"output": "answer two"})
        self.assertEqual(self.text(), "answer two")

        records = list(self.services.calls.queue)
        webhook = next(args for method, url, args in records if url == gateway.WEBHOOK_URL)
        self.assertEqual(webhook["headers"], {"X-COSA-Secret": SECRET})
        self.assertEqual(webhook["json"], {"message": "first", "user_id": str(USER)})
        self.assertEqual(webhook["timeout"], gateway.AI_TIMEOUT)

    def test_capacity_cancel_and_reuse(self):
        self.send(update(1, "running"))
        self.text()
        self.services.ai_started.get(timeout=2)
        capacity = gateway.AI_CAPACITY
        self.send(*(update(number, "waiting") for number in range(2, capacity + 3)),
                  update(20, "/queue"), update(21, "/cancel"), update(22, "/queue"),
                  update(23, "new"))
        for _ in range(capacity):
            self.assertIn("принят", self.text())
        self.assertIn("заполнена", self.text())
        self.assertIn(f"{capacity}/{capacity}", self.text())
        self.assertIn(f"запросов: {capacity}", self.text())
        self.assertIn(f"0/{capacity}", self.text())
        self.assertIn("принят", self.text())
        self.services.answers.put({"output": "first reply"})
        self.assertEqual(self.text(), "first reply")
        self.assertEqual(self.services.ai_started.get(timeout=2), "new")
        self.services.answers.put({"output": "new reply"})
        self.assertEqual(self.text(), "new reply")

    def test_local_greeting_and_commands_during_generation(self):
        self.send(update(1, "Привет!"), update(2, "Привет, расскажи про Rust"))
        self.assertIn("Привет", self.text())
        self.assertIn("принят", self.text())
        self.assertEqual(self.services.ai_started.get(timeout=2), "Привет, расскажи про Rust")
        self.send(update(3, "/metrics", user=7), update(4, "/metrics"),
                  update(5, "/uptime"), update(6, "/help"))
        self.assertIn("приветствий 1", self.text())
        self.assertIn("работает", self.text())
        self.assertIn("/model", self.text())
        self.services.answers.put({"output": "Rust"})
        self.assertEqual(self.text(), "Rust")

    def test_dedup_authorization_and_private_chat(self):
        self.send(update(1, "wrong user", user=123), update(2, "group", chat_type="group"),
                  update(3, None), update(4, "/start"))
        self.assertIn("/cancel", self.text())
        self.send(update(4, "/start"), update(5, "/start", message_id=4), update(6, "/queue"))
        self.assertIn("0/", self.text())
        self.wait_offset(7)
        self.assertTrue(self.services.ai_started.empty())
        self.assertTrue(self.services.messages.empty())

    def test_webhook_errors_and_recovery_without_secrets(self):
        responses = (
            (requests.Timeout(TOKEN), "не успел"),
            (requests.ConnectionError(SECRET), "ошибка"),
            ((502, {"output": TOKEN}), "ошибка"),
            ((504, {"output": TOKEN}), "не успел"),
            (b"not JSON", "ошибка"),
            ({"output": "  "}, "ошибка"),
            ({"output": "recovered"}, "recovered"),
        )
        with self.assertLogs("cosa.gateway", level=logging.INFO) as logs:
            for index, (result, expected) in enumerate(responses, start=1):
                self.send(update(index, str(index)))
                self.assertIn("принят", self.text())
                self.assertEqual(self.services.ai_started.get(timeout=2), str(index))
                self.services.answers.put(result)
                self.assertIn(expected, self.text())
            self.bot.close()
        joined = "\n".join(logs.output)
        self.assertNotIn(TOKEN, joined)
        self.assertNotIn(SECRET, joined)
        self.assertIn("wait=", joined)
        self.assertIn("n8n=", joined)
        self.assertIn("total=", joined)

    def test_health_probes_are_independent(self):
        self.services.n8n_health = (503, {"status": "error"})
        self.send(update(1, "/status"))
        status = self.text()
        self.assertIn("n8n: проверка не прошла (HTTP 503)", status)
        self.assertIn("Ollama: доступен", status)
        self.services.n8n_health = {"status": "ok"}
        self.services.ollama_health = b"<html>"
        self.send(update(2, "/status"))
        status = self.text()
        self.assertIn("n8n: доступен", status)
        self.assertIn("Ollama: проверка не прошла", status)

    def test_poll_failure_recovers(self):
        with self.assertLogs("cosa.gateway", level=logging.WARNING) as logs:
            self.services.poll_error = requests.ConnectionError(TOKEN)
            self.assertTrue(self.services.poll_failed.wait(2))
            self.send(update(1, "/queue"))
            self.assertIn("очереди", self.text())
            self.send(update(2, "/status"))
            self.assertIn("Ollama", self.text())
        self.assertNotIn(TOKEN, "\n".join(logs.output))

    def test_typing_repeats_only_while_generating(self):
        with patch.object(gateway, "TYPING_INTERVAL", 0.02):
            self.send(update(1, "typing"))
            self.text()
            self.services.ai_started.get(timeout=2)
            count = 0
            deadline = time.monotonic() + 2
            while count < 2 and time.monotonic() < deadline:
                _, url, _ = self.services.calls.get(timeout=2)
                if url.endswith("/sendChatAction"):
                    count += 1
            self.assertEqual(count, 2)
            self.services.answers.put({"output": "done"})
            self.assertEqual(self.text(), "done")
            while not self.services.calls.empty():
                _, url, _ = self.services.calls.get(timeout=2)
                if url.endswith("/sendMessage"):
                    break
            time.sleep(0.08)
            self.assertFalse(any(url.endswith("/sendChatAction") for _, url, _
                                 in list(self.services.calls.queue)))

    def test_shutdown_discards_waiting_and_finishes_current_job(self):
        self.send(update(1, "running"), update(2, "discard"))
        self.text()
        self.services.ai_started.get(timeout=2)
        self.text()
        self.send(update(3, "/queue"))
        self.assertIn("1/", self.text())
        with self.bot.work:
            self.bot.stop.set()
            self.services.answers.put({"output": "final reply"})
        self.bot.close()
        self.assertEqual(self.text(), "final reply")
        self.assertFalse(any(thread.is_alive() for thread in self.bot.threads))
        self.assertTrue(self.services.ai_started.empty())
        self.assertFalse(self.bot.pending)

    def test_formatting_and_utf16_chunk_limit(self):
        text = "<b>&_" + "💡" * 5000 + "\n"
        self.api.send(USER, text)
        chunks = []
        while not self.services.messages.empty():
            payload = self.services.messages.get_nowait()
            self.assertNotIn("parse_mode", payload)
            self.assertLessEqual(len(payload["text"].encode("utf-16-le")) // 2, 4000)
            chunks.append(payload["text"])
        self.assertEqual("".join(chunks), text)


class StartupTests(unittest.TestCase):
    def test_sigterm_handler_closes_gateway(self):
        installed = {}
        finished = Event()
        with patch.dict("os.environ", {
            "TELEGRAM_BOT_TOKEN": TOKEN, "COSA_WEBHOOK_SECRET": SECRET,
            "TELEGRAM_ALLOWED_USER_ID": str(USER),
        }), patch.object(gateway, "load_dotenv"), patch.object(
            gateway.signal, "signal", side_effect=lambda number, callback: installed.update({number: callback})
        ), patch.object(gateway, "Gateway") as factory:
            bot = factory.return_value
            bot.threads = []
            bot.start.side_effect = lambda: installed[signal.SIGTERM](signal.SIGTERM, None)
            bot.close.side_effect = finished.set
            self.assertEqual(gateway.main(), 0)
        self.assertTrue(finished.is_set())


if __name__ == "__main__":
    unittest.main()
