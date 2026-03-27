# Draft Implementation Plan — Jarvis MVP

## Overview
Build a real-time voice assistant with persistent memory, GitHub integration, and API data querying. Voice-first UX with sub-second acknowledgment, interruptibility, and zero hallucination guardrails.

## Major Components
1. **Voice Pipeline**: Streaming STT → LLM → TTS with real-time audio transport
2. **Conversation Engine**: LLM orchestration with system prompts, tool use, and response streaming
3. **Memory System**: Persistent cross-session conversation storage and retrieval
4. **GitHub Integration**: GitHub API client for repos, PRs, issues, comments
5. **API Data Integration**: Configurable API connector with 3-min refresh caching
6. **Audio Transport Layer**: WebSocket/WebRTC for real-time bidirectional audio
7. **Client Interface**: Minimal UI (web or hardware-connected) for voice interaction
8. **Interruption Handler**: Real-time barge-in detection and response cancellation

## Milestones
### M1: Voice Loop (Core)
- Streaming STT → LLM → TTS pipeline working end-to-end
- Sub-second first-byte response
- Audible acknowledgment cues
- Interruptibility

### M2: Conversation Memory
- Persistent storage of conversations
- Retrieval by semantic query ("what did I ask yesterday about X")
- Cross-session continuity

### M3: GitHub Integration
- Ingest public GitHub repo URL
- Query: open PRs, issues, comments, recent merges
- Summarize PR details in spoken-friendly format

### M4: API Data Integration
- Connect to provided API spec
- 3-minute refresh caching
- Data freshness reporting in responses

### M5: Polish & Guardrails
- Zero hallucination enforcement (grounded responses only)
- Self-awareness responses
- Edge case handling (API down, GitHub rate limits, no conversation found)
- Audio status cues (processing, error, delay)

## Open Architectural Decisions (Need User Input)
See decisions section — these are blockers for finalizing the plan.
