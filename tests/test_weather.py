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
            assert agent._disambiguation == ["Springfield, IL", "Springfield, MO", "Springfield, MA"]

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
