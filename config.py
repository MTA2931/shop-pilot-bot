import os
from dotenv import load_dotenv

load_dotenv()

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

SHOP_API_URL = os.getenv(
    "SHOP_API_URL",
    "http://127.0.0.1:5000/api/v1"
).rstrip("/")

SHOP_API_TOKEN = os.getenv("SHOP_API_TOKEN")

ALLOWED_TELEGRAM_USER_IDS = {
    int(item.strip())
    for item in os.getenv(
        "TELEGRAM_ALLOWED_USER_IDS", ""
    ).split(",")
    if item.strip().isdigit()
}

if not TELEGRAM_BOT_TOKEN:
    raise RuntimeError("TELEGRAM_BOT_TOKEN is missing!")

if not SHOP_API_TOKEN:
    raise RuntimeError("SHOP_API_TOKEN is missing!")

if not ALLOWED_TELEGRAM_USER_IDS:
    raise RuntimeError(
        "Set TELEGRAM_ALLOWED_USER_IDS in bot/.env"
    )