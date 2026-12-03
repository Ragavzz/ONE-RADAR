"""Runtime configuration, read once at import from the environment."""

import os
import re
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

# Load .env file automatically from project root, api folder or root
for _p in [
    Path(__file__).resolve().parent.parent / ".env",
    Path(__file__).resolve().parent / ".env",
    Path("/.env"),
]:
    if _p.exists():
        load_dotenv(_p, override=True)
        break
else:
    load_dotenv(override=True)

DATABASE_URL: str = os.getenv(
    "DATABASE_URL",
    ""
)
GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "").strip()
GROQ_MODEL: str = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()
GROQ_CHAT_URL: str = "https://api.groq.com/openai/v1/chat/completions"

NVIDIA_API_KEY: str = os.getenv("NVIDIA_API_KEY", "").strip()
NVIDIA_MODEL: str = os.getenv("NVIDIA_MODEL", "openai/gpt-oss-120b").strip()
NVIDIA_CHAT_URL: str = "https://integrate.api.nvidia.com/v1/chat/completions"


def __getattr__(name: str) -> Any:
    if name == "CHAT_API_KEY":
        return GROQ_API_KEY if GROQ_API_KEY else NVIDIA_API_KEY
    if name == "CHAT_MODEL":
        return GROQ_MODEL if GROQ_API_KEY else NVIDIA_MODEL
    if name == "CHAT_URL":
        return GROQ_CHAT_URL if GROQ_API_KEY else NVIDIA_CHAT_URL
    if name == "CHAT_PROVIDER":
        return "Groq" if GROQ_API_KEY else "NVIDIA NIM"
    raise AttributeError(f"module '{__name__}' has no attribute '{name}'")


# ExchangeRate-API. Keep this credential in the backend environment only.
EXCHANGE_RATE_API_KEY: str = os.getenv("EXCHANGE_RATE_API_KEY", "").strip()

# Reevol supplier directory (Finder → supplier lookup). Backend environment
# only: never sent to the browser, never hard-coded, never logged (callers
# log the request, never the key). The key raises the anonymous rate limit;
# the read endpoints themselves work without one.
REEVOL_API_KEY: str = os.getenv("REEVOL_API_KEY", "").strip()
# The REST mirror of the supplier directory, not the site root.
REEVOL_BASE_URL: str = os.getenv(
    "REEVOL_BASE_URL", "https://source.reevol.com/api/v1"
).rstrip("/")
REEVOL_TIMEOUT_SECONDS: float = float(os.getenv("REEVOL_TIMEOUT_SECONDS", "30"))
# Supplier profiles are re-read from their source every 6 hours, so a short
# in-process cache is plenty and keeps repeated lookups off the rate limit.
REEVOL_CACHE_TTL_SECONDS: float = float(os.getenv("REEVOL_CACHE_TTL_SECONDS", "1800"))
# Minimum gap between two upstream calls. The keyed tier allows 300 requests
# per minute, so 0.2s apart is the documented ceiling.
REEVOL_MIN_REQUEST_INTERVAL: float = float(os.getenv("REEVOL_MIN_REQUEST_INTERVAL", "0.2"))


def reevol_enabled() -> bool:
    """True when the supplier directory can be reached (key optional)."""
    return bool(REEVOL_BASE_URL)

