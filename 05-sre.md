# SRE Review — Jarvis MVP

## 1. SRE Critical Review

### Critical

| Issue | Impact | Severity |
|-------|--------|----------|
| **Single-process monolith with no restart strategy** | If the Python process crashes (unhandled exception, OOM, Pipecat bug), all active voice sessions die instantly. No audio, no warning. User hears silence. | Critical |
| **Daily.co as single point of failure for all audio** | Every voice interaction routes through Daily. If Daily has an outage, Jarvis is 100% down with zero fallback. No degraded mode. | Critical |
| **No graceful shutdown on deploy** | Railway restarts the process on each deploy. Active voice conversations are severed without warning. Users mid-sentence hear nothing. | Critical |

### High

| Issue | Impact | Severity |
|-------|--------|----------|
| **No connection pooling limits on PostgreSQL** | asyncpg pool without explicit min/max connections. Under load or with leaked connections, could exhaust Railway PostgreSQL connection limit (typically 20-100 depending on plan). | High |
| **No circuit breaker on external APIs** | If OpenAI STT/TTS or Anthropic API is degraded (slow, 500s), every request hangs or fails. No fast-fail path. Pipeline latency balloons, user hears nothing. | High |
| **API data polling loop is unbounded** | 3-minute polling runs forever in a background task. No error handling mentioned for repeated failures. If the external API is down for hours, this loop silently fails or accumulates errors. | High |
| **No memory/CPU resource limits** | Python process with concurrent voice pipeline + LLM streaming + DB queries. No memory limit means a slow leak or large conversation history could OOM the Railway container. | High |
| **Structured logging defined but no log aggregation or alerting** | Logs go to stdout → Railway log viewer. No alerts on errors, no dashboards, no way to know Jarvis is broken until a user complains. | High |

### Medium

| Issue | Impact | Severity |
|-------|--------|----------|
| **Database migrations run on startup** | If a migration fails, the entire service fails to start. On Railway, this means the deploy fails and the previous version continues running (acceptable). But there's no rollback path for the migration itself. | Medium |
| **No backup strategy for PostgreSQL** | Conversation memory is the product's key differentiator. Railway PostgreSQL has point-in-time recovery on some plans, but this isn't verified or documented. | Medium |
| **Session/room cleanup** | Daily rooms created for each session. No cleanup — rooms accumulate. Daily free tier has limits. | Medium |
| **No load shedding** | If somehow multiple users connect (shared URL leak, testing), the single process tries to handle all of them. No queue, no rejection, no "busy" response. | Medium |

### Low

| Issue | Impact | Severity |
|-------|--------|----------|
| **No synthetic monitoring** | No automated check that Jarvis is actually working end-to-end (can it hear + respond?). Health check only verifies process is running + DB is connected. | Low |
| **TTS voice selection not configurable without redeploy** | Minor, but prevents quick iteration on voice quality. | Low |

---

## 2. Architectural Improvements

### Resilience Patterns

**Circuit breakers** for all external APIs:
```python
class CircuitBreaker:
    """Simple circuit breaker with three states: closed, open, half-open."""
    def __init__(self, failure_threshold=3, recovery_timeout=30):
        self.failures = 0
        self.threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.state = "closed"
        self.last_failure_time = None

    async def call(self, func, *args, **kwargs):
        if self.state == "open":
            if time.time() - self.last_failure_time > self.recovery_timeout:
                self.state = "half-open"
            else:
                raise CircuitOpenError(f"Circuit open, retry after {self.recovery_timeout}s")

        try:
            result = await func(*args, **kwargs)
            self.failures = 0
            self.state = "closed"
            return result
        except Exception as e:
            self.failures += 1
            self.last_failure_time = time.time()
            if self.failures >= self.threshold:
                self.state = "open"
            raise
```

Apply to: OpenAI STT API, OpenAI TTS API, Anthropic API, GitHub API, External data API.

**Graceful degradation hierarchy**:
1. All APIs healthy → full functionality
2. GitHub API down → "I can't reach GitHub right now, but I can help with other things"
3. External API down → "Data API is unavailable, last cached data is from [time]"
4. Anthropic API down → "I'm having trouble thinking right now. Please try again in a moment." (audible)
5. OpenAI STT/TTS down → **hard down** — no voice without these. Health check fails, Railway shows unhealthy.

**Graceful shutdown**:
```python
async def shutdown_handler(signal):
    logger.info("shutdown_initiated", signal=signal)
    # Stop accepting new Daily rooms
    # Wait for active pipeline to finish current response (max 10s timeout)
    # Close DB pool
    # Exit
```

### Connection Pool Configuration

