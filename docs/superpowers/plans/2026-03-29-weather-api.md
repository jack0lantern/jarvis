# Weather API Integration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a `query_weather` tool to Jarvis that gives frontline workers voice access to current conditions, forecasts, and severe weather alerts for any US location via the National Weather Service API.

**Architecture:** A single `WeatherAgent` handles geocoding (US Census Geocoder) and three NWS actions (current_conditions, forecast, alerts). It follows the existing agent/orchestrator/QA pattern established by `GitHubAgent`. All HTTP calls go through a circuit breaker. Responses are formatted for spoken voice output.

**Tech Stack:** Python 3.12+, httpx (already in deps), NWS API (no auth), US Census Geocoder (no auth)

**Spec:** `docs/superpowers/specs/2026-03-29-weather-api-design.md`

---

### Task 1: WeatherAgent — Geocoding

**Files:**
- Create: `server/agents/weather.py`
- Create: `tests/test_weather.py`

- [ ] **Step 1: Write the failing test for geocoding**

```python
# tests/test_weather.py
import pytest
from unittest.mock import AsyncMock, patch

from server.agents.weather import WeatherAgent


@pytest.fixture
def agent():
    return WeatherAgent()


class TestGeocode:
    @pytest.mark.asyncio
    async def test_geocode_single_match(self, agent):
        """Single match returns lat/lon tuple."""
        mock_response = {
            "result": {
                "addressMatches": [
                    {
                        "matchedAddress": "Houston, TX",
                        "coordinates": {"x": -95.3698, "y": 29.7604},
                        "addressComponents": {"state": "TX"},
                    }
                ]
            }
        }
        with patch.object(agent, "_http_get", new_callable=AsyncMock, return_value=mock_response):
            result = await agent._geocode("Houston")
            assert result == (29.7604, -95.3698, "Houston, TX")

    @pytest.mark.asyncio
    async def test_geocode_no_matches(self, agent):
        """No matches returns None with error message."""
        mock_response = {"result": {"addressMatches": []}}
        with patch.object(agent, "_http_get", new_callable=AsyncMock, return_value=mock_response):
            result = await agent._geocode("Faketown")
            assert result is None

    @pytest.mark.asyncio
    async def test_geocode_ambiguous_different_states(self, agent):
        """Multiple matches in different states returns disambiguation list."""
        mock_response = {
            "result": {
                "addressMatches": [
                    {
                        "matchedAddress": "Springfield, IL",
                        "coordinates": {"x": -89.6501, "y": 39.7817},
                        "addressComponents": {"state": "IL"},
                    },
                    {
                        "matchedAddress": "Springfield, MO",
                        "coordinates": {"x": -93.2923, "y": 37.2090},
                        "addressComponents": {"state": "MO"},
                    },
                    {
                        "matchedAddress": "Springfield, MA",
                        "coordinates": {"x": -72.5898, "y": 42.1015},
                        "addressComponents": {"state": "MA"},
                    },
                ]
            }
        }
        with patch.object(agent, "_http_get", new_callable=AsyncMock, return_value=mock_response):
            result = await agent._geocode("Springfield")
            assert result is None  # ambiguous returns None

    @pytest.mark.asyncio
    async def test_geocode_same_state_uses_first(self, agent):
        """Multiple matches in same state uses the first one."""
        mock_response = {
            "result": {
                "addressMatches": [
                    {
                        "matchedAddress": "123 Main St, Houston, TX",
                        "coordinates": {"x": -95.37, "y": 29.76},
                        "addressComponents": {"state": "TX"},
                    },
                    {
                        "matchedAddress": "456 Main St, Houston, TX",
                        "coordinates": {"x": -95.38, "y": 29.77},
                        "addressComponents": {"state": "TX"},
                    },
                ]
            }
        }
        with patch.object(agent, "_http_get", new_callable=AsyncMock, return_value=mock_response):
            result = await agent._geocode("Houston")
            assert result == (29.76, -95.37, "123 Main St, Houston, TX")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd "/Users/jackjiang/GitHub/factory lite/projects/jarvis" && python -m pytest tests/test_weather.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'server.agents.weather'`

- [ ] **Step 3: Write the WeatherAgent with geocoding**

