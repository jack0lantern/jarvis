# Weather API Integration Design

## Overview

Integrate the National Weather Service (NWS) API into Jarvis as a `query_weather` tool, giving frontline workers voice access to current conditions, forecasts, and severe weather alerts for any US location. Uses the US Census Geocoder to resolve spoken location names to coordinates.

## Architecture

```
User: "What's the weather in Houston?"
    |
Claude selects query_weather(location="Houston", action="current_conditions")
    |
Orchestrator dispatches to WeatherAgent
    |
WeatherAgent:
  1. Geocode "Houston" -> lat/lon  (US Census Geocoder)
  2. GET /points/{lat},{lon}       (NWS -> grid office/coords/station)
  3. GET endpoint for the action   (NWS -> data)
    |
AgentResult -> WeatherQA Validator -> ToolResult back to Claude
    |
Claude speaks: "Currently 82 degrees and partly cloudy in Houston..."
```

## Tool Schema

| Tool | Parameters | Description |
|------|-----------|-------------|
| `query_weather` | `location` (string, required), `action` (enum, required) | Get weather data for a US location |

### Actions

| Action | NWS Endpoint | Returns |
|--------|-------------|---------|
| `current_conditions` | `/stations/{id}/observations/latest` | Temp, wind, humidity, visibility, conditions |
| `forecast` | `/gridpoints/{wfo}/{x},{y}/forecast` | 7-day / 12-hour period forecast |
| `alerts` | `/alerts/active?point={lat},{lon}` | Active severe weather alerts |

## File Structure

```
server/agents/
  weather.py              # WeatherAgent(BaseAgent)
  qa/
    weather_qa.py         # WeatherQA validator
```

## Geocoding

**Nominatim (OpenStreetMap) endpoint:**

```
GET https://nominatim.openstreetmap.org/search
  ?q={location}&format=json&countrycodes=us&limit=5
```

- Accepts flexible input: "Houston", "Austin TX", "123 Main St, Dallas, TX"
- Returns array of results with `lat`, `lon`, `display_name`, and `addresstype`
- Filters to city/town/village results when available, uses first match when all are in the same state
- Requires identifying User-Agent header per Nominatim usage policy

### Disambiguation

When the geocoder returns multiple matches in **different states**:
- Return a non-error `AgentResult` listing the options
- Example: "I found Springfield in Illinois, Missouri, and Massachusetts. Which one did you mean?"
- Claude relays the clarification and waits for the user to specify

### Error Cases

- No matches: "I couldn't find a US location called '{location}'. Could you be more specific?"
- Non-US location: Census returns no matches; error explains NWS is US-only
- Geocoder down: circuit breaker catches it, returns "Weather service is temporarily unavailable"

## Response Formatting

All responses are formatted for spoken voice output and include the resolved location name for confirmation.

### current_conditions

> "Currently 82 degrees and partly cloudy in Houston, Texas. Winds from the south at 12 miles per hour. Humidity at 65 percent."

Includes: temperature (F), conditions text, wind speed/direction, humidity. Omits null fields gracefully.

### forecast

> "Today in Houston: sunny with a high of 88. Tonight: partly cloudy, low of 72. Tomorrow: scattered thunderstorms, high of 84."

Returns the next 3-4 periods (today, tonight, tomorrow, tomorrow night). Claude can summarize further or read more if asked.

### alerts

> "There is 1 active alert for Houston, Texas: a Heat Advisory until Thursday at 7 PM. Headline: excessive heat expected with temperatures up to 105."

No alerts: "No active weather alerts for Houston, Texas."

Multiple alerts listed in severity order. Each alert includes headline + expiration.

## Error Handling & QA

### WeatherQA Validator

Checks for:
- Census Geocoder errors: "no matches found", connection failures
- NWS API errors: 404 (invalid grid point), 500/503 (service outage), rate limit responses
- Malformed/empty data: observation with all null fields (station has no recent data)

### Retry Behavior

- Follows existing orchestrator pattern: up to 3 retries on QA failure
- NWS rate limits: retry after brief pause (~5 seconds per NWS guidance)
- Geocoder/NWS down: circuit breaker opens, returns "Weather service is temporarily unavailable"

### Circuit Breaker

- Failure threshold: 3
- Recovery timeout: 60 seconds
- Shared across all weather actions (single circuit for the whole agent)

### HTTP Client

- `httpx.AsyncClient` with 10-second timeout
- `User-Agent: (jarvis-voice-assistant)` header (NWS requires identifying User-Agent)

## System Prompt Addition

Add to `prompts/system.md`:

```
- `query_weather`: Get current conditions, forecasts, or severe weather alerts
  for any US location. Actions: `current_conditions`, `forecast`, `alerts`.
  Always use this tool for weather questions -- never guess weather data.
```

## Registration

### server/processors/llm.py

- Add `FunctionSchema` for `query_weather` with `location` (string) and `action` (enum: current_conditions, forecast, alerts)
- Register handler function that dispatches to `WeatherAgent` via orchestrator

### server/orchestrator/orchestrator.py

- Register `WeatherAgent` instance for tool name `query_weather`
- Register `WeatherQA` validator for `query_weather`

### No New Environment Variables

NWS API and US Census Geocoder are both free, no-auth public APIs. No configuration needed.

## External APIs

| Service | URL | Auth | Rate Limit |
|---------|-----|------|------------|
| NWS API | `https://api.weather.gov` | User-Agent header only | Reasonable use; retry after ~5s if limited |
| Nominatim (OSM) | `https://nominatim.openstreetmap.org` | User-Agent header | Max 1 req/sec |
