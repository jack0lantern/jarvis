# Architectural Decisions Log — Jarvis

## Round 1 (2026-03-26)

### Questions Posed & User Decisions

| # | Decision Area | Options Offered | Recommended | User Choice |
|---|--------------|----------------|-------------|-------------|
| 1 | Primary Language / Runtime | A: TypeScript (Node.js), B: Python, C: Hybrid | A | **A: TypeScript (Node.js)** |
| 2 | Voice Pipeline Architecture | A: Pipecat, B: Custom pipeline, C: OpenAI Realtime API | A | **A: Pipecat (open-source framework)** |
| 3 | LLM Provider | A: Claude (Anthropic), B: GPT-4o, C: Open-source | A | **A: Claude (Anthropic)** |
| 4 | STT / TTS Services | A: Deepgram + ElevenLabs, B: OpenAI Whisper + OpenAI TTS, C: Self-hosted | A | **B: OpenAI Whisper (STT) + OpenAI TTS** |
| 5 | Memory / Persistence | A: PostgreSQL + pgvector, B: SQLite + vector DB, C: Redis | A | **A: PostgreSQL + pgvector** |
| 6 | Client Interface | A: Web app (browser), B: Desktop (Electron/Tauri), C: Mobile (React Native) | A | **A: Web app (browser-based)** |
| 7 | Hosting / Deployment | A: Cloud (AWS/GCP/Vercel), B: Self-hosted, C: Hybrid | A | **Railway** |
