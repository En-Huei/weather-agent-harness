from datetime import date, timedelta
import json
import statistics
import httpx
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("weather-mcp")

CITIES = [
    {"name": "Taipei", "lat": 25.03, "lon": 121.56},
    {"name": "Tokyo", "lat": 35.68, "lon": 139.69},
    {"name": "Seoul", "lat": 37.57, "lon": 126.98},
    {"name": "Singapore", "lat": 1.35, "lon": 103.82},
    {"name": "Sydney", "lat": -33.87, "lon": 151.21},
    {"name": "New Delhi", "lat": 28.61, "lon": 77.21},
    {"name": "Dubai", "lat": 25.20, "lon": 55.27},
    {"name": "Cairo", "lat": 30.04, "lon": 31.24},
    {"name": "Nairobi", "lat": -1.29, "lon": 36.82},
    {"name": "Cape Town", "lat": -33.92, "lon": 18.42},
    {"name": "London", "lat": 51.51, "lon": -0.13},
    {"name": "Paris", "lat": 48.86, "lon": 2.35},
    {"name": "Reykjavik", "lat": 64.15, "lon": -21.94},
    {"name": "Moscow", "lat": 55.76, "lon": 37.62},
    {"name": "New York", "lat": 40.71, "lon": -74.01},
    {"name": "Chicago", "lat": 41.88, "lon": -87.63},
    {"name": "Anchorage", "lat": 61.22, "lon": -149.90},
    {"name": "Mexico City", "lat": 19.43, "lon": -99.13},
    {"name": "Sao Paulo", "lat": -23.55, "lon": -46.63},
    {"name": "Ushuaia", "lat": -54.80, "lon": -68.30},
]


@mcp.tool()
def fetch_global_weather(target_date: str = "") -> str:
    """
    Fetch recent 24h weather and 7-day baseline stats for 20 global cities
    ending on target_date (YYYY-MM-DD, defaults to today).
    """
    end_dt = date.fromisoformat(target_date) if target_date else date.today()
    start_dt = end_dt - timedelta(days=7)

    lats = ",".join(str(c["lat"]) for c in CITIES)
    lons = ",".join(str(c["lon"]) for c in CITIES)

    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": lats,
        "longitude": lons,
        "hourly": "temperature_2m,precipitation,wind_speed_10m",
        "start_date": start_dt.isoformat(),
        "end_date": end_dt.isoformat(),
        "timezone": "UTC",
    }

    with httpx.Client(timeout=20.0) as client:
        resp = client.get(url, params=params)
        resp.raise_for_status()
        raw = resp.json()

    results = []
    for city, entry in zip(CITIES, raw):
        h = entry["hourly"]
        temps = [v for v in h["temperature_2m"] if v is not None]
        precips = [v for v in h["precipitation"] if v is not None]
        winds = [v for v in h["wind_speed_10m"] if v is not None]

        recent_temps = temps[-24:]
        base_temps = temps[:-24] or temps
        recent_precips = precips[-24:]
        recent_winds = winds[-24:]

        results.append({
            "city": city["name"],
            "lat": city["lat"],
            "lon": city["lon"],
            "recent_24h": {
                "temp_mean": round(statistics.mean(recent_temps), 2),
                "temp_min": round(min(recent_temps), 2),
                "temp_max": round(max(recent_temps), 2),
                "precip_sum": round(sum(recent_precips), 2),
                "wind_max": round(max(recent_winds), 2),
            },
            "baseline_7d": {
                "temp_mean": round(statistics.mean(base_temps), 2),
                "temp_stdev": round(statistics.stdev(base_temps), 2) if len(base_temps) > 1 else 1.0,
            },
        })

    return json.dumps({
        "target_date": end_dt.isoformat(),
        "cities": results,
    })


if __name__ == "__main__":
    mcp.run()