```python
pool = await asyncpg.create_pool(
    DATABASE_URL,
    min_size=2,
    max_size=10,  # Railway starter: 20 connections; leave headroom
    max_inactive_connection_lifetime=300,
    command_timeout=10,
)
```

### API Polling Resilience

```python
async def poll_api_data():
    consecutive_failures = 0
    while True:
        try:
            data = await fetch_api()
            await cache_data(data)
            consecutive_failures = 0
        except Exception as e:
            consecutive_failures += 1
            logger.error("api_poll_failure", attempt=consecutive_failures, error=str(e))
            if consecutive_failures >= 10:
                logger.critical("api_poll_sustained_failure", count=consecutive_failures)
                # Don't stop polling — just keep trying with backoff

        backoff = min(180, 180 * (1.5 ** min(consecutive_failures, 5)))
        await asyncio.sleep(backoff if consecutive_failures > 0 else 180)
```

---

## 3. Revised Implementation Plan

### System Architecture Overview

```
                                        ┌─────────────────────────┐
                                        │      Railway Platform    │
┌──────────────┐                        │                         │
│ Browser      │    Daily WebRTC        │  ┌───────────────────┐  │
│ (pipecat-js) │◄──────────────────────►│  │ Jarvis Service    │  │
│              │                        │  │ (Python, 512MB)   │  │
│              │    HTTPS               │  │                   │  │
│              │◄──────────────────────►│  │ /health          │  │
└──────────────┘                        │  │ /room-token      │  │
                                        │  │ /static/*        │  │
                                        │  │                   │  │
                                        │  │ Pipecat Pipeline  │  │
                                        │  │ Orchestrator      │  │
                                        │  │ Agents            │  │
                                        │  │ Circuit Breakers  │  │
                                        │  └────────┬──────────┘  │
                                        │           │             │
                                        │  ┌────────┴──────────┐  │
                                        │  │ PostgreSQL        │  │
                                        │  │ (Railway addon)   │  │
                                        │  │ TLS, encrypted    │  │
                                        │  └───────────────────┘  │
                                        └─────────────────────────┘
                                                    │
                              ┌──────────────────────┼──────────────────────┐
                              │                      │                      │
                     ┌────────┴───────┐    ┌────────┴───────┐    ┌────────┴───────┐
                     │ Anthropic API  │    │ OpenAI API     │    │ Daily.co       │
                     │ (Claude LLM)  │    │ (STT + TTS)    │    │ (WebRTC rooms) │
                     └────────────────┘    └────────────────┘    └────────────────┘
```

### Component Breakdown

| Component | Responsibility | Failure Mode | Recovery |
|-----------|---------------|-------------|----------|
| **Pipecat Pipeline** | Audio transport, STT/TTS processing | Process crash, transport disconnect | Railway auto-restart; client reconnect |
| **JarvisLLMProcessor** | Claude conversation + tool dispatch | API timeout, tool failure | Circuit breaker on Claude; tool failures return error to Claude for graceful response |
| **Orchestrator** | Tool dispatch, parallel execution, QA | Individual agent failure | Retry + QA loop (3 attempts); error result to Claude |
| **MemoryAgent** | Conversation storage + retrieval | DB connection failure | Circuit breaker; degrade to "memory unavailable" |
| **GitHubAgent** | GitHub API queries | Rate limit, API error | Circuit breaker; inform user |
| **ApiDataAgent** | External API polling + queries | API down, stale data | Serve cached data with staleness warning |
| **PostgreSQL** | Persistence | Connection exhaustion, disk full | Pool limits; Railway managed recovery |
| **Daily.co** | WebRTC rooms | Outage | Hard dependency — service is down |

### Data Flow

**Happy path** (latency budget):
```
User speaks (variable)
  → Daily WebRTC transport (~50ms)
  → OpenAI Whisper STT (~300ms streaming)
  → Claude LLM first token (~200ms)
  → [Tool calls if needed: +200-500ms]
  → OpenAI TTS first audio chunk (~200ms streaming)
  → Daily WebRTC transport (~50ms)
  ≈ 800ms to first audio (no tools)
  ≈ 1000-1300ms to first audio (with tools)
```

**Error path**: At any stage, circuit breaker trips → graceful error audio to user → log event → recover on next request.

### Deployment Strategy

**Zero-downtime aspiration** (limited by monolith):
- Railway deploys by spinning up new instance, health-checking, then routing traffic
- Existing voice sessions on old instance will be severed (unavoidable with monolith + WebRTC)
- Mitigation: deploy during low-usage windows for MVP; log active sessions and warn if >0

**Deploy process**:
1. Push to main → Railway auto-build
2. Railway builds Docker image
3. Starts new container, runs health check (`/health`)
4. If healthy: routes traffic to new container, kills old
5. If unhealthy: keeps old container, marks deploy as failed

