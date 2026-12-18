
"""
ShopPilot Telegram Bot
Application Entry Point
"""

import logging
import sys

from bot import main as start_bot


def setup_logging():
    logging.basicConfig(
        format=(
            "%(asctime)s | "
            "%(levelname)s | "
            "%(name)s | "
            "%(message)s"
        ),
        level=logging.INFO,
        handlers=[
            logging.StreamHandler(sys.stdout)
        ],
    )


def main():
    setup_logging()

    logger = logging.getLogger("shoppilot")

    try:
        logger.info("Starting ShopPilot Telegram Bot...")

        start_bot()

    except KeyboardInterrupt:
        logger.info("Bot stopped by user.")

    except Exception:
        logger.exception("Failed to start ShopPilot Bot.")
        raise


if __name__ == "__main__":
    main()
