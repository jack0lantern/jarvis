# Jarvis

Real-time voice assistant for frontline workers: Pipecat pipelines, Claude, OpenAI STT/TTS, Daily for transport, PostgreSQL for memory, with GitHub and API integrations behind an HTTP server.

## Requirements

- Python 3.12+
- Docker (optional, for local PostgreSQL)

## Installation

```bash
make setup
```

This creates `.venv`, installs the package in editable mode with dev dependencies, and copies `.env.example` to `.env` if `.env` is missing.

## Configuration

Copy `.env.example` to `.env` and set:

| Variable | Purpose |
|----------|---------|
| `ANTHROPIC_API_KEY` | Claude (LLM) |
| `OPENAI_API_KEY` | STT / TTS |
| `DAILY_API_KEY` | Daily transport |
| `GITHUB_TOKEN` | GitHub agent (optional if omitted) |
| `APP_SECRET` | Auth / session signing |
| `DATABASE_URL` | PostgreSQL connection string |

Optional: `PORT` (default `8080`), `LOG_LEVEL`, `TTS_VOICE`, `API_BASE_URL` / `API_AUTH_TOKEN` for external API features.

## Usage

| Command | Description |
|---------|-------------|
| `make run` | Start the server (`python -m server.main`) |
| `make run-dev` | Same with `LOG_LEVEL=debug` |
| `make migrate` | Run database migrations |
| `make db-up` | Start Postgres 16 in Docker (local dev) |
| `make db-down` | Stop and remove the `jarvis-pg` container |
| `make lint` | Ruff check |
| `make test` | Pytest |
| `make audit` | pip-audit |

After `make db-up`, set `DATABASE_URL` to `postgresql://postgres:localdev@localhost:5432/jarvis`, then `make migrate` before `make run`.

## Project structure

```
server/
  main.py           # HTTP app, static client, /connect, /health
  pipeline.py       # Pipecat session pipeline
  config.py         # Environment-backed settings
  auth.py           # Request authentication
  health.py         # Health checks
  orchestrator/     # Agent orchestration, circuit breaker
  agents/           # Time, GitHub, memory, API data agents + QA
  processors/       # LLM, interrupt, acknowledgment processors
  db/               # Connection pool, migrations
prompts/
  system.md         # System prompt
```

## Documentation and planning

- **[`07-final-check.md`](07-final-check.md)** — Consolidated implementation spec (stack, schema, build phases, system prompt). Start here for build details.
- **[`prd.md`](prd.md)** — Requirements; **[`prd-original.md`](prd-original.md)** — Original PRD (unchanged).
- **`planning/`** — Decision log, draft plan, research notes.
- **Pipeline chain** (decision trail): `01-implementation-plan-post-decisions.md` → `02-architect.md` → `03-audit.md` → `04-eng.md` → `05-sre.md` → `06-ux.md` → `07-final-check.md`.
