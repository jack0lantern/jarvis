# Jarvis — Research-Refined MVP PRD

## Company Research Summary

### Business Model
- **Revenue**: Hardware sales (EC1 ear computer) + software/platform subscriptions for enterprise customers
- **Pricing**: Enterprise B2B; per-seat or per-device licensing with pilot-to-contract pipeline
- **Value proposition**: Voice-first AI wearable that gives frontline workers instant, hands-free access to digital systems and real-time information — "industrial AirPods + JARVIS"
- **Go-to-market**: Paid pilots with marquee enterprises (Delta Airlines, Nucor) and DoD contracts; expand vertically into construction, aviation, manufacturing, defense

### Target Audience
- **Primary users**: Frontline workers in construction, aviation, manufacturing, steel, defense
- **Jobs-to-be-done**:
  - Get instant answers to operational questions without stopping work
  - Access cross-team information in real time during high-stakes decisions
  - Recall prior conversations and decisions across shifts
  - Query live data feeds and systems hands-free
- **Pain points**: No hands/eyes available for screens; current radio/walkie-talkie systems have no data layer; latency kills in safety-critical environments; information silos across teams
- **Behavioral patterns**: Operate in noisy environments; short, directive utterances; need immediate confirmation that the system heard and is working; zero tolerance for hallucinated data

### Product Offering
- **Hardware**: EC1 ear computer (industrial earbuds with noise management)
- **Software**: AI voice assistant ("Jarvis") — LLM-powered, real-time, persistent memory, integrations with enterprise data sources
- **Platform type**: Vertical SaaS + hardware; voice-first interaction model

### Competitive Landscape
| Competitor | Focus | Differentiation vs Jarvis |
|---|---|---|
| **ProGlove (ActivityAI)** | Back-of-hand wearable + voice for warehouse logistics | Jarvis: ear-form-factor, deeper LLM reasoning, broader industry coverage |
| **aiOla** | ASR for frontline workers, 120+ languages, noisy environments | Jarvis: full conversational AI (not just ASR), persistent memory, agent capabilities |
| **Observe.AI** | Contact center voice AI | Jarvis: field-deployed (not call center), hardware-integrated |
| **Sensory** | Embedded on-device voice AI for many device types | Jarvis: LLM-powered intelligence vs keyword/command voice control |
| **Generic voice assistants (Alexa, Siri, Google)** | Consumer-first, general purpose | Jarvis: industrial-grade, enterprise data integration, zero hallucination policy, memory |

**Frontier's moat**: Vertically integrated hardware+software for industrial environments; real deployments in safety-critical sectors; voice-first UX designed for zero-screen, noisy, high-stakes conditions.

---

## Product Overview

### What We Are Building
Jarvis is a real-time voice assistant powered by frontier LLMs, delivered as the software brain of Frontier Audio's ear computer hardware. It provides frontline workers with a natural, low-latency conversational interface to query live data, access GitHub repositories, recall prior conversations, and perform agentic tasks — all hands-free, with zero tolerance for hallucinations.

### Problem Statement
Frontline workers require accurate, reliable, and instantaneous cross-team information. In high-stakes environments (construction sites, factory floors, aircraft maintenance), decisions are made in seconds with zero tolerance for latency or data inaccuracies. Existing solutions either require screen interaction (impossible with hands/eyes occupied), lack intelligent reasoning (basic radio/walkie-talkie), or hallucinate (consumer AI assistants). There is no voice-first AI assistant purpose-built for industrial frontline work.

### MVP Goals (Success Criteria)
1. **Sub-second perceived latency**: User never waits in silence — system provides audible feedback within 500ms of utterance end
2. **Zero hallucinations on factual queries**: 100% accuracy on GitHub data and API data queries; explicit "I don't know" on unknowns
3. **Conversation continuity**: Users can reference prior sessions and get accurate recall
4. **Natural conversation flow**: No awkward pauses; interruptible; audible "working on it" cues
5. **Daily-driver UX**: Testers voluntarily use it daily within 1 week of onboarding

---

## Primary User Personas

### Persona 1: Field Operator ("Mike")
- **Role**: Construction site foreman / manufacturing floor lead
- **Context**: On-site, hands occupied, noisy environment, wearing Frontier EC1
- **Goals**: Get instant answers about schedules, safety protocols, team assignments; recall yesterday's briefing; report status hands-free
- **Frustrations**: Has to stop work to check a tablet/phone; radio gives garbled answers from whoever picks up; information is scattered across systems
- **Tech comfort**: Uses smartphone daily but not for complex workflows; comfortable with voice commands

