# Global Weather Anomaly Agent Harness

A multi-agent weather anomaly monitoring system built to demonstrate production-oriented **Agent Harness Engineering**—combining sandboxed execution, deterministic security policies, MCP tool integration, progressive skill loading, role-based workflow orchestration, and resilient model fallback.

**Live Map:** https://en-huei.github.io/weather-agent-harness/

## Architecture

```mermaid
flowchart TB
    Trigger["GitHub Actions (Daily) / CLI"] --> WF["agents/workflow.py (SequentialAgent + Model Fallback)"]

    subgraph Agents["Multi-Agent Orchestration (Least Privilege)"]
        C["collector (MCP + write file)"]
        A["analyst (Skills + read/write + run Python)"]
        R["reviewer (read-only validation)"]
        C --> A --> R
    end

    WF --> C

    subgraph Harness["harness/ (Control Plane & Guardrails)"]
        ST["sandbox_tools.py"]
        PL["policy.py"]
        SL["skill_loader.py"]
        EH["error_handler.py"]
        ST --> PL
    end

    MCP["mcp_servers/weather_mcp.py (FastMCP)"] --> API["Open-Meteo API"]
    SK["skills/weather-anomaly/SKILL.md"]
    WS["workspace/ (isolated sandbox)"]
    DT["data/ (latest.json, index.json, 30d snapshots)"]
    WEB["web/index.html (Leaflet Map)"]

    C -->|"Stdio MCP"| MCP
    C --> ST
    A --> SL --> SK
    A --> ST
    R --> ST
    ST <--> WS
    WF -->|"Export + 30d Housekeeping"| DT
    WEB --> DT
```

## Design Note

For a strictly fixed daily batch calculation, a pure Python script would be faster and lower-cost than an LLM pipeline. Here, the agent workflow intentionally pairs deterministic Python execution for accurate Z-score math with LLM-driven orchestration, schema review, and Traditional Chinese narrative summaries—demonstrating how to wrap AI agents inside safe, verifiable engineering boundaries.

## Quickstart

### Local (python 3.12 for example)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Verify security policy guardrails
PYTHONPATH=. pytest -v

# Run the multi-agent pipeline (Gemini API Key or Vertex AI ADC)
export GEMINI_API_KEY="your-api-key"
python3 -m agents.workflow

# Preview the interactive map
python3 -m http.server 8000
# Open http://localhost:8000/web/
```

### Docker
```bash
docker build -t weather-agent-harness .
docker run --rm -e GEMINI_API_KEY="your-api-key" weather-agent-harness
```

## Automation & Deployment
* GitHub Actions (`.github/workflows/daily_weather.yml`): Runs daily at `00:15 UTC` (or manually via `workflow_dispatch`), executes policy tests, runs the agent pipeline, prunes snapshots older than 30 days, updates `data/index.json`, and commits updated JSON back to `main`.

* GitHub Pages: Serves `web/index.html` (via root `index.html` redirect) with a dynamic date selector populated directly from `data/index.json`.