```python
# server/agents/weather.py
"""Weather agent: current conditions, forecasts, and alerts via NWS API."""

import logging

import httpx

from server.orchestrator.base import AgentResult, BaseAgent
from server.orchestrator.circuit_breaker import CircuitBreaker

logger = logging.getLogger("jarvis.agents.weather")

CENSUS_GEOCODER_URL = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"
NWS_BASE_URL = "https://api.weather.gov"
NWS_HEADERS = {
    "User-Agent": "(jarvis-voice-assistant)",
    "Accept": "application/geo+json",
}


class WeatherAgent(BaseAgent):
    name = "query_weather"
    description = "Get current conditions, forecasts, or alerts for a US location"

    def __init__(self):
        self.cb = CircuitBreaker("weather", failure_threshold=3, recovery_timeout=60)

    async def _http_get(self, url: str, params: dict | None = None, headers: dict | None = None) -> dict:
        """HTTP GET with circuit breaker."""
        async def _fetch():
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(url, params=params, headers=headers or NWS_HEADERS)
                resp.raise_for_status()
                return resp.json()
        return await self.cb.call(_fetch)

    async def _geocode(self, location: str) -> tuple[float, float, str] | None:
        """Geocode a location string to (lat, lon, matched_address) or None if ambiguous/not found.

        When ambiguous (different states), stores disambiguation info on self._disambiguation.
        """
        self._disambiguation = None
        data = await self._http_get(
            CENSUS_GEOCODER_URL,
            params={
                "address": location,
                "benchmark": "Public_AR_Current",
                "format": "json",
            },
            headers={},
        )

        matches = data.get("result", {}).get("addressMatches", [])
        if not matches:
            return None

        # Check if matches span multiple states
        states = {m.get("addressComponents", {}).get("state") for m in matches}
        if len(states) > 1:
            # Ambiguous — store options for disambiguation message
            self._disambiguation = [m["matchedAddress"] for m in matches]
            return None

        # Same state or single match — use first
        first = matches[0]
        lat = first["coordinates"]["y"]
        lon = first["coordinates"]["x"]
        return (lat, lon, first["matchedAddress"])

    async def execute(self, params: dict) -> AgentResult:
        action = params.get("action", "")
        location = params.get("location", "")

        if not location:
            return AgentResult(error="Location is required. Ask the user where they want weather for.")

        try:
            geo = await self._geocode(location)
        except Exception as e:
            logger.error("Geocoding failed: %s", e)
            return AgentResult(error="Weather service is temporarily unavailable.")

        if geo is None:
            if self._disambiguation:
                options = ", ".join(self._disambiguation)
                return AgentResult(
                    data=f"I found multiple locations: {options}. Which one did you mean?"
                )
            return AgentResult(
                error=f"I couldn't find a US location called '{location}'. Could you be more specific?"
            )

        lat, lon, matched_address = geo

        try:
            if action == "current_conditions":
                return await self._current_conditions(lat, lon, matched_address)
            elif action == "forecast":
                return await self._forecast(lat, lon, matched_address)
            elif action == "alerts":
                return await self._alerts(lat, lon, matched_address)
            else:
                return AgentResult(
                    error=f"Unknown action '{action}'. Available: current_conditions, forecast, alerts"
                )
        except Exception as e:
            logger.error("Weather agent error: %s", e)
            return AgentResult(error=f"Weather request failed: {e}")
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd "/Users/jackjiang/GitHub/factory lite/projects/jarvis" && python -m pytest tests/test_weather.py -v`
Expected: 4 tests PASS

- [ ] **Step 5: Commit**

```bash
cd "/Users/jackjiang/GitHub/factory lite/projects/jarvis"
git add server/agents/weather.py tests/test_weather.py
git commit -m "feat(weather): add WeatherAgent with geocoding and disambiguation"
```

---

### Task 2: WeatherAgent — NWS Point Lookup

**Files:**
- Modify: `server/agents/weather.py`
- Modify: `tests/test_weather.py`

- [ ] **Step 1: Write the failing test for NWS point lookup**

Add to `tests/test_weather.py`:

```python
class TestNwsPointLookup:
    @pytest.mark.asyncio
    async def test_get_nws_point(self, agent):
        """Point lookup returns grid info and station."""
        mock_response = {
            "properties": {
                "gridId": "HGX",
                "gridX": 65,
                "gridY": 97,
                "observationStations": "https://api.weather.gov/gridpoints/HGX/65,97/stations",
            }
        }
        mock_stations = {
            "features": [
                {"properties": {"stationIdentifier": "KIAH"}}
            ]
        }
        with patch.object(agent, "_http_get", new_callable=AsyncMock, side_effect=[mock_response, mock_stations]):
            result = await agent._get_nws_point(29.7604, -95.3698)
            assert result == ("HGX", 65, 97, "KIAH")

    @pytest.mark.asyncio
    async def test_get_nws_point_no_stations(self, agent):
        """Point lookup with no stations returns None for station_id."""
        mock_response = {
            "properties": {
                "gridId": "HGX",
                "gridX": 65,
                "gridY": 97,
                "observationStations": "https://api.weather.gov/gridpoints/HGX/65,97/stations",
            }
        }
        mock_stations = {"features": []}
        with patch.object(agent, "_http_get", new_callable=AsyncMock, side_effect=[mock_response, mock_stations]):
            result = await agent._get_nws_point(29.7604, -95.3698)
            assert result == ("HGX", 65, 97, None)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd "/Users/jackjiang/GitHub/factory lite/projects/jarvis" && python -m pytest tests/test_weather.py::TestNwsPointLookup -v`