### Persona 2: Engineering Team Lead ("Sarah")
- **Role**: Software engineering lead managing repos and deployments
- **Context**: Splitting time between desk and site visits; needs to stay on top of PRs, issues, and CI status
- **Goals**: Query GitHub repos by voice (open PRs, recent merges, issue status); get summaries without opening a laptop; delegate issue analysis to Jarvis
- **Frustrations**: Context-switching between field and desk; misses critical PR comments; has to open multiple browser tabs to get status

### Persona 3: Operations Manager ("Dave")
- **Role**: Shift operations manager at an industrial facility
- **Context**: Moves between areas; needs real-time data from APIs (production metrics, sensor data); manages cross-team communication
- **Goals**: Query live API data by voice ("What's the current throughput on Line 3?"); get alerts on anomalies; recall what he asked about yesterday
- **Frustrations**: Data is 3+ minutes stale by the time he checks a dashboard; can't carry a laptop on the floor; forgets to follow up on earlier queries

---

## Core User Journeys

### Journey 1: Natural Conversation with Memory
**Entry point**: User says "Hey Jarvis" or presses hardware button

| Step | User Action | System Response | UX Notes |
|------|------------|-----------------|----------|
| 1 | "Hey Jarvis, yesterday I asked about the production numbers for Line 4 — what did you tell me?" | Jarvis retrieves conversation history, summarizes prior exchange | Acknowledge within 300ms; if retrieval takes >1s, say "Let me check our conversation from yesterday…" |
| 2 | "Right, and has that number changed since then?" | Queries live API for current Line 4 data, compares to yesterday's answer | Reference the prior context seamlessly |
| 3 | "Thanks, remind me about this tomorrow" | Confirms reminder is set | Simple acknowledgment |

**Edge cases**: No matching conversation found → "I don't have a record of us discussing that. Could you give me more context?"; Ambiguous date reference → clarify
**Emotional consideration**: User must feel heard and understood, not interrogated. Fast acknowledgment is critical to trust.

### Journey 2: GitHub Repository Query
**Entry point**: Active conversation or cold start

| Step | User Action | System Response | UX Notes |
|------|------------|-----------------|----------|
| 1 | "Jarvis, what are the open PRs on the frontend repo?" | Lists open PRs with titles, authors, and age | Keep list concise — top 5 with option to hear more |
| 2 | "Tell me about PR #42" | Summarizes PR description, comments, review status, CI status | Use structured spoken format: "PR 42 by Sarah, titled X, has 3 comments and is awaiting review" |
| 3 | "Any issues related to the auth module?" | Searches issues, returns relevant matches | If many results, summarize count and top 3 |

**Edge cases**: Invalid repo URL → ask user to confirm; private repo → explain access limitation; rate limiting → "GitHub is throttling requests, I'll try again in a moment"
**Emotional consideration**: Developer asking quick questions should feel like talking to a knowledgeable teammate, not a search engine.

### Journey 3: Live API Data Query
**Entry point**: Active conversation or cold start

| Step | User Action | System Response | UX Notes |
|------|------------|-----------------|----------|
| 1 | "What's the current status of Sensor Bank A?" | Fetches latest API data (refreshed every 3 min), returns current values | Always state data freshness: "As of 2 minutes ago, Sensor Bank A shows…" |
| 2 | "Is that normal?" | Compares to historical patterns or thresholds if available; otherwise states what it can and cannot assess | If no baseline data: "I can tell you the current reading but I don't have historical thresholds configured yet" |
| 3 | "Alert me if it goes above 90" | Explains current capability honestly | If not supported yet: "I can't set real-time alerts yet, but I can check for you next time you ask" |

**Edge cases**: API down → "I'm unable to reach the data source right now. I'll let you know when it's back"; stale data (>5 min) → warn user about staleness
**Emotional consideration**: Frontline user is making safety decisions — accuracy and honesty about data freshness are non-negotiable.

### Journey 4: Interruption and Control
**Entry point**: Mid-conversation

| Step | User Action | System Response | UX Notes |
|------|------------|-----------------|----------|
| 1 | Jarvis is mid-response, giving a long answer | (speaking) | — |
| 2 | "Quiet, Jarvis" or "Stop" | Immediately stops speaking, emits brief confirmation tone | Interrupt latency <200ms; no "okay, I'll stop talking now" — just stop |
| 3 | "Actually, skip to the summary" | Provides condensed version of what it was explaining | Demonstrates conversational awareness |

**Edge cases**: Accidental interrupt (ambient noise) → need robust wake-word / interrupt detection to avoid false positives
**Emotional consideration**: User must feel in control at all times. The assistant is subordinate, not a peer who gets to finish their point.

### Journey 5: Self-Awareness and Capability Discovery
**Entry point**: New user or curious user

