# Tech context

## Runtime and stack

| Area | Choice |
|------|--------|
| Server | Python 3.12+ asyncio |
| Voice | pipecat-ai |
| WebRTC | Daily.co |
| LLM | Claude (Anthropic API) |
| STT / TTS | OpenAI (Whisper + TTS) |
| DB | PostgreSQL (FTS for memory) |
| Host | Railway (target) |

## Local development

- **`make setup`** — venv, editable install, `.env` from `.env.example` if missing.
- **`make db-up`** / **`make migrate`** / **`make run`** — see `README.md`.
- Typical `DATABASE_URL` for local Docker Postgres: `postgresql://postgres:localdev@localhost:5432/jarvis`.

## Environment (core)

- `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `DAILY_API_KEY`, `APP_SECRET`, `DATABASE_URL`
- Optional: `GITHUB_TOKEN`, `PORT`, `LOG_LEVEL`, `TTS_VOICE`, `API_BASE_URL`, `API_AUTH_TOKEN`

## Quality commands

- `make lint` (Ruff), `make test` (pytest), `make audit` (pip-audit)

## Prompts

- System prompt: **`prompts/system.md`** (tools, persona, guardrails).
