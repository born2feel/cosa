# COSA roadmap

The current milestone is a reproducible single-owner assistant on a CPU-only Linux host. The native server is a release candidate. The items below separate implemented behavior from checks that need a live deployment.

## Available for testing

- [x] Python Telegram adapter with bounded waiting, cancellation and independent command handling.
- [x] Rust API, CLI, offline demo, built-in tools and an English and Russian console.
- [x] Ollama model selection, explicit n8n forwarding and SearXNG research.
- [x] PostgreSQL memory, literal recall, optional embedding ranking and reviewed imports.
- [x] One-shot background tasks, limited retries and user approval for memory writes.
- [x] Local HTTP tests, isolated PostgreSQL tests, staging scripts and history checks.
- [x] Automated synthetic PostgreSQL dump/restore drill in CI.

## Release checks

- [ ] Verify the CI workflow and Docker staging procedure on a clean Linux host.
- [ ] Exercise real Ollama, SearXNG and n8n connections with test data and separate credentials.
- [ ] Verify Telegram commands during generation and after every SSH session closes. Compare the systemd process ID and restart count.
- [ ] Measure cold and warm latency, queue wait and peak memory under comparable workloads.
- [ ] Check the console on a physical phone over a private tunnel.
- [ ] Restore an actual encrypted deployment backup into an isolated environment and verify the rollback steps. The synthetic database drill is not a full deployment restore.

## Later work

Evaluate persistent jobs with explicit recovery for uncertain writes, retrieval quality on larger note collections and repeat imports of edited documents. Keep the offline demo and basic tools independent of optional services.

See the [staging procedure](docs/STAGING.md) and [measurement notes](docs/RESULTS.md) for the original Russian operations guides.