| Step | User Action | System Response | UX Notes |
|------|------------|-----------------|----------|
| 1 | "What can you do, Jarvis?" | Lists capabilities in natural speech: conversation memory, GitHub queries, API data access, and current limitations | Keep it under 20 seconds; offer "want me to go deeper on any of these?" |
| 2 | "Can you order parts for me?" | "I can't place orders right now, but I can look up part information if you have an API for that" | Honest, helpful, suggests what IS possible |

**Emotional consideration**: User should walk away confident in what Jarvis can and cannot do. No overselling.

---

## Feature Scope (MVP)

### Must-Have (P0)
| Feature | Description | Impact | Effort |
|---------|-------------|--------|--------|
| **Real-time voice conversation** | Streaming STT → LLM → TTS pipeline with <1s perceived latency | Critical — core product | High |
| **Natural conversation cadence** | Filler acknowledgments, "thinking" cues, no dead air | Critical — daily-driver UX | Medium |
| **Interruptibility** | User can stop Jarvis mid-response; immediate halt | Critical — user control | Medium |
| **Conversation memory** | Persistent cross-session memory; recall prior Q&A by reference | High — key differentiator | High |
| **GitHub integration** | Ingest public GitHub URL; query PRs, issues, comments, merges | High — required by spec | Medium |
| **API data integration** | Query provided API; always use latest data (3-min refresh cycle) | High — required by spec | Medium |
| **Zero hallucination guardrails** | Factual queries answered only from data sources; "I don't know" fallback | Critical — safety requirement | Medium |
| **Self-awareness responses** | Knows and communicates its own capabilities and limitations | Medium — trust building | Low |
| **Audible status feedback** | Audio cues when processing, errors, or delays | High — fills silence | Low |

### Explicitly Excluded from MVP (P1/P2 — Later)
| Feature | Reason for exclusion |
|---------|---------------------|
| **Mobile app (Kotlin/Swift)** | Bonus feature; MVP targets Frontier hardware or web interface first |
| **Passive/background mode** | Requires always-on listening infrastructure; defer to post-MVP |
| **Multi-user (10+ simultaneous)** | MVP validates single-user experience first; scalability in next phase |
| **User sign-in and personalization** | Requires auth infrastructure; add after core voice loop is solid |
| **End-to-end agent (auto-fix issues, open PRs)** | High complexity; risk of unintended actions; defer until trust is established |
| **Real-time alerting** | Requires persistent monitoring infrastructure; out of MVP scope |

---

## UX Principles

1. **Voice-first, always**: Every interaction must work without a screen. UI exists only as a companion/debug view, never a dependency.
2. **Sub-second acknowledgment**: The user must hear something (a tone, a word, a filler) within 500ms of finishing their utterance. Silence is failure.
3. **Honest over helpful**: Never fabricate an answer. "I don't know" with a suggestion of where to look beats a confident wrong answer. In frontline environments, wrong data can be dangerous.
4. **Brevity by default, depth on demand**: Responses are short and spoken-friendly. User can always ask "tell me more" to go deeper.
5. **User is in control**: Interruptions are instant. Jarvis never talks over the user. Jarvis never initiates conversation unless explicitly configured to.
6. **Conversational, not robotic**: Natural language, contractions, appropriate pacing. Avoid reading out structured data verbatim — summarize for the ear.
7. **Transparent about state**: Always communicate what Jarvis is doing ("Checking GitHub…", "Pulling the latest data…") and what it cannot do.

---

## Competitive Differentiation

### What Makes This MVP Meaningfully Different
1. **LLM-powered reasoning, not keyword matching**: Unlike Sensory or basic voice command systems, Jarvis understands context, handles ambiguity, and reasons about complex queries.
2. **Persistent conversational memory**: No competitor in the industrial voice space offers cross-session memory. Workers can pick up where they left off across shifts.
3. **Zero hallucination policy with data source grounding**: While consumer assistants (Alexa, Siri, Google) freely hallucinate, Jarvis only answers factual queries from verified data sources (GitHub API, provided APIs) and explicitly declines when unsure.
4. **Natural conversation cadence**: Designed for the ear, not the screen. Audible thinking cues, interruptibility, and spoken-optimized response formatting — unlike competitors who read out text-formatted data.
5. **Vertical integration with Frontier hardware**: Purpose-built for the EC1 ear computer; optimized for noisy industrial environments, hands-free operation, and the specific acoustic profile of the hardware.

### UX Advantages vs Competitors
- **vs ProGlove ActivityAI**: Deeper reasoning (LLM vs scripted responses); ear-based vs hand-based (truly hands-free)
- **vs aiOla**: Full conversational AI with memory vs speech recognition + form filling
- **vs generic assistants**: Industrial-grade accuracy guarantees; enterprise data integration; no consumer distractions
