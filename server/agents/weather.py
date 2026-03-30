"""Weather agent: current conditions, forecasts, and alerts via NWS API."""

import logging

import httpx

from server.orchestrator.base import AgentResult, BaseAgent
from server.orchestrator.circuit_breaker import CircuitBreaker

logger = logging.getLogger("jarvis.agents.weather")

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
NWS_BASE_URL = "https://api.weather.gov"
NWS_HEADERS = {
    "User-Agent": "(jarvis-voice-assistant)",
    "Accept": "application/geo+json",
}
NOMINATIM_HEADERS = {
    "User-Agent": "(jarvis-voice-assistant)",
}


class WeatherAgent(BaseAgent):
    name = "query_weather"
    description = "Get current conditions, forecasts, or alerts for a US location"

    SEVERITY_ORDER = {"Extreme": 0, "Severe": 1, "Moderate": 2, "Minor": 3, "Unknown": 4}

    def __init__(self):
        self.cb = CircuitBreaker("weather", failure_threshold=3, recovery_timeout=60)

    async def _http_get(self, url: str, params: dict | None = None, headers: dict | None = None) -> dict:
        """HTTP GET with circuit breaker."""
        async def _fetch():
            async with httpx.AsyncClient(timeout=10, follow_redirects=True) as client:
                resp = await client.get(url, params=params, headers=headers or NWS_HEADERS)
                resp.raise_for_status()
                return resp.json()
        return await self.cb.call(_fetch)

    def _short_name(self, display_name: str) -> str:
        """Shorten Nominatim display_name for voice output.

        'Austin, Travis County, Texas, United States' -> 'Austin, Texas'
        """
        parts = [p.strip() for p in display_name.split(",")]
        if len(parts) >= 3:
            # City/place, ..., State, United States
            return f"{parts[0]}, {parts[-2]}"
        return parts[0]

    async def _geocode(self, location: str) -> tuple[float, float, str] | list[str] | None:
        """Geocode a location string via Nominatim (OpenStreetMap).

        Returns:
            (lat, lon, short_name) on success,
            list of short names if ambiguous (different states),
            None if no matches found.
        """
        data = await self._http_get(
            NOMINATIM_URL,
            params={
                "q": location,
                "format": "json",
                "countrycodes": "us",
                "limit": "5",
            },
            headers=NOMINATIM_HEADERS,
        )

        if not data:
            return None

        # Filter to city/town/village level results when available
        place_results = [r for r in data if r.get("addresstype") in ("city", "town", "village")]
        if not place_results:
            place_results = data

        # If the top result is clearly dominant by importance, use it directly
        if len(place_results) >= 2:
            top_importance = float(place_results[0].get("importance", 0))
            second_importance = float(place_results[1].get("importance", 0))
            if top_importance > second_importance * 1.3:
                first = place_results[0]
                return (float(first["lat"]), float(first["lon"]), self._short_name(first["display_name"]))

        # Check if results span multiple states
        states = set()
        for r in place_results:
            parts = [p.strip() for p in r["display_name"].split(",")]
            if len(parts) >= 3:
                states.add(parts[-2])

        if len(states) > 1:
            return [self._short_name(r["display_name"]) for r in place_results]

        first = place_results[0]
        return (float(first["lat"]), float(first["lon"]), self._short_name(first["display_name"]))

    async def _get_nws_point(self, lat: float, lon: float) -> tuple[str, int, int, str | None]:
        """Look up NWS grid point and nearest station for coordinates.

        Returns (wfo, gridX, gridY, station_id).
        """
        point_data = await self._http_get(f"{NWS_BASE_URL}/points/{round(lat, 4)},{round(lon, 4)}")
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
            parts.append(f"Currently {temp_f} degrees and {description} in {location_name}.")
        else:
            parts.append(f"Currently {description} in {location_name}.")

        if wind_speed is not None and wind_dir is not None:
            parts.append(f"Winds from the {wind_dir} at {wind_speed} miles per hour.")
        elif wind_speed is not None:
            parts.append(f"Winds at {wind_speed} miles per hour.")

        if humidity is not None:
            parts.append(f"Humidity at {round(humidity)} percent.")

        return AgentResult(data=" ".join(parts))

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
            return AgentResult(
                error=f"I couldn't find a US location called '{location}'. Could you be more specific?"
            )

        if isinstance(geo, list):
            options = ", ".join(geo)
            return AgentResult(
                data=f"I found multiple locations: {options}. Which one did you mean?"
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
