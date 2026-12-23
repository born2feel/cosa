"""COSA Telegram Gateway."""
import ipaddress
import json
import logging
import random
import socket
import statistics
import threading
from collections import Counter
import os
import signal
import time
from collections import OrderedDict, deque
from dataclasses import dataclass
from queue import Empty, Full, Queue
from threading import Condition, Event, Thread

import requests
from dotenv import load_dotenv

N8N_URL = "http://127.0.0.1:5678"
WEBHOOK_URL = f"{N8N_URL}/webhook/cosa-telegram"
OLLAMA_URL = "http://127.0.0.1:11434/api/tags"

AI_CAPACITY = 4
INBOX_CAPACITY = 32
RECENT_MESSAGES = 2048
POLL_SECONDS = 5
POLL_TIMEOUT = (3, 12)
HTTP_TIMEOUT = (2, 5)
HEALTH_TIMEOUT = (1, 1.5)
AI_TIMEOUT = (3, 300)
TYPING_TIMEOUT = (1, 2)
TYPING_INTERVAL = 4
STOP_GRACE = 10
CHUNK_LIMIT = 4000
RESPONSE_LIMIT = 1024 * 1024

log = logging.getLogger("cosa.gateway")


class RemoteError(Exception):
    def __init__(self, reason, retry_after=None):
        super().__init__(reason)
        self.retry_after = retry_after


class RemoteTimeout(RemoteError):
    pass


def split_text(text):
    """Bound chunks by UTF-16 units while preserving each Unicode character."""
    text = text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
    start = units = 0
    for index, char in enumerate(text):
        width = 2 if ord(char) > 0xFFFF else 1
        if units + width > CHUNK_LIMIT:
            yield text[start:index]
            start, units = index, 0
        units += width
    if start < len(text):
        yield text[start:]


_clients = threading.local()


def client(local):
    key = "internal" if local else "telegram"
    session = getattr(_clients, key, None)
    if session is None:
        session = requests.Session()
        session.trust_env = not local
        setattr(_clients, key, session)
    return session


def network_reason(error):
    if isinstance(error, requests.exceptions.SSLError):
        return "TLS"
    if isinstance(error, requests.exceptions.ProxyError):
        return "proxy"
    cause = error
    for _ in range(8):
        if isinstance(cause, socket.gaierror):
            return "DNS"
        cause = getattr(cause, "reason", None) or getattr(cause, "__context__", None)
        if cause is None:
            break
    return "сетевая ошибка"


def bounded_json(response):
    # Count decompressed bytes, not Content-Length (which can be absent or misleading).
    body = bytearray()
    for chunk in response.iter_content(chunk_size=65536):
        if len(body) + len(chunk) > RESPONSE_LIMIT:
            raise RemoteError("слишком большой ответ")
        body.extend(chunk)
    try:
        return json.loads(body)
    except (ValueError, RecursionError):
        raise RemoteError("некорректный JSON") from None


def request_json(method, url, timeout, *, local=False, **kwargs):
    try:
        with client(local).request(
            method, url, timeout=timeout, allow_redirects=False, stream=True, **kwargs
        ) as response:
            if not 200 <= response.status_code < 300:
                delay = None
                if response.status_code == 429:
                    try:
                        delay = bounded_json(response)["parameters"]["retry_after"]
                    except (RemoteError, KeyError, TypeError):
                        pass
                if type(delay) is not int or delay <= 0:
                    delay = None
                if response.status_code == 504:
                    raise RemoteTimeout("таймаут")
                raise RemoteError(f"HTTP {response.status_code}", delay)
            return bounded_json(response)
    except requests.ConnectTimeout:
        raise RemoteTimeout("connect timeout") from None
    except requests.Timeout:
        raise RemoteTimeout("таймаут") from None
    except requests.RequestException as error:
        # A requests exception can contain the bot token in its URL.
        raise RemoteError(network_reason(error)) from None
    except ValueError:
        raise RemoteError("некорректный JSON") from None


