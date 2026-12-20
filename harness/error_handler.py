import traceback
from datetime import datetime
from pathlib import Path

LOG_FILE = Path("logs/err.log")


def classify_error(exc: Exception) -> tuple[str, str, bool]:
    """Return (category, short_hint, is_retryable)."""
    msg = str(exc)
    if "503" in msg or "UNAVAILABLE" in msg:
        return ("LLM_OVERLOAD", "模型伺服器暫時壅塞 (503)，可稍後重試", True)
    if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
        return ("QUOTA_LIMIT", "觸發 API 配額或頻率限制 (429)", True)
    if "403" in msg or "BILLING_DISABLED" in msg or "PERMISSION_DENIED" in msg:
        return ("AUTH_OR_BILLING", "專案帳單停用或憑證權限不足 (403)", False)
    if "404" in msg or "NOT_FOUND" in msg:
        return ("MODEL_OR_RESOURCE_NOT_FOUND", "找不到指定的模型或資源 (404)", False)
    if "MCP" in msg or "Connection closed" in msg:
        return ("MCP_ERROR", "MCP Server 啟動或連線失敗", False)
    return ("UNEXPECTED", type(exc).__name__, False)


def log_exception(stage: str, exc: Exception) -> tuple[str, str, bool]:
    """Write full traceback to logs/err.log and return error classification."""
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    category, hint, retryable = classify_error(exc)
    timestamp = datetime.now().isoformat(timespec="seconds")

    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(f"\n[{timestamp}] stage={stage} category={category}\n")
        f.write(f"hint={hint}\n")
        f.write(traceback.format_exc())
        f.write("-" * 60 + "\n")

    return category, hint, retryable