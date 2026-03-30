import pytest
from unittest.mock import AsyncMock, patch

from server.agents.weather import WeatherAgent
from server.agents.qa.weather_qa import WeatherQA
from server.orchestrator.base import AgentResult


@pytest.fixture
def agent():
    return WeatherAgent()


class TestGeocode:
    @pytest.mark.asyncio
    async def test_geocode_single_match(self, agent):
        """Single match returns lat/lon tuple with short name."""
        mock_response = [
            {
                "lat": "29.7604",
                "lon": "-95.3698",
                "display_name": "Houston, Harris County, Texas, United States",
                "addresstype": "city",
                "importance": 0.7,
            }
        ]
        with patch.object(agent, "_http_get", new_callable=AsyncMock, return_value=mock_response):
            result = await agent._geocode("Houston")
            assert result == (29.7604, -95.3698, "Houston, Texas")

    @pytest.mark.asyncio
    async def test_geocode_no_matches(self, agent):
        """No matches returns None."""
        with patch.object(agent, "_http_get", new_callable=AsyncMock, return_value=[]):
            result = await agent._geocode("Faketown")
            assert result is None

    @pytest.mark.asyncio
    async def test_geocode_dominant_result_skips_disambiguation(self, agent):
        """When top result is clearly dominant by importance, use it directly."""
        mock_response = [
            {
                "lat": "30.2711",
                "lon": "-97.7437",
                "display_name": "Austin, Travis County, Texas, United States",
                "addresstype": "city",
                "importance": 0.706,
            },
            {
                "lat": "43.6680",
                "lon": "-92.9746",
                "display_name": "Austin, Mower County, Minnesota, 55912, United States",
                "addresstype": "town",
                "importance": 0.502,
            },
            {
                "lat": "39.4930",
                "lon": "-117.0714",
                "display_name": "Austin, Lander County, Nevada, United States",
                "addresstype": "village",
                "importance": 0.429,
            },
        ]
        with patch.object(agent, "_http_get", new_callable=AsyncMock, return_value=mock_response):
            result = await agent._geocode("Austin")
            # Should pick Austin TX directly (0.706 > 0.502 * 1.3)
            assert isinstance(result, tuple)
            assert result == (30.2711, -97.7437, "Austin, Texas")

    @pytest.mark.asyncio
    async def test_geocode_ambiguous_similar_importance(self, agent):
        """Multiple matches with similar importance returns disambiguation list."""
        mock_response = [
            {
                "lat": "39.7817",
                "lon": "-89.6501",
                "display_name": "Springfield, Sangamon County, Illinois, United States",
                "addresstype": "city",
                "importance": 0.55,
            },
            {
                "lat": "37.2090",
                "lon": "-93.2923",
                "display_name": "Springfield, Greene County, Missouri, United States",
                "addresstype": "city",
                "importance": 0.54,
            },
            {
                "lat": "42.1015",
                "lon": "-72.5898",
                "display_name": "Springfield, Hampden County, Massachusetts, United States",
                "addresstype": "city",
                "importance": 0.53,
            },
        ]
        with patch.object(agent, "_http_get", new_callable=AsyncMock, return_value=mock_response):
            result = await agent._geocode("Springfield")
            assert isinstance(result, list)
            assert len(result) == 3
            assert result == ["Springfield, Illinois", "Springfield, Missouri", "Springfield, Massachusetts"]

    @pytest.mark.asyncio
    async def test_geocode_same_state_uses_first(self, agent):
        """Multiple matches in same state uses the first one."""
        mock_response = [
            {
                "lat": "29.76",
                "lon": "-95.37",
                "display_name": "Houston, Harris County, Texas, United States",
                "addresstype": "city",
                "importance": 0.7,
            },
            {
                "lat": "29.77",
                "lon": "-95.38",
                "display_name": "Houston Heights, Harris County, Texas, United States",
                "addresstype": "suburb",
                "importance": 0.3,
            },
        ]
        with patch.object(agent, "_http_get", new_callable=AsyncMock, return_value=mock_response):
            result = await agent._geocode("Houston")
            assert result == (29.76, -95.37, "Houston, Texas")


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
        disambiguation_list = ["Springfield, IL", "Springfield, MO"]
        with patch.object(agent, "_geocode", new_callable=AsyncMock, return_value=disambiguation_list):
            result = await agent.execute({"action": "current_conditions", "location": "Springfield"})
            assert result.success  # disambiguation is a data response, not error
            assert "Springfield, IL" in result.data
            assert "Springfield, MO" in result.data


class TestEndToEnd:
    """Integration test using real WeatherAgent execute method with mocked HTTP."""

    @pytest.mark.asyncio
    async def test_full_current_conditions_flow(self, agent):
        """Full flow: geocode -> point lookup -> observation -> formatted voice output."""
        geocode_response = [
            {
                "lat": "29.76",
                "lon": "-95.37",
                "display_name": "Houston, Harris County, Texas, United States",
                "addresstype": "city",
                "importance": 0.7,
            }
        ]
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
        assert "Houston" in result.data
        assert "south" in result.data.lower()
        assert "10 miles per hour" in result.data  # 16 km/h -> 10 mph
        assert "50 percent" in result.data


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