def local_endpoint(address):
    """Accept the same numeric loopback IP:port syntax as the Rust service."""
    host, _, port = address.rpartition(":")
    if not port.isascii() or not port.isdecimal() or not 1 <= int(port) <= 65535:
        raise ValueError("invalid port")
    bracketed = host.startswith("[") and host.endswith("]")
    ip = ipaddress.ip_address(host[1:-1] if bracketed else host)
    if not ip.is_loopback or (ip.version == 6) != bracketed or "%" in host:
        raise ValueError("expected loopback IP")
    return f"http://{host}:{int(port)}"


class Api:
    def __init__(self, token, secret, backend="n8n", *, listen="127.0.0.1:8100",
                 ollama="127.0.0.1:11434", model="cosa:latest"):
        self.native_url = local_endpoint(listen) + "/webhook/cosa-telegram"
        self.ollama_url = local_endpoint(ollama)
        self.model_name = model.strip()
        if not self.model_name or len(self.model_name) > 128 or not all(
            c.isascii() and (c.isalnum() or c in "-_:/.") for c in self.model_name
        ):
            raise ValueError("invalid primary model")
        self.backend = backend
        self.telegram_url = f"https://api.telegram.org/bot{token}"
        self.secret = secret
        self.metrics = Metrics(backend)

    def telegram(self, method, payload, timeout=HTTP_TIMEOUT):
        data = request_json("POST", f"{self.telegram_url}/{method}", timeout, json=payload)
        if not isinstance(data, dict) or data.get("ok") is not True or "result" not in data:
            raise RemoteError("ошибка Telegram API")
        return data["result"]

    def poll(self, offset):
        payload = {
            "timeout": POLL_SECONDS,
            "limit": INBOX_CAPACITY,
            "allowed_updates": ["message"],
        }
        if offset is not None:
            payload["offset"] = offset
        updates = self.telegram("getUpdates", payload, POLL_TIMEOUT)
        if not isinstance(updates, list) or any(
            not isinstance(update, dict) or type(update.get("update_id")) is not int
            for update in updates
        ):
            raise RemoteError("некорректный список обновлений")
        return sorted(updates, key=lambda update: update["update_id"])

    def send(self, chat_id, text):
        for chunk in split_text(text):
            payload = {
                "chat_id": chat_id,
                "text": chunk,
                "link_preview_options": {"is_disabled": True},
            }
            try:
                self.telegram("sendMessage", payload)
            except RemoteError as error:
                # Only retry known pre-connect failures or explicit rate rejection.
                if str(error) in ("connect timeout", "DNS"):
                    delay = random.uniform(0.2, 0.5)
                elif str(error) == "HTTP 429" and error.retry_after in (1, 2):
                    delay = error.retry_after
                else:
                    raise
                self.metrics.count("send_retry")
                time.sleep(delay)
                self.telegram("sendMessage", payload)

    def typing(self, chat_id):
        self.telegram("sendChatAction", {"chat_id": chat_id, "action": "typing"}, TYPING_TIMEOUT)

    def ask(self, message, user_id):
        data = request_json(
            "POST", WEBHOOK_URL if self.backend == "n8n" else self.native_url,
            AI_TIMEOUT, local=True,
            headers={"X-COSA-Secret": self.secret},
            json={"message": message, "user_id": str(user_id)},
        )
        output = data.get("output") if isinstance(data, dict) else None
        if not isinstance(output, str) or not output.strip():
            raise RemoteError("пустой или некорректный output")
        return output

    def model(self):
        data = request_json("GET", self.ollama_url + "/api/ps", HEALTH_TIMEOUT, local=True)
        models = data.get("models") if isinstance(data, dict) else None
        if not isinstance(models, list):
            raise RemoteError("некорректный ответ")
        expected = self.model_name
        if ":" not in expected.rsplit("/", 1)[-1]:
            expected += ":latest"
        for model in models:
            if isinstance(model, dict) and model.get("name") in (expected, self.model_name):
                size = model.get("context_length")
                return f"{expected} в RAM" + (f", контекст {size}" if type(size) is int else "")
        return f"{expected} не загружена"

    def status(self):
        lines = ["COSA Gateway: онлайн", f"Маршрут: {self.backend}"]
        backend = ("n8n", f"{N8N_URL}/healthz", {})
        if self.backend == "native":
            backend = ("Rust API", self.native_url, {"X-COSA-Secret": self.secret})
        for label, url, headers in (backend, ("Ollama", self.ollama_url + "/api/tags", {})):
            field, expected = ("models", list) if label == "Ollama" else ("status", str)
            try:
                data = request_json("GET", url, HEALTH_TIMEOUT, local=True, headers=headers)
                value = data.get(field) if isinstance(data, dict) else None
                if not isinstance(value, expected) or (field == "status" and value != "ok"):
                    raise RemoteError("неожиданный ответ")
                detail = "доступен"
                if field == "models":
                    detail += f", моделей: {len(value)}"
            except RemoteError as error:
                detail = f"проверка не прошла ({error})"
            lines.append(f"{label}: {detail}")
        return "\n".join(lines)


