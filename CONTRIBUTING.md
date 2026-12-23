# Development

Use stable Rust with Cargo, rustfmt and Clippy, Python 3.12 and Node.js. The web console uses browser APIs and ships inside the Rust binary. Rebuild after editing `native/web/`.

## Local checks

Run these commands from the repository root in Bash. The HTTP tests use temporary loopback listeners and simulated peers. No Telegram token, model or production database is needed.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cargo fmt --all --check
cargo clippy --locked --workspace --all-targets -- -D warnings
cargo test --locked --workspace
cargo build --locked --workspace
./target/debug/cosa demo
python -B -m unittest -q
python -B -m unittest discover -s tests
node --check native/web/console.js
python ops/check_history.py
python ops/advisories.py
```

The history scan reads committed Git objects. Review uncommitted changes with `git diff` and `git diff --cached` as well. The advisory check needs network access to OSV.

## PostgreSQL integration

Install PostgreSQL server tools locally. Run this as an unprivileged user after the workspace build. If several PostgreSQL versions are installed, point `PG_BIN` at the directory containing the matching `initdb` and `pg_ctl` binaries.

```bash
python -m pip install 'psycopg[binary]>=3,<4'
PG_BIN="$(pg_config --bindir)" python -B tests/postgres.py
```

The test creates an isolated cluster in a temporary directory and starts the compiled Memory service on a free port. It checks authorization, simultaneous duplicate writes, search, updates and deletion. It shuts down the test cluster on completion.

## Backup restoration drill

On a disposable Linux runner with Docker Compose, run:

```bash
python -I -B ops/stage.py install
python -I -B ops/stage.py restore-test
python -I -B ops/stage.py down
```

Use fresh staging resources and run the last command even after a failed test.
The drill uses PostgreSQL's real dump and restore tools on two temporary synthetic databases within the isolated staging container. It verifies complete rows, the owner/time index, the ID sequence and source integrity. It does not read or restore existing user databases, environment files or production archives. CI runs this drill after the staging smoke test.

## Reviewing changes

- Include the smallest regression test that demonstrates the behavior. Keep live credentials and workflow exports out of fixtures.
- For routing changes, hold the mock model busy and verify that local operations remain available.
- For browser changes, try both languages, a narrow viewport, incorrect credentials, a pending write and locking the session.
- For changes to deployment scripts, use a separate test host or the [isolated staging procedure](docs/STAGING.md). Do not start a second Telegram poller.
- Keep [the API reference](docs/ARCHITECTURE.md) aligned with code. Report sensitive findings through the [private reporting process](SECURITY.md).
