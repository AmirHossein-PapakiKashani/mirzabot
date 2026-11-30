# Python foundation

This directory is the initial async Python scaffold alongside the legacy PHP application. It does not replace the PHP entrypoints and does not run schema DDL. SQLAlchemy models map the active legacy tables; do not call `Base.metadata.create_all()` against production.

## Local setup

Requires Python 3.12+, MySQL/MariaDB with the existing schema, and Redis for persistent FSM state.

```bash
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'
cp .env.example .env
# Fill in database credentials, bot token, webhook secret and public URL.
uvicorn main:app --host 0.0.0.0 --port 8000
```

For local handler experiments, Redis may be omitted and the app will use aiogram `MemoryStorage`; that is not suitable for production/restarts. Set `SET_WEBHOOK_ON_STARTUP=true` only after the public HTTPS route is available. Payment callbacks deliberately return HTTP 503 until a provider adapter verifies signatures and the billing settlement is implemented; this prevents false payment acknowledgements.

## Implemented foundation

- `bot/`: aiogram router modules, initial state groups, typed callback-data factories and keyboard builders.
- `api/`: FastAPI Telegram webhook with secret-token validation, configurable route, health endpoints in `main.py`, and a deliberately disabled payment webhook placeholder.
- `db/models/`: declarative mappings for the 26 active schema tables, including legacy names and selected indexes/foreign keys. Some source tables declare no primary key; the mapper uses a mapper-only identity key without adding a database constraint.
- `integrations/panels/`: shared async HTTPX transport with per-panel token/cookie session retention, single-flight authentication and one transparent 401/403 re-authentication; initial Marzban adapter and typed response schemas.
- `integrations/payments/`, `services/`, `workers/`: safe interface/service/scheduler scaffolds, not yet connected to real orders or gateways.
- `config.py`: pydantic-settings `.env` configuration; `main.py`: FastAPI lifespan builds asyncmy SQLAlchemy engine/sessionmaker, aiogram Bot/Dispatcher (Redis FSM when configured), and APScheduler with `max_instances=1`.

Before enabling sales, reconcile model metadata against `SHOW CREATE TABLE` from the target database. PHP runtime bootstrap/migrations can create conditional columns/indexes/foreign keys depending on installation history; the original PHP remains authoritative until that comparison and payment/panel contract tests pass.