# --- UN Comtrade (Market Radar → Price vs China) -------------------------
# Both keys come from the environment only. They are never sent to the
# browser, never hard-coded, and never logged (logs say "primary"/"secondary").
COMTRADE_PRIMARY_API_KEY: str = os.getenv("COMTRADE_PRIMARY_API_KEY", "").strip()
COMTRADE_SECONDARY_API_KEY: str = os.getenv("COMTRADE_SECONDARY_API_KEY", "").strip()
# Dedicated key name for the buyer-price benchmark. Legacy deployments may
# continue to use the primary/secondary pair above.
UN_COMTRADE_API_KEY: str = os.getenv("UN_COMTRADE_API_KEY", "").strip()
COMTRADE_BASE_URL: str = os.getenv("COMTRADE_BASE_URL", "https://comtradeapi.un.org").rstrip("/")
COMTRADE_TIMEOUT_SECONDS: float = float(os.getenv("COMTRADE_TIMEOUT_SECONDS", "30"))
# Key policy:
#   primary   — always use the primary key.
#   secondary — always use the secondary key.
#   fallback  — primary by default; switch to the secondary key ONLY when the
#               primary fails authentication (HTTP 401/403). Never switched for
#               ordinary upstream errors.
COMTRADE_KEY_MODE: str = os.getenv("COMTRADE_KEY_MODE", "fallback").strip().lower()
# UN Comtrade issues the primary and secondary key of a portal subscription as
# a pair sharing one account-level quota. They must NOT be used to bypass
# subscription limits, so switching keys on HTTP 429 is opt-in only.
COMTRADE_SECONDARY_ON_RATE_LIMIT: bool = os.getenv(
    "COMTRADE_SECONDARY_ON_RATE_LIMIT", "false"
).strip().lower() in {"1", "true", "yes"}
COMTRADE_MAX_RECORDS: int = int(os.getenv("COMTRADE_MAX_RECORDS", "2500"))
COMTRADE_MAX_RETRIES: int = int(os.getenv("COMTRADE_MAX_RETRIES", "2"))
COMTRADE_MIN_REQUEST_INTERVAL: float = float(os.getenv("COMTRADE_MIN_REQUEST_INTERVAL", "0.5"))
# In-process TTL cache for upstream responses (reads are served from Postgres;
# this only stops repeated upstream calls during syncs).
COMTRADE_CACHE_TTL_SECONDS: int = int(os.getenv("COMTRADE_CACHE_TTL_SECONDS", "3600"))
# Benchmark aggregates are historical, but Comtrade may revise datasets.
BUYER_BENCHMARK_CACHE_TTL_SECONDS: int = int(os.getenv("BUYER_BENCHMARK_CACHE_TTL_SECONDS", "21600"))
# Hard cap on periods per sync request, so one click cannot burn the quota.
COMTRADE_MAX_PERIODS_PER_SYNC: int = int(os.getenv("COMTRADE_MAX_PERIODS_PER_SYNC", "12"))


def comtrade_enabled() -> bool:
    """True when at least one API key is configured."""
    return bool(COMTRADE_PRIMARY_API_KEY or COMTRADE_SECONDARY_API_KEY or UN_COMTRADE_API_KEY)

SESSION_COOKIE = "one_radar_session"
SESSION_DAYS = 7
PASSWORD_ITERATIONS = 210_000
MAX_FILE_BYTES = 20 * 1024 * 1024
COLLECTION_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")

# --- rate limiting (per IP, sliding window) ---------------------------------
# Defaults are generous for a single-tenant dev box; tighten for multi-tenant
# or internet-facing deployments. Set RATE_LIMIT_ENABLED=false to disable.
RATE_LIMIT_ENABLED: bool = os.getenv("RATE_LIMIT_ENABLED", "true").strip().lower() in {"1", "true", "yes"}
RATE_LIMIT_READS_PER_MIN: int = int(os.getenv("RATE_LIMIT_READS_PER_MIN", "600"))
RATE_LIMIT_WRITES_PER_MIN: int = int(os.getenv("RATE_LIMIT_WRITES_PER_MIN", "120"))
RATE_LIMIT_AUTH_PER_MIN: int = int(os.getenv("RATE_LIMIT_AUTH_PER_MIN", "30"))
RATE_LIMIT_BURST: int = int(os.getenv("RATE_LIMIT_BURST", "100"))

# --- SMTP / Email notification configuration ------------------------------
SMTP_HOST: str = os.getenv("SMTP_HOST", "172.17.0.1").strip()
SMTP_PORT: int = int(os.getenv("SMTP_PORT", "1025"))
SMTP_USER: str = os.getenv("SMTP_USER", "").strip()
SMTP_PASSWORD: str = os.getenv("SMTP_PASSWORD", "").strip()
SMTP_FROM: str = os.getenv("SMTP_FROM", "notifications@oneradar.com").strip()
SMTP_TLS: bool = os.getenv("SMTP_TLS", "false").strip().lower() in {"1", "true", "yes"}
APP_URL: str = os.getenv("APP_URL", "http://localhost:3014").rstrip("/")