Expected: FAIL — `AttributeError: 'WeatherAgent' object has no attribute '_get_nws_point'`

- [ ] **Step 3: Implement NWS point lookup**

Add to `WeatherAgent` in `server/agents/weather.py`, after the `_geocode` method:

```python
    async def _get_nws_point(self, lat: float, lon: float) -> tuple[str, int, int, str | None]:
        """Look up NWS grid point and nearest station for coordinates.

        Returns (wfo, gridX, gridY, station_id).
        """
        point_data = await self._http_get(f"{NWS_BASE_URL}/points/{lat},{lon}")
        props = point_data["properties"]
        wfo = props["gridId"]
        grid_x = props["gridX"]
        grid_y = props["gridY"]

        # Get nearest observation station
        stations_url = props["observationStations"]
        stations_data = await self._http_get(stations_url)
        features = stations_data.get("features", [])
        station_id = features[0]["properties"]["stationIdentifier"] if features else None

        return (wfo, grid_x, grid_y, station_id)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd "/Users/jackjiang/GitHub/factory lite/projects/jarvis" && python -m pytest tests/test_weather.py -v`
Expected: 6 tests PASS

- [ ] **Step 5: Commit**

```bash
cd "/Users/jackjiang/GitHub/factory lite/projects/jarvis"
git add server/agents/weather.py tests/test_weather.py
git commit -m "feat(weather): add NWS point lookup for grid and station info"
```

---

### Task 3: WeatherAgent — Current Conditions Action

**Files:**
- Modify: `server/agents/weather.py`
- Modify: `tests/test_weather.py`

- [ ] **Step 1: Write the failing test for current conditions**

Add to `tests/test_weather.py`:

```python
class TestCurrentConditions:
    @pytest.mark.asyncio
    async def test_current_conditions_full(self, agent):
        """Full observation data formatted for voice."""
        mock_obs = {
            "properties": {
                "textDescription": "Partly Cloudy",
                "temperature": {"value": 27.8, "unitCode": "wmoUnit:degC"},
                "windSpeed": {"value": 19, "unitCode": "wmoUnit:km_h-1"},
                "windDirection": {"value": 180, "unitCode": "wmoUnit:degree_(angle)"},
                "relativeHumidity": {"value": 65.0, "unitCode": "wmoUnit:percent"},
            }
        }
        with patch.object(agent, "_get_nws_point", new_callable=AsyncMock, return_value=("HGX", 65, 97, "KIAH")):
            with patch.object(agent, "_http_get", new_callable=AsyncMock, return_value=mock_obs):
                result = await agent._current_conditions(29.76, -95.37, "Houston, TX")
                assert result.success
                assert "82" in result.data  # 27.8C -> 82F
                assert "Partly Cloudy" in result.data
                assert "Houston, TX" in result.data

    @pytest.mark.asyncio
    async def test_current_conditions_null_fields(self, agent):
        """Null observation fields are omitted gracefully."""
        mock_obs = {
            "properties": {
                "textDescription": "Fair",
                "temperature": {"value": 20.0, "unitCode": "wmoUnit:degC"},
                "windSpeed": {"value": None, "unitCode": "wmoUnit:km_h-1"},
                "windDirection": {"value": None, "unitCode": "wmoUnit:degree_(angle)"},
                "relativeHumidity": {"value": None, "unitCode": "wmoUnit:percent"},
            }
        }
        with patch.object(agent, "_get_nws_point", new_callable=AsyncMock, return_value=("HGX", 65, 97, "KIAH")):
            with patch.object(agent, "_http_get", new_callable=AsyncMock, return_value=mock_obs):
                result = await agent._current_conditions(29.76, -95.37, "Houston, TX")
                assert result.success
                assert "68" in result.data  # 20C -> 68F
                assert "wind" not in result.data.lower()
                assert "humidity" not in result.data.lower()

    @pytest.mark.asyncio
    async def test_current_conditions_no_station(self, agent):
        """No station returns an error."""
        with patch.object(agent, "_get_nws_point", new_callable=AsyncMock, return_value=("HGX", 65, 97, None)):
            result = await agent._current_conditions(29.76, -95.37, "Houston, TX")
            assert not result.success
            assert "station" in result.error.lower()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd "/Users/jackjiang/GitHub/factory lite/projects/jarvis" && python -m pytest tests/test_weather.py::TestCurrentConditions -v`
Expected: FAIL — `AttributeError: 'WeatherAgent' object has no attribute '_current_conditions'`

- [ ] **Step 3: Implement current conditions**

