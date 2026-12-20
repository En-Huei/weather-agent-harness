import os
import subprocess
import sys
from pathlib import Path
from harness.policy import PolicyViolationError, resolve_safe_path, validate_command

WORKSPACE_ROOT = Path("workspace").resolve()
WORKSPACE_ROOT.mkdir(exist_ok=True)


def list_workspace_files() -> str:
    """List files inside the sandboxed workspace directory."""
    files = [
        str(p.relative_to(WORKSPACE_ROOT))
        for p in sorted(WORKSPACE_ROOT.rglob("*"))
        if p.is_file()
    ]
    return "\n".join(files) if files else "(workspace is empty)"


def read_workspace_file(path: str) -> str:
    """Read a text file inside the sandboxed workspace."""
    try:
        target = resolve_safe_path(WORKSPACE_ROOT, path)
        if not target.exists():
            return f"Error: file '{path}' does not exist."
        return target.read_text(encoding="utf-8")
    except PolicyViolationError as e:
        return f"POLICY_BLOCKED: {e}"


def write_workspace_file(path: str, content: str) -> str:
    """Write a text file inside the sandboxed workspace."""
    try:
        target = resolve_safe_path(WORKSPACE_ROOT, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return f"OK: wrote {len(content)} chars to {path}"
    except PolicyViolationError as e:
        return f"POLICY_BLOCKED: {e}"


def run_python_script(script_name: str) -> str:
    """Execute a Python script inside the workspace with sensitive env vars stripped."""
    try:
        validate_command(["python3", script_name])
        target = resolve_safe_path(WORKSPACE_ROOT, script_name)
        if not target.exists():
            return f"Error: script '{script_name}' does not exist."

        clean_env = {
            k: v
            for k, v in os.environ.items()
            if not any(secret in k.upper() for secret in ("KEY", "TOKEN", "SECRET", "GOOGLE", "GEMINI"))
        }
        proc = subprocess.run(
            [sys.executable, str(target.relative_to(WORKSPACE_ROOT))],
            cwd=WORKSPACE_ROOT,
            env=clean_env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        return (
            f"exit_code={proc.returncode}\n"
            f"stdout:\n{proc.stdout[:4000]}\n"
            f"stderr:\n{proc.stderr[:2000]}"
        )
    except PolicyViolationError as e:
        return f"POLICY_BLOCKED: {e}"
    except subprocess.TimeoutExpired:
        return "Error: script timed out after 20s"