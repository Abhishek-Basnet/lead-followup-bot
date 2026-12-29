"""Shared configuration and lightweight helpers (standard library only)."""

from datetime import date, datetime, timezone
import os
from pathlib import Path
import re
from typing import Optional

DEFAULT_MODEL = "claude-sonnet-5"
_EMAIL_RE = re.compile(r"^[^@\s<>\"']+@[^@\s<>\"']+\.[^@\s<>\"']+$")


def get_model() -> str:
    """Return the configured Anthropic model name."""
    return os.environ.get("ANTHROPIC_MODEL", "").strip() or DEFAULT_MODEL


def get_sender_name() -> str:
    """Optional sender name for draft sign-offs."""
    return os.environ.get("SENDER_NAME", "").strip()


def get_company_name() -> str:
    """Optional sender company name for draft context."""
    return os.environ.get("COMPANY_NAME", "").strip()


def get_today_utc() -> date:
    """Return the current date in UTC for consistent scoring across hosts."""
    return datetime.now(timezone.utc).date()


def get_int_env(name: str, default: int, minimum: int = 0) -> int:
    """Read an integer env var with safe fallback and lower bound."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(value, minimum)


def is_valid_email(email: str) -> bool:
    """Basic format check guarding against empty/malformed/injected addresses."""
    if not email or any(ch in email for ch in ("\r", "\n", "\x00")):
        return False
    return bool(_EMAIL_RE.match(email.strip()))


def sanitize_header_value(value: str) -> str:
    """Strip CR/LF and control characters from email header fields like Subject."""
    cleaned = re.sub(r"[\r\n\x00-\x1f\x7f]+", " ", value or "")
    return re.sub(r"\s+", " ", cleaned).strip()


def load_dotenv(path: str = ".env") -> bool:
    """Load key=value pairs from a .env file into os.environ (setdefault).

    Existing environment variables always take precedence. Returns True if
    the file existed and was parsed.
    """
    env_path = Path(path)
    if not env_path.is_file():
        return False

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        os.environ.setdefault(key, value)
    return True


def create_anthropic_client() -> Optional[object]:
    """Create a single reusable Anthropic client if ANTHROPIC_API_KEY is set.

    Returns None when running offline/mock mode so the SDK is never imported
    unless live calls are actually enabled.
    """
    if not os.environ.get("ANTHROPIC_API_KEY", "").strip():
        return None
    import anthropic

    return anthropic.Anthropic()
