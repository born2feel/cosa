# How COSA handles a request

The Rust server accepts messages from the CLI, the console and an optional Telegram adapter. A small router recognizes explicit prefixes, greetings and simple arithmetic. Only the remaining chat messages go to the default model.

```mermaid
flowchart TD
  TG["Telegram"] --> Adapter["Python adapter"]
  Adapter -->|native| API["Rust HTTP API"]
  Adapter -->|compatibility default| N8N["n8n"]
  CLI["CLI"] --> API
  Web["Web console"] --> API
  API --> Jobs["Job scheduler"]
  API --> Core["Core and router"]
  Jobs --> Core
  Core --> Tools["Calculator and plugins"]
  Core --> Model["Ollama"]
  Core --> Search["SearXNG"]
  Core --> Memory["Memory API"]
  Core -->|explicit workflow| N8N
  Memory --> DB["PostgreSQL"]
```

## Concurrency and failure behavior

- [Telegram](../gateway.py) separates polling and command handling from one AI worker. Four requests can wait behind one active request. Duplicate chat and message ID pairs are filtered within a 2,048-message window. Both the queue and deduplication window reset on restart. An ambiguous webhook failure does not trigger a blind replay.
- [Core](../native/src/core.rs) reserves one process-wide slot for model work and workflows. A second such request receives HTTP 429. Greetings, exact arithmetic, compiled plugins, health checks and literal recall bypass that slot. The Telegram worker still processes ordinary messages in order.
- [The HTTP client](../native/src/client.rs) disables redirects and environment proxies. Connection attempts have a three-second limit. Each upstream request has a 300-second default timeout and a 1 MiB JSON response limit. The core applies a 270-second overall deadline to message routes, including multi-step audit and research, so the 300-second adapter has time to receive a timeout response. Health probes run concurrently with independent three-second deadlines. The Telegram adapter caps decoded JSON at 1 MiB. A disconnected client cannot guarantee that an upstream operation stopped.
- [The scheduler](../native/src/scheduler.rs) runs one job at a time. It holds up to 32 jobs and 128 status events in memory. Completed jobs can be evicted to make room. Read jobs retry on a busy slot or unavailable service, up to four attempts. The scheduler rejects n8n workflow jobs. Memory writes require approval and are attempted once. A successful save must return a positive ID and a saved/existing status; incomplete confirmations are reported as failed, not replayed.
- [Memory](../memory/src/main.rs) uses parameterized SQLx queries. An owner-scoped transaction lock serializes duplicate checks for API writes. Direct SQL writes bypass that check. Literal searches use `strpos`. Optional embedding ranking happens in the native server.

## HTTP API

The HTML, CSS and JavaScript files are accessible on loopback. All data routes require the corresponding header. The server rejects duplicate authentication headers. A missing admin key disables the admin routes.

| Method and path | Required header | Contract |
| --- | --- | --- |
| `GET /webhook/cosa-telegram` | `X-COSA-Secret` | Adapter readiness check, returns `{"status":"ok"}` |
| `POST /webhook/cosa-telegram` | `X-COSA-Secret` | `message`, string `user_id` and optional `model` |
| `POST /ask` | `X-COSA-Admin` | `message` and optional `model`. Uses the configured owner. |
| `GET /health` | `X-COSA-Admin` | Ollama and n8n availability, plus Memory availability or `null` if disabled |
| `GET /metrics` | `X-COSA-Admin` | Request, failure, busy and tool counts, accumulated milliseconds and inference slot state |
| `GET /jobs` | `X-COSA-Admin` | Jobs, results, pending write contents and recent events |
| `POST /jobs` | `X-COSA-Admin` | `message`, optional `delay` in seconds (0–86,400) and `save` boolean. Returns `id`. |
| `POST /decide` | `X-COSA-Admin` | `id` and `approve`. Approve a pending write or cancel a pending or queued job. |

Both message endpoints return `output`, `route`, `elapsed_ms` and a process-local `request_id`. Metrics reset on restart. A tool count measures routing decisions, including failed attempts. Telegram counters and n8n actions are independent.

Message requests accept up to 4,096 characters. Jobs accept up to 4,000. The JSON body limit is 32 KiB. Keep job IDs intact when copying them between clients. Treat a missing or stale ID as a reason to read the current list again.

## Memory API

Every operation requires `X-COSA-Memory-Key`, including `GET /health`. The service trusts the caller to supply the correct owner.

| Method and path | Contract |
| --- | --- |
| `GET /health` | Check PostgreSQL connectivity |
| `POST /memories` | Send `user_id` and `content`. Returns `saved` or `existing` and an ID. |
| `GET /memories/{user}` | Up to 50 recent entries |
| `GET /memories/{user}/search?q=…` | Up to 10 literal matches |
| `PATCH /memories/{user}/{id}` | Replace the content of an owned entry |
| `DELETE /memories/{user}/{id}` | Remove an owned entry |

## Extending local tools

[WordCount](../native/src/plugins.rs) is the smallest example. Implement `Tool` for a pure function, register it before serving and add tests for invalid input. Invoke it with `tool: name input`. Plugins run inside the server process and require the same code review as the core.
