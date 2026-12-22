# Connecting COSA services

Start with the [local demo](../README.md#quick-start). Add the services you need one at a time. Run commands from the repository root. The examples use Bash and assume `target/debug` is on your path after `cargo build --locked --workspace`.

```bash
export PATH="$PWD/target/debug:$PATH"
```

## Configuration

The native server and CLI read the process environment. They do not load `.env` automatically. Use [the variable list](../.env.example) as a reference. Keep separate, private configurations for each process.

| Variable | Use |
| --- | --- |
| `TELEGRAM_ALLOWED_USER_ID` | Positive decimal owner ID for the native server and CLI, even without Telegram. Use the same ID in the adapter. |
| `COSA_WEBHOOK_SECRET` | Required by the server and CLI. Shared with the Telegram adapter and, when enabled, n8n. |
| `COSA_ADMIN_KEY` | Enables the console, metrics, health and job APIs. Omit to disable admin operations. |
| `COSA_LISTEN` | Native HTTP address, default `127.0.0.1:8100`. Also used by the CLI and native Telegram adapter. |
| `COSA_OLLAMA` | Ollama address, default `127.0.0.1:11434`. Also used by Telegram diagnostics. |
| `COSA_MODELS` | Comma-separated list of installed chat models. The first is the default. |
| `COSA_EMBED_MODEL` | Optional Ollama embedding model for `ask:` retrieval. |
| `COSA_MEMORY` | Memory address, default `127.0.0.1:8090`. |
| `MEMORY_API_KEY` | Shared by the native server and Memory. Omit from the server to disable Memory. |
| `COSA_SEARCH` | SearXNG address, default `127.0.0.1:8080`. |
| `COSA_N8N` | n8n address used by the Rust server, default `127.0.0.1:5678`. |

Supply a loopback IP and port without a URL scheme. Generate each service key independently with `openssl rand -hex 32`. The server requires distinct keys of 24–256 printable ASCII characters without spaces. Keep credentials out of command arguments. Use `cosa ask -` to read UTF-8 text from stdin, including from a file.

## Ollama and search

Select a model from `ollama list` and start `cosa serve` with `COSA_MODELS` set. To select another allowed model for a single request, use `cosa ask 'Summarize ownership in Rust.' --model NAME`. The client requests six threads, a 4,096-token context and up to 384 generated tokens. Chat requests ask Ollama to keep the model resident. Check available RAM before using several models.

For `research:`, enable JSON responses in SearXNG. The search term may reach external search providers. The assistant adds numbered evidence to the answer. Inspect the sources before relying on the summary.

## Memory and approvals

1. Create an empty PostgreSQL database and a role that owns it. Apply [schema.sql](../memory/schema.sql) as that role, for example with `psql -v ON_ERROR_STOP=1 -d cosa_memory -f memory/schema.sql`. Review existing schemas separately before any migration.
2. Give `cosa-memory` its own environment with `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_NAME`, `DB_PASSWORD` and `MEMORY_API_KEY`. Start `cosa-memory`. It listens on IPv4 loopback. Set `MEMORY_PORT` to change the default port 8090.
3. Start the native server with the same `MEMORY_API_KEY`. Set `COSA_MEMORY` if you changed the port. Keep the database credentials in the Memory process.
4. Run `cosa health` from a configured CLI and check for `"memory":true`.

```bash
printf 'The compiler notes are in docs/\n' | cosa remember -
cosa jobs
```

Read the actual `pending_save` value. Run `cosa approve ID` or `cosa cancel ID` with the returned job ID. After the job finishes, try `cosa ask 'recall: compiler'`. Do not retry a failed write until you have checked the database.

By default `ask:` uses a literal search. With `COSA_EMBED_MODEL` set, COSA embeds the query and excerpts of up to 12 recent notes and ranks them by cosine similarity. It uses at most three matches. Older notes can fall outside this window.

### Import a document

Install the Python dependencies listed below. Run `python ops/import_notes.py note.md` for a dry run. To read a public GitHub document, use `python ops/import_notes.py README.md --github owner/repo`. Files must be UTF-8 Markdown or plain text, up to 24,000 bytes. The GitHub option contacts GitHub even during a dry run.

With `--submit` and `COSA_ADMIN_KEY` set, each chunk becomes a separate pending write. The importer targets IPv4 loopback and accepts `--port`. Review every chunk. If an import stops partway, check existing jobs before resubmitting.

## Telegram

Use Python 3.12. Install the adapter in a separate environment.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Configure `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ALLOWED_USER_ID` and `COSA_WEBHOOK_SECRET`. The adapter can load a local `.env`. Give it only the values it needs.

- **Native** — Set `COSA_BACKEND=native` and match `COSA_LISTEN`, `COSA_OLLAMA` and `COSA_MODELS` to the server. The webhook secret and owner ID must match.
- **n8n** — The compatibility default is `COSA_BACKEND=n8n`. The adapter posts directly to `http://127.0.0.1:5678/webhook/cosa-telegram`.

Start `python gateway.py` only if there is no other poller for this token. Use a separate test bot when a system service is running. With HTTP 409, check for a competing poller or an existing Telegram webhook before changing anything.

The bot accepts private messages from one owner. Try `/start`, `/status`, `/queue`, `/cancel`, `/model`, `/uptime` and `/metrics`. The adapter checks the selected backend and Ollama. In native mode, `/calc 137 * 249` routes to the calculator. `/cancel` clears waiting Telegram requests. Native background jobs are managed separately.

## n8n workflow contract

Both the compatibility adapter and the native `n8n:` route send `POST /webhook/cosa-telegram` with `X-COSA-Secret`. Configure the workflow to validate the secret and owner, limit actions and return a non-empty string in `output`. The example uses a synthetic ID.

```json
{"message":"weekly summary","user_id":"42"}
```

```json
{"output":"No events this week."}
```

Review the workflow's outbound access, write permissions and execution logs separately. COSA does not include a workflow export or service credentials.
