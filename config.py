"""Settings, read from the .env file if there is one."""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE = Path(__file__).resolve().parent
load_dotenv(BASE / ".env")

DB_PATH = os.getenv("NOC_DB", str(BASE / "noc.db"))
CHECK_INTERVAL = max(5, int(os.getenv("CHECK_INTERVAL") or 60))
FAILS_BEFORE_ALERT = max(1, int(os.getenv("FAILS_BEFORE_ALERT") or 3))
KEEP_DAYS = 30
TIMEOUT = 8  # seconds to wait for one check

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

SMTP_HOST = os.getenv("SMTP_HOST") or "smtp.gmail.com"
SMTP_PORT = int(os.getenv("SMTP_PORT") or 587)
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
ALERT_EMAIL_TO = os.getenv("ALERT_EMAIL_TO", "")