@dataclass(frozen=True)
class Job:
    update_id: int
    chat_id: int
    text: str
    received_at: float


class Metrics:
    def __init__(self, backend="n8n"):
        self.backend = backend
        self.started = time.monotonic()
        self.lock = threading.Lock()
        self.counts = Counter()
        self.samples = deque(maxlen=256)

    def count(self, key):
        with self.lock:
            self.counts[key] += 1

    def record(self, outcome, wait, inference, total):
        with self.lock:
            self.counts[outcome] += 1
            self.samples.append((wait, inference, total))

    def report(self):
        with self.lock:
            c = self.counts.copy()
            samples = list(self.samples)
        lines = [
            f"С запуска: сообщений {c['messages']}, принято AI {c['accepted']}, отказов {c['full']}",
            f"{self.backend}: успешно {c['ok']}, ошибок {c['n8n_error']}, таймаутов {c['timeout']}",
            f"Telegram: повторы polling {c['retry']}, сбоев отправки {c['delivery']}, typing {c['typing']}",
            f"Повторы отправки {c['send_retry']}, локальных приветствий {c['greeting']}",
        ]
        if samples:
            wait, inference, total = zip(*samples)
            lines.append(f"Последние {len(total)} завершённых, с: очередь {statistics.mean(wait):.2f}, "
                         f"{self.backend} {statistics.mean(inference):.2f}, всего {statistics.mean(total):.2f}, "
                         f"медиана {statistics.median(total):.2f}")
            if len(total) >= 20:
                p95 = statistics.quantiles(total, n=100, method="inclusive")[94]
                lines.append(f"P95 {p95:.2f} с")
        return "\n".join(lines)


