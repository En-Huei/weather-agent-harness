import argparse
import asyncio
import json
import os
import re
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

MODEL_CANDIDATES = [
    m.strip()
    for m in os.getenv(
        "GEMINI_MODELS",
        "gemini-3.5-flash,gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3.6-flash",
    ).split(",")
    if m.strip()
]

FALLBACK_CATEGORIES = {
    "LLM_OVERLOAD",
    "QUOTA_LIMIT",
    "MODEL_OR_RESOURCE_NOT_FOUND",
}

MAX_429_RETRIES = 1
DEFAULT_429_WAIT_SECONDS = 30
MAX_429_WAIT_SECONDS = 65


def parse_retry_delay(exc: Exception) -> int:
    """Extract wait seconds from a 429 error message, falling back to default."""
    msg = str(exc)
    match = re.search(r"retry in (\d+(?:\.\d+)?)s", msg, re.IGNORECASE)
    if match:
        return min(int(float(match.group(1))) + 2, MAX_429_WAIT_SECONDS)
    return DEFAULT_429_WAIT_SECONDS


def emit_model_health_report(model_health: list[tuple[str, str]]) -> None:
    """Print summary and surface 404/broken models in GitHub Actions UI."""
    dead_models = [m for m, status in model_health if status == "MODEL_OR_RESOURCE_NOT_FOUND"]
    if not dead_models:
        return

    warning_msg = f"Unavailable/deprecated models detected (404): {', '.join(dead_models)}. Please remove or replace them."
    print(f"\n[ALERT] {warning_msg}")

    if os.getenv("GITHUB_ACTIONS") == "true":
        print(f"::warning title=Model Maintenance Needed::{warning_msg}")

    summary_path = os.getenv("GITHUB_STEP_SUMMARY")
    if summary_path:
        lines = [
            "### Model Health Warning",
            "",
            f"The following models returned `404 NOT_FOUND` and should be replaced in `GEMINI_MODELS`:",
            "",
        ]
        for m in dead_models:
            lines.append(f"- `{m}`")
        with open(summary_path, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")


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
            "4. Execute `analyze.py` via `run_python_script('analyze.py')`. "
            "Only rewrite and re-run `analyze.py` if `exit_code != 0`."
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
    model_health: list[tuple[str, str]] = []
    succeeded = False

    try:
        for idx, model_name in enumerate(MODEL_CANDIDATES, start=1):
            print(f"[INFO] Attempt {idx}/{len(MODEL_CANDIDATES)} using model: {model_name}")
            current_stage = f"build({model_name})"

            retries_left = MAX_429_RETRIES
            while True:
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

                    model_health.append((model_name, "OK"))
                    succeeded = True
                    break
                except Exception as exc:
                    category, hint, _ = log_exception(f"{current_stage}@{model_name}", exc)
                    print(f"\n[ERROR] model={model_name} | stage={current_stage} | type={category} | {hint}")
                    print(f"        Full traceback saved to: {LOG_FILE}")

                    if category == "QUOTA_LIMIT" and retries_left > 0:
                        wait_s = parse_retry_delay(exc)
                        retries_left -= 1
                        print(f"        Waiting {wait_s}s before retrying {model_name}...\n")
                        await asyncio.sleep(wait_s)
                        continue

                    model_health.append((model_name, category))
                    break

            if succeeded:
                break
            if model_health[-1][1] not in FALLBACK_CATEGORIES:
                break
            if idx < len(MODEL_CANDIDATES):
                print(f"        Falling back to next model: {MODEL_CANDIDATES[idx]}\n")
    finally:
        await mcp_toolset.close()

    emit_model_health_report(model_health)

    if not succeeded:
        print("[FAIL] Pipeline did not complete. Check logs/err.log for details.")
        return False

    report_src = Path("workspace/anomaly_report.json")
    if report_src.exists():
        data = json.loads(report_src.read_text(encoding="utf-8"))
        data_dir = Path("data")
        data_dir.mkdir(exist_ok=True)
        shutil.copy(report_src, data_dir / "latest.json")
        shutil.copy(report_src, data_dir / f"{target_date}.json")
        print(f"Saved report to data/latest.json and data/{target_date}.json (top 1: {data['top_3'][0]['city']})")

        removed = cleanup_old_reports(data_dir, target_date, keep_days=30)
        if removed:
            print(f"[HOUSEKEEPING] Removed {removed} report(s) older than 30 days.")
        update_report_index(data_dir)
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