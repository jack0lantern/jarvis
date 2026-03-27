# Jarvis — Real-Time Voice Assistant MVP

> A voice-first AI assistant powered by Claude for Frontier Audio's frontline worker platform. Persistent memory, GitHub integration, live API data, zero hallucinations.

## Project Structure

### Original Input
- **[`prd-original.md`](prd-original.md)** — Verbatim PRD as provided (never modified)
- **[`prd.md`](prd.md)** — Research-refined PRD with company research, personas, user journeys, and competitive analysis. This is the requirements document used for all planning.

### Planning Artifacts (`planning/`)
- **[`planning/draft-implementation-plan.md`](planning/draft-implementation-plan.md)** — First-pass implementation plan before architectural decisions
- **[`planning/decisions.md`](planning/decisions.md)** — Architectural decision log (language, framework, LLM, hosting, etc.)
- **[`planning/prd-research-notes.md`](planning/prd-research-notes.md)** — Company and competitive landscape research

### Pipeline Chain (ordered)
| # | File | Stage |
|---|------|-------|
| 1 | [`01-implementation-plan-post-decisions.md`](01-implementation-plan-post-decisions.md) | Implementation plan with user's architectural decisions merged |
| 2 | [`02-architect.md`](02-architect.md) | Architect review — corrected Pipecat architecture to Python server, simplified memory to FTS |
| 3 | [`03-audit.md`](03-audit.md) | Security & compliance audit — auth gate, rate limiting, input validation, audit logging |
| 4 | [`04-eng.md`](04-eng.md) | Engineering architecture — orchestrator + agent + QA pattern, parallel execution, build phases |
| 5 | [`05-sre.md`](05-sre.md) | SRE review — circuit breakers, graceful shutdown, Railway MCP deployment plan, SLOs |
| 6 | [`06-ux.md`](06-ux.md) | UX review — first-run experience, push-to-talk, live STT display, error messages, voice persona |
| 7 | [`07-final-check.md`](07-final-check.md) | **Final consolidated plan** — definitive architecture, project structure, build phases, system prompt |

## How to Use This Folder

**`07-final-check.md`** is the definitive implementation specification. Start there.

It contains:
- Final stack decisions (Python + Pipecat + Claude + OpenAI STT/TTS + PostgreSQL + Railway)
- Complete project structure with every file described
- Database schema (copy-paste ready SQL)
- Claude system prompt (complete)
- 6 build phases with specific tasks and exit criteria
- SLOs, risk register, and error handling specifications

The earlier files (01-06) document the decision trail and can be referenced for context on why specific choices were made.

## Git Repository

This folder is a git repository (initialized at plan completion). The `.gitignore` is configured for the Python + PostgreSQL + Railway stack chosen in the planning process.