Add to `WeatherAgent` in `server/agents/weather.py`:

```python
    def _c_to_f(self, celsius: float | None) -> int | None:
        """Convert Celsius to Fahrenheit, rounded."""
        if celsius is None:
            return None
        return round(celsius * 9 / 5 + 32)

    def _kmh_to_mph(self, kmh: float | None) -> int | None:
        """Convert km/h to mph, rounded."""
        if kmh is None:
            return None
        return round(kmh * 0.621371)

    def _degrees_to_cardinal(self, degrees: float | None) -> str | None:
        """Convert wind direction degrees to cardinal direction."""
        if degrees is None:
            return None
        directions = ["north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest"]
        idx = round(degrees / 45) % 8
        return directions[idx]

    async def _current_conditions(self, lat: float, lon: float, location_name: str) -> AgentResult:
        """Fetch and format current weather conditions."""
        wfo, grid_x, grid_y, station_id = await self._get_nws_point(lat, lon)
        if not station_id:
            return AgentResult(error=f"No observation station found near {location_name}.")

        obs = await self._http_get(f"{NWS_BASE_URL}/stations/{station_id}/observations/latest")
        props = obs["properties"]

        temp_f = self._c_to_f(props.get("temperature", {}).get("value"))
        description = props.get("textDescription", "Unknown conditions")
        wind_speed = self._kmh_to_mph(props.get("windSpeed", {}).get("value"))
        wind_dir = self._degrees_to_cardinal(props.get("windDirection", {}).get("value"))
        humidity = props.get("relativeHumidity", {}).get("value")

        parts = []
        if temp_f is not None:
            parts.append(f"Currently {temp_f} degrees and {description.lower()} in {location_name}.")
        else:
            parts.append(f"Currently {description.lower()} in {location_name}.")

        if wind_speed is not None and wind_dir is not None:
            parts.append(f"Winds from the {wind_dir} at {wind_speed} miles per hour.")
        elif wind_speed is not None:
            parts.append(f"Winds at {wind_speed} miles per hour.")

        if humidity is not None:
            parts.append(f"Humidity at {round(humidity)} percent.")

        return AgentResult(data=" ".join(parts))
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd "/Users/jackjiang/GitHub/factory lite/projects/jarvis" && python -m pytest tests/test_weather.py -v`
Expected: 9 tests PASS

- [ ] **Step 5: Commit**

```bash
cd "/Users/jackjiang/GitHub/factory lite/projects/jarvis"
git add server/agents/weather.py tests/test_weather.py
git commit -m "feat(weather): add current conditions action with voice formatting"
```

---

### Task 4: WeatherAgent — Forecast Action

**Files:**
- Modify: `server/agents/weather.py`
- Modify: `tests/test_weather.py`

- [ ] **Step 1: Write the failing test for forecast**

Add to `tests/test_weather.py`:

```python
class TestForecast:
    @pytest.mark.asyncio
    async def test_forecast_formats_periods(self, agent):
        """Forecast returns next 3-4 periods formatted for voice."""
        mock_forecast = {
            "properties": {
                "periods": [
                    {
                        "name": "Today",
                        "temperature": 88,
                        "temperatureUnit": "F",
                        "shortForecast": "Sunny",
                    },
                    {
                        "name": "Tonight",
                        "temperature": 72,
                        "temperatureUnit": "F",
                        "shortForecast": "Partly Cloudy",
                    },
                    {
                        "name": "Monday",
                        "temperature": 84,
                        "temperatureUnit": "F",
                        "shortForecast": "Scattered Thunderstorms",
                    },
                    {
                        "name": "Monday Night",
                        "temperature": 70,
                        "temperatureUnit": "F",
                        "shortForecast": "Mostly Clear",
                    },
                    {
                        "name": "Tuesday",
                        "temperature": 90,
                        "temperatureUnit": "F",
                        "shortForecast": "Hot",
                    },
                ]
            }
        }
        with patch.object(agent, "_get_nws_point", new_callable=AsyncMock, return_value=("HGX", 65, 97, "KIAH")):
            with patch.object(agent, "_http_get", new_callable=AsyncMock, return_value=mock_forecast):
                result = await agent._forecast(29.76, -95.37, "Houston, TX")
                assert result.success
                assert "Houston, TX" in result.data
                assert "Today" in result.data
                assert "88" in result.data
                assert "Tonight" in result.data
                assert "Monday" in result.data
                assert "Monday Night" in result.data
                # Should only include 4 periods
                assert "Tuesday" not in result.data

    @pytest.mark.asyncio
    async def test_forecast_empty_periods(self, agent):
        """Empty periods returns an error."""
        mock_forecast = {"properties": {"periods": []}}
        with patch.object(agent, "_get_nws_point", new_callable=AsyncMock, return_value=("HGX", 65, 97, "KIAH")):
            with patch.object(agent, "_http_get", new_callable=AsyncMock, return_value=mock_forecast):
                result = await agent._forecast(29.76, -95.37, "Houston, TX")
                assert not result.success
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd "/Users/jackjiang/GitHub/factory lite/projects/jarvis" && python -m pytest tests/test_weather.py::TestForecast -v`
Expected: FAIL — `AttributeError: 'WeatherAgent' object has no attribute '_forecast'`