### Railway Deployment Plan (MCP Operations)

#### Initial Setup

1. **Verify CLI status**: `check-railway-status` — confirm authenticated and workspace is linked
2. **Create project**: `create-project-and-link` with name "jarvis" in the team workspace
3. **Link environment**: `link-environment` to production (Railway creates "production" by default)

#### Services

4. **Create web service**: `link-service` — link the main Jarvis Python service to the repo
   - Start command: `python -m jarvis.server.main`
   - Port: 8080
   - Health check: HTTP GET `/health`

5. **Add PostgreSQL**: Deploy PostgreSQL addon via Railway dashboard (or template). Railway auto-provisions and injects `DATABASE_URL`.

#### Configuration and Secrets

6. **Set variables** via `set-variables` for the production environment:
   ```
   ANTHROPIC_API_KEY=<secret>
   OPENAI_API_KEY=<secret>
   DAILY_API_KEY=<secret>
   GITHUB_TOKEN=<secret>
   APP_SECRET=<secret>
   API_BASE_URL=<value>
   API_AUTH_TOKEN=<secret>
   PORT=8080
   LOG_LEVEL=info
   NODE_ENV=production
   ```
   Use `skipDeploys: true` when setting multiple vars to avoid triggering a deploy per variable.

7. **Verify variables**: `list-variables` to confirm all required vars are set for the environment.

#### Deploy Pipeline

8. **Initial deploy**: `deploy` with `workspacePath` pointing to the repo root, targeting production environment and the jarvis web service.

9. **Verify deploy**:
   - `list-deployments` to get the latest deployment ID
   - `get-logs` with deployment ID for build logs — verify Docker build succeeded
   - `get-logs` for deploy logs — verify health check passed

#### Networking

10. **Generate domain**: `generate-domain` for the web service — Railway provides a `*.up.railway.app` subdomain with auto-TLS.

11. **Custom domain** (later): Add via Railway dashboard, configure DNS CNAME, verify.

#### Staging Environment (Post-MVP)

12. **Create staging**: `create-environment` named "staging"
13. **Clone variables**: `set-variables` for staging with test API keys
14. **Deploy to staging first**: All deploys go staging → verify → production

#### Observability on Railway

- **Build failures**: `get-logs` with build log type for the failed deployment (get ID from `list-deployments`)
- **Runtime errors**: `get-logs` with deploy log type, filter for ERROR/CRITICAL
- **Health check failures**: Railway dashboard shows health check status; `get-logs` for details
- **Latency spikes**: Check logs for `latency_ms` fields in structured output

#### Rollback and Recovery

- **Rollback**: Identify last known-good deployment via `list-deployments` (check status field). Redeploy that commit by pushing a revert or using Railway's manual redeploy.
- **Database rollback**: Migrations are additive-only (no destructive migrations in MVP). If a migration is bad, fix forward.
- **Variable rollback**: `set-variables` to restore previous values. Use `skipDeploys: true` if restoring multiple, then trigger a single `deploy`.
- **Total recovery**: If environment is broken, create new environment via `create-environment`, clone variables, deploy.

### Observability Plan

| Layer | Tool | What It Captures |
|-------|------|-----------------|
| **Application logs** | Structured JSON to stdout | Pipeline events, tool calls, errors, latency |
| **Railway logs** | Railway log viewer / `get-logs` | Build logs, deploy logs, runtime stdout/stderr |
| **Health checks** | `/health` endpoint | Process alive, DB connected, pipeline running |
| **API spend** | Anthropic/OpenAI dashboards | Cost tracking, usage anomalies |
| **Uptime** | Railway health check + optional external ping (UptimeRobot free tier) | Is the service responding? |

**Key log events** (structured JSON):
```json
{"event": "utterance_received", "session_id": "abc", "ts": "..."}
{"event": "stt_complete", "session_id": "abc", "latency_ms": 280, "ts": "..."}
{"event": "tool_call_dispatched", "tool": "query_github", "session_id": "abc", "ts": "..."}
{"event": "tool_call_complete", "tool": "query_github", "latency_ms": 450, "success": true, "ts": "..."}
{"event": "qa_validation", "tool": "query_github", "passed": true, "ts": "..."}
{"event": "llm_first_token", "session_id": "abc", "latency_ms": 190, "ts": "..."}
{"event": "tts_first_audio", "session_id": "abc", "latency_ms": 210, "ts": "..."}
{"event": "response_complete", "session_id": "abc", "total_latency_ms": 1130, "ts": "..."}
{"event": "circuit_breaker_open", "service": "openai_stt", "ts": "..."}
{"event": "error", "component": "github_agent", "error": "rate_limited", "ts": "..."}
```

### Failure Handling Strategy

