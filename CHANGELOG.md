# Changelog

## Unreleased

- Bound the Telegram adapter's decoded HTTP responses to 1 MiB and reject malformed JSON without terminating its workers.
- Run native health probes concurrently, bound multi-step request latency to 270 seconds, report oversized upstream replies as HTTP 502 and reject unconfirmed memory writes.
- Keep staging disconnected from the host's working Ollama endpoint; create staging credentials with restrictive permissions.
- Add a real synthetic PostgreSQL dump/restore drill to staging and CI, verifying complete data, indexes and sequence state without accessing a user database.

- Added `cosa demo` for an authenticated in-memory calculation with no setup. The CLI accepts standard input for questions, schedules and proposed notes.
- Added an English and Russian console with service status, process counters, a session lock and job controls. Chat and evidence prompts now follow the language of the question.
- Updated Telegram diagnostics to check the selected backend, configured loopback endpoints and primary model.
- Replaced sequential job IDs with random IDs that JavaScript can represent exactly. Stale approval requests are unlikely to match new jobs after restart.
- Isolated PostgreSQL test sockets and expanded CLI, authorization and adapter tests.

## Native 0.4.0-rc.1

- Introduced the Rust workspace, HTTP API, CLI, Ollama client, routing and a single inference slot.
- Added checked integer arithmetic, compiled plugins, health checks, background jobs and approval-based memory writes.
- Added a PostgreSQL schema and duplicate-write handling to Memory 0.2.0.
- Introduced experimental retrieval, document imports, web research, code review and a local console.
- Added Docker staging, dependency checks and a shutdown procedure that retains the test database volume.

## Telegram 0.3-rc

- Added model warmup, local greetings and per-stage latency metrics. Command handling remains available during generation.
