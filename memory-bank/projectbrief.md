# Project brief — Jarvis

## What it is

Jarvis is a **real-time voice assistant** for Frontier Audio’s frontline worker platform: natural, low-latency speech in/out, **persistent conversation memory**, GitHub and external API access via tools, and **zero-hallucination** guardrails. Voice-first; web UI supports the session (push-to-talk, transcript, status).

## MVP goal

Ship a **web-based MVP on Railway**, validated by daily use within about a week of onboarding. Single-user / session-scoped memory for the pilot; harden auth and isolation before multi-tenant.

## Non-goals (MVP)

- Full semantic (embedding) memory — MVP uses PostgreSQL **full-text search** + recency; pgvector is a later upgrade path.
- Heavy client frameworks — **vanilla HTML/CSS/JS** + pipecat-js per final engineering review.

## Authoritative specs

- **`07-final-check.md`** — consolidated stack, schema, phases, system prompt.
- **`prd.md`** — product requirements.