- [ ] **Step 3: Implement forecast action**

Add to `WeatherAgent` in `server/agents/weather.py`:

```python
    async def _forecast(self, lat: float, lon: float, location_name: str) -> AgentResult:
        """Fetch and format the weather forecast (next 4 periods)."""
        wfo, grid_x, grid_y, _ = await self._get_nws_point(lat, lon)
        data = await self._http_get(f"{NWS_BASE_URL}/gridpoints/{wfo}/{grid_x},{grid_y}/forecast")
        periods = data.get("properties", {}).get("periods", [])

        if not periods:
            return AgentResult(error=f"No forecast data available for {location_name}.")

        # Take first 4 periods (today, tonight, tomorrow, tomorrow night)
        periods = periods[:4]

        lines = [f"Forecast for {location_name}:"]
        for p in periods:
            name = p["name"]
            temp = p["temperature"]
            unit = p.get("temperatureUnit", "F")
            desc = p["shortForecast"]
            if unit == "C":
                temp = self._c_to_f(temp)
            lines.append(f"{name}: {desc}, {temp} degrees.")

        return AgentResult(data=" ".join(lines))
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd "/Users/jackjiang/GitHub/factory lite/projects/jarvis" && python -m pytest tests/test_weather.py -v`
Expected: 11 tests PASS

- [ ] **Step 5: Commit**

```bash
cd "/Users/jackjiang/GitHub/factory lite/projects/jarvis"
git add server/agents/weather.py tests/test_weather.py
git commit -m "feat(weather): add forecast action with 4-period voice output"
```

---

### Task 5: WeatherAgent — Alerts Action

**Files:**
- Modify: `server/agents/weather.py`
- Modify: `tests/test_weather.py`

- [ ] **Step 1: Write the failing test for alerts**

Add to `tests/test_weather.py`:

```python
class TestAlerts:
    @pytest.mark.asyncio
    async def test_alerts_with_active_alerts(self, agent):
        """Active alerts formatted with severity order."""
        mock_alerts = {
            "features": [
                {
                    "properties": {
                        "event": "Heat Advisory",
                        "headline": "Heat Advisory until 7:00 PM Thursday",
                        "severity": "Moderate",
                        "expires": "2026-03-29T19:00:00-05:00",
                    }
                },
                {
                    "properties": {
                        "event": "Tornado Warning",
                        "headline": "Tornado Warning until 4:00 PM",
                        "severity": "Extreme",
                        "expires": "2026-03-29T16:00:00-05:00",
                    }
                },
            ]
        }
        with patch.object(agent, "_http_get", new_callable=AsyncMock, return_value=mock_alerts):
            result = await agent._alerts(29.76, -95.37, "Houston, TX")
            assert result.success
            assert "2 active" in result.data
            assert "Houston, TX" in result.data
            # Extreme should come before Moderate
            tornado_pos = result.data.index("Tornado")
            heat_pos = result.data.index("Heat")
            assert tornado_pos < heat_pos

    @pytest.mark.asyncio
    async def test_alerts_none_active(self, agent):
        """No alerts returns friendly message."""
        mock_alerts = {"features": []}
        with patch.object(agent, "_http_get", new_callable=AsyncMock, return_value=mock_alerts):
            result = await agent._alerts(29.76, -95.37, "Houston, TX")
            assert result.success
            assert "No active" in result.data
            assert "Houston, TX" in result.data
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd "/Users/jackjiang/GitHub/factory lite/projects/jarvis" && python -m pytest tests/test_weather.py::TestAlerts -v`
Expected: FAIL — `AttributeError: 'WeatherAgent' object has no attribute '_alerts'`

- [ ] **Step 3: Implement alerts action**

Add to `WeatherAgent` in `server/agents/weather.py`:

```python
    SEVERITY_ORDER = {"Extreme": 0, "Severe": 1, "Moderate": 2, "Minor": 3, "Unknown": 4}

    async def _alerts(self, lat: float, lon: float, location_name: str) -> AgentResult:
        """Fetch and format active weather alerts."""
        data = await self._http_get(
            f"{NWS_BASE_URL}/alerts/active",
            params={"point": f"{lat},{lon}"},
        )
        features = data.get("features", [])

        if not features:
            return AgentResult(data=f"No active weather alerts for {location_name}.")

        # Sort by severity
        features.sort(key=lambda f: self.SEVERITY_ORDER.get(f["properties"].get("severity", "Unknown"), 4))

        count = len(features)
        s = "s" if count != 1 else ""
        lines = [f"{count} active alert{s} for {location_name}:"]
        for f in features:
            props = f["properties"]
            event = props.get("event", "Unknown alert")
            headline = props.get("headline", "")
            lines.append(f"{event}. {headline}")

        return AgentResult(data=" ".join(lines))
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd "/Users/jackjiang/GitHub/factory lite/projects/jarvis" && python -m pytest tests/test_weather.py -v`
Expected: 13 tests PASS

- [ ] **Step 5: Commit**

```bash
cd "/Users/jackjiang/GitHub/factory lite/projects/jarvis"
git add server/agents/weather.py tests/test_weather.py
git commit -m "feat(weather): add alerts action with severity-ordered output"
```

---

### Task 6: WeatherAgent — Execute Dispatch (Integration of All Actions)

**Files:**
- Modify: `tests/test_weather.py`

- [ ] **Step 1: Write the failing test for execute dispatch**

Add to `tests/test_weather.py`:

```python
class TestExecute:
    @pytest.mark.asyncio
    async def test_execute_missing_location(self, agent):
        """Missing location returns error."""
        result = await agent.execute({"action": "current_conditions"})
        assert not result.success
        assert "location" in result.error.lower()

    @pytest.mark.asyncio
    async def test_execute_unknown_action(self, agent):
        """Unknown action returns error with available actions."""
        with patch.object(agent, "_geocode", new_callable=AsyncMock, return_value=(29.76, -95.37, "Houston, TX")):
            result = await agent.execute({"action": "bogus", "location": "Houston"})
            assert not result.success
            assert "current_conditions" in result.error

    @pytest.mark.asyncio
    async def test_execute_dispatches_current_conditions(self, agent):
        """Execute routes current_conditions to the right method."""
        with patch.object(agent, "_geocode", new_callable=AsyncMock, return_value=(29.76, -95.37, "Houston, TX")):
            with patch.object(agent, "_current_conditions", new_callable=AsyncMock, return_value=AgentResult(data="test")) as mock:
                result = await agent.execute({"action": "current_conditions", "location": "Houston"})
                mock.assert_called_once_with(29.76, -95.37, "Houston, TX")
                assert result.data == "test"

    @pytest.mark.asyncio
    async def test_execute_dispatches_forecast(self, agent):
        """Execute routes forecast to the right method."""
        with patch.object(agent, "_geocode", new_callable=AsyncMock, return_value=(29.76, -95.37, "Houston, TX")):
            with patch.object(agent, "_forecast", new_callable=AsyncMock, return_value=AgentResult(data="test")) as mock:
                result = await agent.execute({"action": "forecast", "location": "Houston"})
                mock.assert_called_once_with(29.76, -95.37, "Houston, TX")

    @pytest.mark.asyncio
    async def test_execute_dispatches_alerts(self, agent):
        """Execute routes alerts to the right method."""
        with patch.object(agent, "_geocode", new_callable=AsyncMock, return_value=(29.76, -95.37, "Houston, TX")):
            with patch.object(agent, "_alerts", new_callable=AsyncMock, return_value=AgentResult(data="test")) as mock:
                result = await agent.execute({"action": "alerts", "location": "Houston"})
                mock.assert_called_once_with(29.76, -95.37, "Houston, TX")

    @pytest.mark.asyncio
    async def test_execute_disambiguation(self, agent):
        """Ambiguous location returns disambiguation message (not an error)."""
        agent._disambiguation = ["Springfield, IL", "Springfield, MO"]
        with patch.object(agent, "_geocode", new_callable=AsyncMock, return_value=None):
            result = await agent.execute({"action": "current_conditions", "location": "Springfield"})
            assert result.success  # disambiguation is a data response, not error
            assert "Springfield, IL" in result.data
            assert "Springfield, MO" in result.data
```

Add this import at the top of `tests/test_weather.py`:

```python
from server.orchestrator.base import AgentResult
```

- [ ] **Step 2: Run tests to verify they pass**

These tests exercise the `execute` method already written in Task 1. They should pass immediately.

Run: `cd "/Users/jackjiang/GitHub/factory lite/projects/jarvis" && python -m pytest tests/test_weather.py::TestExecute -v`
Expected: 6 tests PASS

- [ ] **Step 3: Commit**

```bash
cd "/Users/jackjiang/GitHub/factory lite/projects/jarvis"
git add tests/test_weather.py
git commit -m "test(weather): add execute dispatch tests for all actions"
```

---

### Task 7: WeatherQA Validator

**Files:**
- Create: `server/agents/qa/weather_qa.py`
- Modify: `tests/test_weather.py`

