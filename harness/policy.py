from pathlib import Path

FORBIDDEN_NAMES = {".env", ".git", ".mcp.json"}
ALLOWED_COMMANDS = {"python3", "ls"}


class PolicyViolationError(PermissionError):
    """Raised when an agent tool call violates harness security policy."""


def resolve_safe_path(workspace_root: Path, user_path: str) -> Path:
    root = workspace_root.resolve()
    candidate = (root / user_path).resolve()

    if candidate != root and root not in candidate.parents:
        raise PolicyViolationError(f"Path escape blocked: {user_path}")

    for part in Path(user_path).parts:
        if part in FORBIDDEN_NAMES or part.startswith(".env"):
            raise PolicyViolationError(f"Access to sensitive path blocked: {user_path}")

    return candidate


def validate_command(cmd_parts: list[str]) -> None:
    if not cmd_parts:
        raise PolicyViolationError("Empty command blocked")
    executable = Path(cmd_parts[0]).name
    if executable not in ALLOWED_COMMANDS:
        raise PolicyViolationError(f"Command '{executable}' is not in allowlist: {ALLOWED_COMMANDS}")
