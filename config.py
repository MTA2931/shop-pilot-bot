import os
from dotenv import load_dotenv

load_dotenv()


# --------------------------------------------------
# Telegram Bot
# --------------------------------------------------

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")


# --------------------------------------------------
# ShopPilot API
# --------------------------------------------------

SHOP_API_URL = os.getenv(
    "SHOP_API_URL",
    "http://127.0.0.1:5000/api/v1"
).rstrip("/")

CUSTOMER_BOT_API_TOKEN = os.getenv(
    "CUSTOMER_BOT_API_TOKEN"
)


# --------------------------------------------------
# Validation
# --------------------------------------------------

if not TELEGRAM_BOT_TOKEN:
    raise RuntimeError(
        "TELEGRAM_BOT_TOKEN is missing from .env"
    )

if not CUSTOMER_BOT_API_TOKEN:
    raise RuntimeError(
        "CUSTOMER_BOT_API_TOKEN is missing from .env"
    )

# --------------------------------------------------
# Payment Card
# --------------------------------------------------

PAYMENT_CARD_NUMBER = os.getenv("PAYMENT_CARD_NUMBER", "")
PAYMENT_CARD_HOLDER = os.getenv("PAYMENT_CARD_HOLDER", "")