- [ ] **Step 1: Write the failing test for WeatherQA**

Add to `tests/test_weather.py`:

```python
from server.agents.qa.weather_qa import WeatherQA


class TestWeatherQA:
    @pytest.fixture
    def qa(self):
        return WeatherQA()

    @pytest.mark.asyncio
    async def test_qa_passes_on_success(self, qa):
        result = AgentResult(data="Currently 82 degrees in Houston.")
        qa_result = await qa.validate({}, result)
        assert qa_result.passed

    @pytest.mark.asyncio
    async def test_qa_fails_on_error(self, qa):
        result = AgentResult(error="Something went wrong")
        qa_result = await qa.validate({}, result)
        assert not qa_result.passed

    @pytest.mark.asyncio
    async def test_qa_fails_on_no_data(self, qa):
        result = AgentResult(data=None)
        qa_result = await qa.validate({}, result)
        assert not qa_result.passed

    @pytest.mark.asyncio
    async def test_qa_fails_on_nws_error_in_data(self, qa):
        result = AgentResult(data="503 Service Unavailable")
        qa_result = await qa.validate({}, result)
        assert not qa_result.passed

    @pytest.mark.asyncio
    async def test_qa_fails_on_rate_limit(self, qa):
        result = AgentResult(data="API rate limit has been exceeded")
        qa_result = await qa.validate({}, result)
        assert not qa_result.passed
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd "/Users/jackjiang/GitHub/factory lite/projects/jarvis" && python -m pytest tests/test_weather.py::TestWeatherQA -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'server.agents.qa.weather_qa'`

- [ ] **Step 3: Implement WeatherQA**

```python
# server/agents/qa/weather_qa.py
"""QA validator for weather agent."""

from server.orchestrator.base import AgentResult, BaseQAValidator, QAResult


class WeatherQA(BaseQAValidator):
    async def validate(self, input_params: dict, result: AgentResult) -> QAResult:
        if result.error:
            return QAResult(passed=False, issues=[result.error])
        if result.data is None:
            return QAResult(passed=False, issues=["No data returned from weather service"])

        data_str = str(result.data)

        error_patterns = [
            "503 Service Unavailable",
            "500 Internal Server Error",
            "API rate limit",
            "Unexpected Problem",
        ]
        for pattern in error_patterns:
            if pattern in data_str:
                return QAResult(passed=False, issues=[f"Weather API error in response: {pattern}"])

        return QAResult(passed=True)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd "/Users/jackjiang/GitHub/factory lite/projects/jarvis" && python -m pytest tests/test_weather.py -v`
Expected: All tests PASS (18+ tests)

- [ ] **Step 5: Commit**

```bash
cd "/Users/jackjiang/GitHub/factory lite/projects/jarvis"
git add server/agents/qa/weather_qa.py tests/test_weather.py
git commit -m "feat(weather): add WeatherQA validator"
```

---

### Task 8: Register Tool in LLM Service and Orchestrator

**Files:**
- Modify: `server/processors/llm.py:17-88` (add tool schema)
- Modify: `server/processors/llm.py:109-154` (add handler)
- Modify: `server/main.py:30-65` (register agent in orchestrator)

- [ ] **Step 1: Add FunctionSchema for query_weather**

In `server/processors/llm.py`, add the following `FunctionSchema` to the `TOOL_SCHEMAS.standard_tools` list, after the `get_current_time` schema (after line 87, before the closing `]`):

```python
        FunctionSchema(
            name="query_weather",
            description="Get current conditions, forecasts, or severe weather alerts for a US location.",
            properties={
                "action": {
                    "type": "string",
                    "enum": ["current_conditions", "forecast", "alerts"],
                    "description": "The type of weather query to perform",
                },
                "location": {
                    "type": "string",
                    "description": "US city, address, or place name (e.g. 'Houston TX', 'Chicago')",
                },
            },
            required=["action", "location"],
        ),
```

- [ ] **Step 2: Add handler function**

In `server/processors/llm.py`, add the handler after `handle_get_current_time` (after line 148):

```python
    async def handle_query_weather(params):
        from server.orchestrator.orchestrator import ToolCall
        results = await orchestrator.execute_tool_calls([
            ToolCall("query_weather", "query_weather", params.arguments)
        ])
        await params.result_callback(results[0].content)
```

And register it after line 154:

```python
    llm.register_function("query_weather", handle_query_weather)
```

- [ ] **Step 3: Register WeatherAgent in orchestrator**

In `server/main.py`, add the following after the API data agent block (after line 63, before `return orch`):

```python
    # Weather agent (always available — NWS API requires no auth)
    from server.agents.weather import WeatherAgent
    from server.agents.qa.weather_qa import WeatherQA
    orch.register(WeatherAgent(), WeatherQA())
```

- [ ] **Step 4: Verify imports work**

