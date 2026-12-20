import argparse
import asyncio
import json
import os
import shutil
import sys
from datetime import date, timedelta
from pathlib import Path

if not os.getenv("GEMINI_API_KEY") and not os.getenv("GOOGLE_API_KEY"):
    os.environ.setdefault("GOOGLE_GENAI_USE_VERTEXAI", "TRUE")
    os.environ.setdefault("GOOGLE_CLOUD_PROJECT", "gdp-event-ddykpd")
    os.environ.setdefault("GOOGLE_CLOUD_LOCATION", "global")

from google.adk.agents import LlmAgent, SequentialAgent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.adk.tools.mcp_tool import McpToolset, StdioConnectionParams
from google.genai import types
from mcp import StdioServerParameters

from harness.error_handler import LOG_FILE, log_exception
from harness.sandbox_tools import (
    list_workspace_files,
    read_workspace_file,
    run_python_script,
    write_workspace_file,
)
from harness.skill_loader import list_available_skills, load_skill

DEFAULT_MODEL_CANDIDATES = ("gemini-3.5-flash", "gemini-3.5-flash-lite")

MODEL_CANDIDATES = [
    m.strip()
    for m in os.getenv(
        "GEMINI_MODELS",
        ",".join(DEFAULT_MODEL_CANDIDATES),
    ).split(",")
    if m.strip()
]

FALLBACK_CATEGORIES = {
    "LLM_OVERLOAD",
    "QUOTA_LIMIT",
    "MODEL_OR_RESOURCE_NOT_FOUND",
}


def build_pipeline(model_name: str, mcp_toolset: McpToolset) -> SequentialAgent:
    """Create a fresh Multi-Agent pipeline bound to the given model_name."""
    collector = LlmAgent(
        name="collector",
        model=model_name,
        description="Fetches global weather via MCP and stores raw_weather.json in workspace.",
        instruction=(
            "You are the Weather Data Collector. "
            "Call `fetch_global_weather` with the requested target_date, "
            "then save the exact JSON result to `raw_weather.json` using `write_workspace_file`."
        ),
        tools=[mcp_toolset, write_workspace_file],
    )

    analyst = LlmAgent(
        name="analyst",
        model=model_name,
        description="Loads skills and executes sandboxed Python scripts to compute weather anomalies.",
        instruction=(
            "You are the Weather Anomaly Analyst. "
            "1. Call `list_available_skills` and then `load_skill('weather-anomaly')` to read the exact SOP. "
            "2. Note that `raw_weather.json` already contains `recent_24h` (temp_mean, temp_min, temp_max, precip_sum, wind_max) "
            "and `baseline_7d` (temp_mean, temp_stdev) for each city. "
            "3. Write a Python script `analyze.py` using `write_workspace_file` that computes `temp_zscore`, "
            "`temp_swing_24h` (= temp_max - temp_min), `precip_24h_mm`, `max_wind_kmh`, and `anomaly_score` for all cities, "
            "picks the top 3 cities, and writes `anomaly_report.json` with Traditional Chinese summaries. "
            "4. Execute `analyze.py` via `run_python_script('analyze.py')` and verify exit_code=0."
        ),
        tools=[
            list_available_skills,
            load_skill,
            read_workspace_file,
            write_workspace_file,
            run_python_script,
        ],
    )

    reviewer = LlmAgent(
        name="reviewer",
        model=model_name,
        description="Read-only reviewer that validates anomaly_report.json schema and metrics.",
        instruction=(
            "You are a read-only Reviewer. Read `anomaly_report.json` via `read_workspace_file`. "
            "Verify it is valid JSON containing `target_date`, `top_3` (3 items with rank, city, lat, lon, anomaly_score, metrics, summary), "
            "and `all_cities` (20 items). Summarize the Top 3 findings concisely in Traditional Chinese."
        ),
        tools=[list_workspace_files, read_workspace_file],
    )

    return SequentialAgent(
        name="weather_anomaly_pipeline",
        sub_agents=[collector, analyst, reviewer],
    )

