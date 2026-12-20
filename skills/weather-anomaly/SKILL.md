---
name: weather-anomaly
description: Methodology for computing 24h vs 7d baseline weather anomaly scores and formatting global map JSON.
---
# Weather Anomaly Analysis SOP

When analyzing `raw_weather.json` inside the workspace:

1. **Split window per city**:
   - `recent_24h`: last 24 hourly entries
   - `baseline_7d`: preceding 168 hourly entries
2. **Compute metrics per city**:
   - `temp_mean_24h`: average temperature in `recent_24h`
   - `temp_zscore`: `abs(mean(recent_24h_temp) - mean(baseline_7d_temp)) / max(stdev(baseline_7d_temp), 1.0)`
   - `temp_swing_24h`: `max(recent_24h_temp) - min(recent_24h_temp)`
   - `precip_24h_mm`: `sum(recent_24h_precip)`
   - `max_wind_kmh`: `max(recent_24h_wind)`
   - `anomaly_score`: `round(temp_zscore * 2.0 + (temp_swing_24h / 10.0) + (precip_24h_mm / 10.0) + (max_wind_kmh / 30.0), 2)`
3. **Output `anomaly_report.json`** in the workspace with exact structure:
   ```json
   {
     "target_date": "YYYY-MM-DD",
     "top_3": [
       {
         "rank": 1,
         "city": "...",
         "lat": 0.0,
         "lon": 0.0,
         "anomaly_score": 0.0,
         "metrics": {
           "temp_mean_24h": 0.0,
           "temp_zscore": 0.0,
           "temp_swing_24h": 0.0,
           "precip_24h_mm": 0.0,
           "max_wind_kmh": 0.0
         },
         "summary": "Short 1-2 sentence explanation in Traditional Chinese"
       }
     ],
     "all_cities": [
       {"city": "...", "lat": 0.0, "lon": 0.0, "anomaly_score": 0.0}
     ]
   }