Run: `cd "/Users/jackjiang/GitHub/factory lite/projects/jarvis" && python -c "from server.processors.llm import TOOL_SCHEMAS; print([t.name for t in TOOL_SCHEMAS.standard_tools])"`
Expected: Output includes `'query_weather'` in the list

- [ ] **Step 5: Commit**

```bash
cd "/Users/jackjiang/GitHub/factory lite/projects/jarvis"
git add server/processors/llm.py server/main.py
git commit -m "feat(weather): register query_weather tool in LLM service and orchestrator"
```

---

### Task 9: Update System Prompt and Self-Awareness

**Files:**
- Modify: `prompts/system.md:17-22` (tools section)
- Modify: `prompts/system.md:28-29` (self-awareness section)

- [ ] **Step 1: Add weather tool to system prompt tools list**

In `prompts/system.md`, after line 22 (`- get_current_time: Get the current timestamp.`), add:

```markdown
- query_weather: Get current conditions, forecasts, or severe weather alerts for any US location. Actions: current_conditions, forecast, alerts. Always use this tool for weather questions — never guess weather data.
```

- [ ] **Step 2: Update self-awareness response**

In `prompts/system.md`, replace the self-awareness response (lines 28-29) to include weather:

```markdown
"I can help you with a few things: I can check the weather — current conditions, forecasts, and severe weather alerts for anywhere in the US. I can look up GitHub repos — open PRs, issues, recent merges. I can pull live data from your API. And I remember our past conversations, so you can ask me about things we discussed before. I can't browse the web, send messages, or make changes to repos. What would you like to know?"
```

- [ ] **Step 3: Commit**

```bash
cd "/Users/jackjiang/GitHub/factory lite/projects/jarvis"
git add prompts/system.md
git commit -m "feat(weather): update system prompt with weather tool and self-awareness"
```

---

### Task 10: Smoke Test — End-to-End Verification

**Files:**
- Modify: `tests/test_weather.py`

- [ ] **Step 1: Write an end-to-end integration test**

Add to `tests/test_weather.py`:

```python
class TestEndToEnd:
    """Integration test using real WeatherAgent execute method with mocked HTTP."""

    @pytest.mark.asyncio
    async def test_full_current_conditions_flow(self, agent):
        """Full flow: geocode -> point lookup -> observation -> formatted voice output."""
        geocode_response = {
            "result": {
                "addressMatches": [
                    {
                        "matchedAddress": "Houston, TX",
                        "coordinates": {"x": -95.37, "y": 29.76},
                        "addressComponents": {"state": "TX"},
                    }
                ]
            }
        }
        point_response = {
            "properties": {
                "gridId": "HGX",
                "gridX": 65,
                "gridY": 97,
                "observationStations": "https://api.weather.gov/gridpoints/HGX/65,97/stations",
            }
        }
        stations_response = {
            "features": [{"properties": {"stationIdentifier": "KIAH"}}]
        }
        obs_response = {
            "properties": {
                "textDescription": "Sunny",
                "temperature": {"value": 30.0, "unitCode": "wmoUnit:degC"},
                "windSpeed": {"value": 16, "unitCode": "wmoUnit:km_h-1"},
                "windDirection": {"value": 180, "unitCode": "wmoUnit:degree_(angle)"},
                "relativeHumidity": {"value": 50.0, "unitCode": "wmoUnit:percent"},
            }
        }

        call_count = 0
        responses = [geocode_response, point_response, stations_response, obs_response]

        async def mock_http_get(url, params=None, headers=None):
            nonlocal call_count
            resp = responses[call_count]
            call_count += 1
            return resp

        with patch.object(agent, "_http_get", side_effect=mock_http_get):
            result = await agent.execute({"action": "current_conditions", "location": "Houston"})

        assert result.success
        assert "86" in result.data  # 30C -> 86F
        assert "sunny" in result.data.lower()
        assert "Houston, TX" in result.data
        assert "south" in result.data.lower()
        assert "10 miles per hour" in result.data  # 16 km/h -> 10 mph
        assert "50 percent" in result.data
```

- [ ] **Step 2: Run all tests**

Run: `cd "/Users/jackjiang/GitHub/factory lite/projects/jarvis" && python -m pytest tests/test_weather.py -v`
Expected: All tests PASS

- [ ] **Step 3: Run the full test suite to check nothing is broken**

Run: `cd "/Users/jackjiang/GitHub/factory lite/projects/jarvis" && python -m pytest tests/ -v --ignore=tests/e2e_stop.spec.js`
Expected: All tests PASS

- [ ] **Step 4: Commit**

```bash
cd "/Users/jackjiang/GitHub/factory lite/projects/jarvis"
git add tests/test_weather.py
git commit -m "test(weather): add end-to-end integration test"
```