def cleanup_old_reports(data_dir: Path, anchor_date: str, keep_days: int = 30) -> int:
    """Remove YYYY-MM-DD.json snapshots older than keep_days from anchor_date."""
    cutoff = date.fromisoformat(anchor_date) - timedelta(days=keep_days)
    removed = 0
    for path in data_dir.glob("*.json"):
        if path.name in ("latest.json", "index.json"):
            continue
        try:
            file_date = date.fromisoformat(path.stem)
        except ValueError:
            continue
        if file_date < cutoff:
            path.unlink()
            removed += 1
    return removed

def update_report_index(data_dir: Path) -> list[str]:
    """Write available YYYY-MM-DD snapshot dates (newest first) to data/index.json."""
    dates = []
    for path in data_dir.glob("*.json"):
        if path.name in ("latest.json", "index.json"):
            continue
        try:
            date.fromisoformat(path.stem)
            dates.append(path.stem)
        except ValueError:
            continue
    dates.sort(reverse=True)
    (data_dir / "index.json").write_text(
        json.dumps(dates, indent=2),
        encoding="utf-8",
    )
    return dates

async def run_pipeline(target_date: str) -> bool:
    current_stage = "init"
    mcp_toolset = McpToolset(
        connection_params=StdioConnectionParams(
            server_params=StdioServerParameters(
                command=sys.executable,
                args=["mcp_servers/weather_mcp.py"],
            ),
            timeout=30.0,
        )
    )

    session_service = InMemorySessionService()
    prompt = f"Analyze global weather anomalies for target_date={target_date}."
    content = types.Content(role="user", parts=[types.Part(text=prompt)])
    succeeded = False

    try:
        for idx, model_name in enumerate(MODEL_CANDIDATES, start=1):
            print(f"[INFO] Attempt {idx}/{len(MODEL_CANDIDATES)} using model: {model_name}")
            current_stage = f"build({model_name})"

            try:
                pipeline = build_pipeline(model_name, mcp_toolset)
                runner = Runner(
                    agent=pipeline,
                    app_name="weather_harness",
                    session_service=session_service,
                )
                session = await session_service.create_session(
                    app_name="weather_harness",
                    user_id="dev",
                )

                async for event in runner.run_async(
                    user_id="dev",
                    session_id=session.id,
                    new_message=content,
                ):
                    if event.author:
                        current_stage = event.author
                    if event.content and event.content.parts:
                        for part in event.content.parts:
                            if part.function_call:
                                print(f"[{event.author}] -> call {part.function_call.name}")
                            elif part.text and event.is_final_response():
                                print(f"\n[{event.author}] Final:\n{part.text}\n")

                succeeded = True
                break
            except Exception as exc:
                category, hint, _ = log_exception(f"{current_stage}@{model_name}", exc)
                print(f"\n[ERROR] model={model_name} | stage={current_stage} | type={category} | {hint}")
                print(f"        Full traceback saved to: {LOG_FILE}")

                if category in FALLBACK_CATEGORIES and idx < len(MODEL_CANDIDATES):
                    print(f"        Falling back to next model: {MODEL_CANDIDATES[idx]}\n")
                    continue
                break
    finally:
        await mcp_toolset.close()

    if not succeeded:
        print("[FAIL] Pipeline did not complete. Check logs/err.log for details.")
        return False

    report_src = Path("workspace/anomaly_report.json")
    if report_src.exists():
        data = json.loads(report_src.read_text(encoding="utf-8"))
        Path("data").mkdir(exist_ok=True)
        shutil.copy(report_src, "data/latest.json")
        shutil.copy(report_src, f"data/{target_date}.json")
        print(f"Saved report to data/latest.json and data/{target_date}.json (top 1: {data['top_3'][0]['city']})")
        
        removed = cleanup_old_reports(Path("data"), target_date, keep_days=30)
        if removed:
            print(f"[HOUSEKEEPING] Removed {removed} report(s) older than 30 days.")
        
        return True

    print("[WARN] workspace/anomaly_report.json was not generated.")
    return False


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", default=date.today().isoformat(), help="YYYY-MM-DD")
    args = parser.parse_args()
    ok = asyncio.run(run_pipeline(args.date))
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()