class Gateway:
    def __init__(self, api, allowed_user):
        self.metrics = api.metrics
        self.api = api
        self.allowed_user = allowed_user
        self.stop = Event()
        self.inbox = Queue(maxsize=INBOX_CAPACITY)
        self.recent = OrderedDict()
        self.pending = deque()
        self.work = Condition()
        self.active = None
        self.threads = [
            Thread(target=target, name=name, daemon=True)
            for name, target in (
                ("telegram-poll", self.poll),
                ("telegram-dispatch", self.dispatch),
                ("ai-worker", self.generate),
            )
        ]

    def start(self):
        for thread in self.threads:
            thread.start()

    def close(self):
        self.stop.set()
        with self.work:
            dropped = len(self.pending)
            self.pending.clear()
            self.work.notify_all()
        deadline = time.monotonic() + STOP_GRACE
        for thread in self.threads:
            thread.join(max(0, deadline - time.monotonic()))
        outstanding = [thread.name for thread in self.threads if thread.is_alive()]
        log.info("Gateway stopped pending_discarded=%d busy_threads=%s", dropped, outstanding)

    def poll(self):
        offset = None
        backoff = 1
        while not self.stop.is_set():
            try:
                updates = self.api.poll(offset)
            except RemoteError as error:
                self.metrics.count("retry")
                delay = error.retry_after or round(random.uniform(backoff * 0.75, backoff), 2)
                if str(error) == "HTTP 409":
                    delay = max(15, delay)
                log.warning("getUpdates failed: %s; retry in %ss", error, delay)
                self.stop.wait(delay)
                backoff = min(30, backoff * 2)
                continue
            backoff = 1
            for update in updates:
                update_id = update["update_id"]
                if offset is not None and update_id < offset:
                    continue
                item = (update, time.monotonic())
                while not self.stop.is_set():
                    try:
                        self.inbox.put(item, timeout=0.2)
                        offset = update_id + 1
                        break
                    except Full:
                        continue

    def dispatch(self):
        while not self.stop.is_set():
            try:
                update, received_at = self.inbox.get(timeout=0.2)
            except Empty:
                continue
            if not self.stop.is_set():
                self.handle_update(update, received_at)

    def reply(self, chat_id, text):
        try:
            self.api.send(chat_id, text)
            return True
        except RemoteError as error:
            self.metrics.count("delivery")
            log.warning("sendMessage failed: %s", error)
            return False

    def handle_update(self, update, received_at):
        message = update.get("message")
        if not isinstance(message, dict):
            return
        sender, chat = message.get("from"), message.get("chat")
        if not isinstance(sender, dict) or not isinstance(chat, dict):
            return
        if (type(sender.get("id")) is not int or sender.get("id") != self.allowed_user
                or chat.get("type") != "private" or chat.get("id") != self.allowed_user):
            return
        chat_id, message_id, text = chat.get("id"), message.get("message_id"), message.get("text")
        if type(chat_id) is not int or type(message_id) is not int or message_id <= 0 or not isinstance(text, str):
            return
        text = text.strip()
        if not text:
            return

        key = (chat_id, message_id)
        if key in self.recent:
            return
        self.recent[key] = None
        if len(self.recent) > RECENT_MESSAGES:
            self.recent.popitem(last=False)

        self.metrics.count("messages")
        if text.startswith("/") and not (text.startswith("/calc ") and self.api.backend == "native"):
            self.handle_command(chat_id, text.split(maxsplit=1)[0].lower())
            return

        if text.casefold().rstrip("!.") in {"привет", "здравствуй", "здравствуйте"}:
            self.metrics.count("greeting")
            self.reply(chat_id, "Привет! Я на связи. Чем могу помочь?")
            return

        # Only this dispatcher adds jobs. The worker can free slots during the ACK.
        with self.work:
            full = len(self.pending) >= AI_CAPACITY
        if full:
            self.metrics.count("full")
            self.reply(chat_id, "Очередь заполнена. Проверь /queue или повтори позже.")
            return
        self.reply(chat_id, "Запрос принят.")
        with self.work:
            if not self.stop.is_set():
                self.metrics.count("accepted")
                self.pending.append(Job(update["update_id"], chat_id, text, received_at))
                self.work.notify()

    def handle_command(self, chat_id, command):
        if command in ("/start", "/help"):
            text = "COSA\n\nОтправь текст для AI.\n/status — сервисы\n/queue — очередь\n/cancel — очистить ожидающие\n/metrics — статистика\n/model — модель\n/uptime — время работы Gateway"
            if self.api.backend == "native":
                text += "\n/calc — целочисленное выражение"
        elif command == "/metrics":
            text = self.metrics.report()
        elif command == "/model":
            try:
                text = self.api.model()
            except RemoteError as error:
                text = f"Ollama: {error}"
        elif command == "/uptime":
            text = f"Gateway работает {int(time.monotonic() - self.metrics.started)} с"
        elif command == "/status":
            text = self.api.status()
        elif command == "/queue":
            with self.work:
                active = "в работе" if self.active is not None else "свободен"
                waiting = len(self.pending)
            text = f"AI: {active}\nВ очереди: {waiting}/{AI_CAPACITY}"
        elif command == "/cancel":
            with self.work:
                waiting = len(self.pending)
                self.pending.clear()
            text = f"Отменено ожидающих запросов: {waiting}."
        else:
            text = "Неизвестная команда. Список команд — /start."
        if not self.stop.is_set():
            self.reply(chat_id, text)

    def keep_typing(self, chat_id, done):
        while not (done.is_set() or self.stop.is_set()):
            started = time.monotonic()
            try:
                self.api.typing(chat_id)
            except RemoteError as error:
                self.metrics.count("typing")
                log.debug("sendChatAction failed: %s", error)
            done.wait(max(0, TYPING_INTERVAL - (time.monotonic() - started)))

    def generate(self):
        while True:
            with self.work:
                self.work.wait_for(lambda: self.pending or self.stop.is_set())
                if self.stop.is_set():
                    return
                job = self.pending.popleft()
                self.active = job
            try:
                self.process(job)
            finally:
                with self.work:
                    self.active = None

    def process(self, job):
        started = time.monotonic()
        done = Event()
        typing = Thread(target=self.keep_typing, args=(job.chat_id, done), daemon=True)
        typing.start()
        outcome = "ok"
        try:
            answer = self.api.ask(job.text, self.allowed_user)
        except RemoteError as error:
            outcome = "n8n_error"
            log.warning("AI update=%d failed: %s", job.update_id, error)
            if isinstance(error, RemoteTimeout):
                outcome = "timeout"
                answer = f"COSA: {self.api.backend} не успел ответить."
            elif self.api.backend == "native" and str(error) == "HTTP 429":
                answer = "COSA: модель занята. Повтори запрос позже."
            else:
                answer = "COSA: ошибка обработки запроса."
        finally:
            finished = time.monotonic()
            done.set()
            # Avoid leaving an in-flight chat action after the final message.
            typing.join(sum(TYPING_TIMEOUT))
        delivered = self.reply(job.chat_id, answer)
        total = time.monotonic() - job.received_at
        self.metrics.record(outcome, started - job.received_at, finished - started, total)
        log.info(
            "AI update=%d outcome=%s delivered=%s wait=%.2fs %s=%.2fs total=%.2fs",
            job.update_id, outcome, delivered, started - job.received_at, self.api.backend,
            finished - started, time.monotonic() - job.received_at,
        )


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
    # urllib3 debug lines can contain the bot token in the URL path.
    logging.getLogger("urllib3").setLevel(logging.CRITICAL)
    load_dotenv()
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    secret = os.getenv("COSA_WEBHOOK_SECRET", "")
    try:
        allowed_user = int(os.getenv("TELEGRAM_ALLOWED_USER_ID", ""))
        if not token or not secret.strip() or allowed_user <= 0:
            raise ValueError
    except ValueError:
        log.error("Check TELEGRAM_BOT_TOKEN, COSA_WEBHOOK_SECRET and TELEGRAM_ALLOWED_USER_ID")
        return 1

    stopping = False

    def request_stop(_signal, _frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    backend = os.getenv("COSA_BACKEND", "n8n")
    if backend not in {"n8n", "native"}:
        log.error("Expected COSA_BACKEND=n8n or native")
        return 1
    try:
        api = Api(token, secret, backend, listen=os.getenv("COSA_LISTEN", "127.0.0.1:8100"),
                  ollama=os.getenv("COSA_OLLAMA", "127.0.0.1:11434"),
                  model=os.getenv("COSA_MODELS", "cosa:latest").split(",")[0])
    except ValueError:
        log.error("Check COSA_LISTEN, COSA_OLLAMA and COSA_MODELS")
        return 1
    gateway = Gateway(api, allowed_user)
    log.info("COSA Telegram Gateway v0.3-rc started")
    gateway.start()
    try:
        while not stopping:
            if any(not thread.is_alive() for thread in gateway.threads):
                log.error("Gateway worker exited unexpectedly")
                return 1
            time.sleep(0.2)
    finally:
        gateway.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
