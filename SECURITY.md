# Security policy

COSA is a single-owner application for a trusted host. Keep its APIs on loopback. Publishing the source code does not require publishing a service endpoint.

## Reporting a vulnerability

Use GitHub's private vulnerability reporting option in the repository's **Security** tab if available. Otherwise, request a private contact channel from the maintainer without disclosing the issue. Include the affected revision, expected behavior and a minimal example with synthetic data. Never post access tokens, private notes, workflow exports, environment files or unredacted logs.

## Trust boundaries

| Credential or input | Scope |
| --- | --- |
| Telegram bot token | Controls the bot. The adapter accepts the configured sender in the matching private chat. |
| `X-COSA-Secret` | Checks native readiness and submits requests for the owner. Can access owner data and invoke configured workflows. |
| `X-COSA-Admin` | Grants console access, diagnostics, queries, job results, scheduling and memory approvals. |
| `X-COSA-Memory-Key` | Grants service-wide access to Memory, including edits and deletes across owners. |
| Imported text, web pages and model output | Untrusted content. Review it before acting on it or approving storage. |

Use independent, randomly generated keys. Give each process only the credentials it needs. Restrict access to environment files, databases, logs and backups. A host administrator or anyone with equivalent access can inspect process secrets. Keep the Docker socket out of the application. The staging configuration uses a separate database and loopback-only inactive integration endpoints; it does not reuse the working Ollama or n8n endpoints.

The browser sends the admin key as a header and keeps it in tab memory. Use a trusted local address or a private SSH tunnel. Lock the console before leaving a shared screen. The UI displays model responses and notes as text. Plugins are compiled into the application and run with its privileges.

Telegram sends messages through Telegram infrastructure. Web search may send queries to external providers. A connected n8n workflow can export data or perform writes independently of Rust job approvals. Review its credentials, execution history and outgoing connections.

## Before sharing a repository

1. Review tracked paths, staged changes, authors and commit metadata. Exclude private notes, exports, backups, screenshots containing personal data and real configuration files.
2. Run `python ops/check_history.py` from a full clone with all relevant refs. The checker uses patterns and a digest for the reviewed console screenshot. It cannot detect every secret or inspect forks, external logs and unpublished refs.
3. Run `python ops/advisories.py`. This sends registry names, package names and pinned versions to OSV. Check container images and host configuration separately.
4. Run the [tests](CONTRIBUTING.md) with synthetic data and verify backup restoration on an isolated host before relying on a deployment.

If a secret leaks, revoke or rotate it immediately, update its consumers and inspect access logs. A new commit that removes the value still leaves earlier copies in history. Coordinate any necessary history cleanup with the repository owner.
