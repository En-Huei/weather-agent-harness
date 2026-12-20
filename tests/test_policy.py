import pytest
from pathlib import Path
from harness.policy import PolicyViolationError, resolve_safe_path, validate_command


def test_allows_normal_workspace_file(tmp_path: Path):
    safe = resolve_safe_path(tmp_path, "analysis.py")
    assert safe == (tmp_path / "analysis.py").resolve()


def test_blocks_path_traversal(tmp_path: Path):
    with pytest.raises(PolicyViolationError, match="Path escape blocked"):
        resolve_safe_path(tmp_path, "../../etc/passwd")


def test_blocks_env_file(tmp_path: Path):
    with pytest.raises(PolicyViolationError, match="sensitive path blocked"):
        resolve_safe_path(tmp_path, ".env")


def test_blocks_symlink_escape(tmp_path: Path):
    outside = tmp_path.parent / "secret.txt"
    outside.write_text("secret")
    link = tmp_path / "escape.txt"
    link.symlink_to(outside)
    with pytest.raises(PolicyViolationError, match="Path escape blocked"):
        resolve_safe_path(tmp_path, "escape.txt")


def test_command_allowlist():
    validate_command(["python3", "analysis.py"])
    with pytest.raises(PolicyViolationError, match="not in allowlist"):
        validate_command(["rm", "-rf", "/"])