| Failure | Detection | Response | Recovery |
|---------|-----------|----------|----------|
| **Process crash** | Railway health check fails | Railway auto-restarts container | ~10-30s downtime; client shows disconnect, auto-reconnects |
| **Daily outage** | WebRTC connection fails | Client shows "connection lost" | Poll for reconnection; no server-side mitigation |
| **OpenAI API degraded** | Circuit breaker trips (3 failures in 60s) | Health check returns degraded; active sessions get "I'm having voice trouble" | Circuit half-opens after 30s, retries |
| **Anthropic API degraded** | Circuit breaker trips | "I'm having trouble thinking right now" (pre-recorded TTS) | Same circuit breaker recovery |
| **PostgreSQL down** | Connection pool errors | Memory tools return "unavailable"; conversation continues without memory | Pool auto-reconnects; Railway manages PG |
| **External API down** | Polling failures (10+ consecutive) | Serve stale cached data with warning | Continue polling with backoff |
| **Memory exhaustion** | OOM kill | Railway restarts container | Investigate logs; add memory limit or fix leak |
| **Deploy breaks service** | Health check fails on new container | Railway keeps old container running | Fix code, push new commit; or revert commit |

### Rollback and Recovery Plan

**Code rollback**:
1. `git revert HEAD` or `git push` the last-known-good commit
2. Railway auto-deploys from the push
3. Verify via `list-deployments` + `get-logs`

**Configuration rollback**:
1. `list-variables` to see current state
2. `set-variables` with `skipDeploys: true` to restore previous values
3. `deploy` to apply

**Database recovery**:
- Railway PostgreSQL has automated backups (plan-dependent)
- Migrations are additive-only: no DROP TABLE, no column removal in MVP
- If bad data: manual SQL fix via Railway's DB connect feature

---

## 4. Operability Checklist

### Monitoring / Alerting Readiness

- [ ] `/health` endpoint returns: process alive, DB connected, pipeline state
- [ ] Structured JSON logs for all pipeline events with session_id and latency_ms
- [ ] External uptime monitor (UptimeRobot free tier) pinging `/health` every 60s
- [ ] Anthropic spend alerts configured ($ threshold)
- [ ] OpenAI spend alerts configured ($ threshold)
- [ ] Railway deploy notifications (email/webhook on deploy success/failure)

### SLO Definitions (MVP)

| SLO | Target | Measurement |
|-----|--------|-------------|
| **Availability** | 95% uptime (allows ~36 min/day downtime for deploys, issues) | UptimeRobot `/health` checks |
| **Voice latency (no tools)** | p50 < 800ms, p95 < 1500ms (utterance end → first audio) | Application logs: `response_complete.total_latency_ms` |
| **Voice latency (with tools)** | p50 < 1300ms, p95 < 2500ms | Application logs filtered by tool call presence |
| **Factual accuracy** | 0 hallucinations on tool-grounded queries | Manual testing + log audit of tool call patterns |
| **Interruption latency** | < 200ms from user speech to TTS cancellation | Application logs: barge-in events |

### Runbook Completeness

- [ ] **Runbook: Service won't start** — Check `get-logs` (build), verify env vars (`list-variables`), check DB connectivity
- [ ] **Runbook: High latency** — Check logs for slow pipeline stages, check OpenAI/Anthropic status pages, check circuit breaker states
- [ ] **Runbook: No voice audio** — Check Daily.co status, verify `DAILY_API_KEY`, check client WebRTC connectivity
- [ ] **Runbook: Memory not working** — Check DB connection, verify migrations ran, check `search_memory` tool call logs
- [ ] **Runbook: API spend spike** — Check rate limiter logs, verify session limits, check for stuck/looping clients
- [ ] **Runbook: Deploy rollback** — `git revert`, push, verify via `list-deployments`

### Incident Response Preparedness

- [ ] On-call: single developer (MVP) with Railway mobile notifications
- [ ] Escalation: if service is down >30 min and on-call can't resolve, escalate to team lead
- [ ] Communication: for pilot customers, email/Slack notification of extended outages
- [ ] Post-incident: write brief incident report in `planning/incidents/` — what broke, why, fix, prevention

### Load Testing Strategy

MVP is single-user, but validate basic capacity:

- [ ] **Single session sustained**: 30 minutes continuous conversation, verify no memory leaks, latency stability
- [ ] **Rapid utterances**: 30 utterances in 60 seconds — verify rate limiter kicks in, no crashes
- [ ] **Large conversation history**: 500+ messages in history — verify memory search stays fast (<500ms)
- [ ] **Concurrent session attempt**: 2 sessions simultaneously — verify one is rejected gracefully (not silently broken)
- [ ] **API failure simulation**: Kill external API access mid-conversation — verify graceful degradation, not crash
