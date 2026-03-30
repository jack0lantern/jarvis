# Progress

_Snapshot when memory bank was initialized; keep in sync with reality as you ship._

## Working (expected baseline)

- Python server layout: `main`, `pipeline`, `config`, `auth`, `health`, `orchestrator`, `agents`, `processors`, `db` migrations.
- Client shell: vanilla HTML/JS/CSS + pipecat-js integration (per `07-final-check.md` structure).
- Memory tools: `search_memory`, `save_memory` agents + QA path described in engineering docs.

## In flight / verify

- Align implementation with **`07-final-check.md`** phase checklist (run tests, e2e demos in `planning/demo.md`).

## Not started / future

- pgvector or richer semantic memory if FTS limits show up in production.
- Multi-user auth and strict isolation beyond session tokens.
