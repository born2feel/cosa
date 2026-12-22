# COSA

**A self-hosted personal assistant for a CPU-only machine.** Talk to it from a terminal, a browser or a private Telegram chat. A Rust server routes each request to a local tool, a model in Ollama or an explicitly selected integration.

COSA grew out of a slow Telegram bot. A single model response could take long enough to block even a status check. The native server gives generation one slot and keeps arithmetic, diagnostics and memory lookups available while that slot is busy.

**v0.4.0-rc.1** · [Quick start](#quick-start) · [Integrations](docs/SETUP.md) · [Architecture & API](docs/ARCHITECTURE.md) · [Security](SECURITY.md) · [MIT](LICENSE)

## Quick start

Install stable Rust with Cargo and a system linker. The first build downloads crates. The demo itself runs offline, without a model, a database, credentials or a listening socket.

```bash
git clone https://github.com/born2feel/cosa.git
cd cosa
cargo run --locked -p cosa -- demo
```

The demo sends `137 × 249` through the same authenticated router used by the server. The calculator returns an exact integer. Standard output is JSON, and timing varies by machine.

```json
{"elapsed_ms":0,"output":"34113","request_id":1,"route":"calculator"}
```

![COSA showing the calculator result and a completed background job with Ollama and n8n offline](docs/console.png)

## Run the local console

Run this in a fresh Bash session from the repository root. The example uses OpenSSL to generate two temporary keys. Owner `42` is a local test identity. You only need a real Telegram ID when connecting the bot.

```bash
cargo build --locked -p cosa
export TELEGRAM_ALLOWED_USER_ID=42
export COSA_WEBHOOK_SECRET="$(openssl rand -hex 32)"
export COSA_ADMIN_KEY="$(openssl rand -hex 32)"
./target/debug/cosa serve &
server_pid=$!
```

Open [127.0.0.1:8100](http://127.0.0.1:8100/) and enter the value of `COSA_ADMIN_KEY`. In a private terminal you can display it with `printenv COSA_ADMIN_KEY`. Keep the key out of screenshots and logs. The console supports English and Russian. Use **Lock** to clear the session.

Try the CLI in the same shell. All four commands below work with the optional services offline.

```bash
./target/debug/cosa ask 'calc: (3 + 5) / 2'
printf 'tool: words one two three\n' | ./target/debug/cosa ask -
./target/debug/cosa schedule 'monitor:' --delay 5
./target/debug/cosa metrics
```

Use `./target/debug/cosa jobs` to inspect the result. To stop this test instance, run `kill -TERM "$server_pid"` followed by `wait "$server_pid"` in the original shell.

## Connect a model

Start Ollama and check `ollama list`. Set `COSA_MODELS` to an installed model name **before starting the server**. For example, if `qwen3:4b` is already installed, restart COSA in the shell above with the same owner and keys.

```bash
export COSA_MODELS='qwen3:4b'
./target/debug/cosa serve &
server_pid=$!
```

Then run `./target/debug/cosa ask 'Explain how a Rust iterator works.'` The default model name, `cosa:latest`, is a local alias. COSA ships no model weights and downloads none automatically.

## What runs where

| Try this input | What happens | Required service |
| --- | --- | --- |
| `137 × 249` or `calc: (3+5)/2` | Checked integer arithmetic. Division must be exact. | Built in |
| `tool: words one two three` | Count whitespace-separated words | Built in |
| `monitor:` | Check service availability | Built in |
| `recall: compiler` | Find saved notes by literal text | Memory + PostgreSQL |
| `ask: compiler` | Answer from matching notes and show the evidence | Memory + Ollama |
| `research: Rust iterators` | Search the web and summarize numbered sources | SearXNG + Ollama |
| `review: fn main() {}` | Review source as text. `security:` focuses on hardening and `audit:` runs two passes. | Ollama |
| `n8n: weekly summary` | Forward a request to a configured workflow | n8n |

A plain question goes to Ollama. Each chat request stands alone. Use `ask:` to include saved context. The model has no shell or project write access.

## Operating limits

- **One owner, one inference slot.** A competing model request receives HTTP 429. The Telegram adapter has its own worker and room for four waiting requests.
- **Explicit writes.** `cosa remember -` proposes a note from standard input. Review `pending_save` in `cosa jobs` or the console before approving. External n8n workflows have their own permissions.
- **In-memory jobs.** The scheduler retains up to 32 jobs. Restarting clears pending work, results and counters. Saved notes persist in PostgreSQL.
- **Private network boundary.** Keep the APIs on loopback. Telegram, web search and configured workflows can send data outside the host. Read the [security model](SECURITY.md) before connecting them.

## Project guide

- [Setup](docs/SETUP.md) covers Telegram, model selection, PostgreSQL, note imports and n8n.
- [Architecture and HTTP contracts](docs/ARCHITECTURE.md) explain routing, retries and access control.
- [Development](CONTRIBUTING.md) covers checks and isolated integration tests.
- [Roadmap](ROADMAP.md) and [changelog](CHANGELOG.md) track the release candidate.
- [Staging and rollback](docs/STAGING.md) and [measurement notes](docs/RESULTS.md) are available in Russian.

## License

[MIT](LICENSE) © born2feel
