from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path

from telegram.ext import ApplicationBuilder

from .database import Database
from .handlers import BotDeps, build_handlers
from .utils import load_config


logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Service business Telegram bot")
    parser.add_argument(
        "--config",
        default=str(Path(__file__).with_name("config.json")),
        help="Path to config.json",
    )
    parser.add_argument(
        "--db",
        default=str(Path(__file__).with_name("bot.db")),
        help="Path to SQLite database file",
    )
    parser.add_argument(
        "--webhook",
        action="store_true",
        help="Run in webhook mode instead of polling",
    )
    parser.add_argument(
        "--webhook-url",
        default=os.environ.get("WEBHOOK_URL", ""),
        help="Public webhook URL (for webhook mode)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("PORT", "8080")),
        help="Port for webhook HTTP server",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    cfg = load_config(args.config)
    db = Database(args.db)
    deps = BotDeps(cfg=cfg, db=db)

    token = cfg.bot_token or os.environ.get("BOT_TOKEN")
    if not token:
        raise RuntimeError("Bot token is missing. Set bot_token in config.json or BOT_TOKEN env var.")

    app = ApplicationBuilder().token(token).build()

    for h in build_handlers(deps):
        app.add_handler(h)

    if args.webhook:
        if not args.webhook_url:
            raise RuntimeError("WEBHOOK_URL or --webhook-url is required in webhook mode.")
        logger.info("Starting bot in WEBHOOK mode on port %s", args.port)
        app.run_webhook(
            listen="0.0.0.0",
            port=args.port,
            url_path="",
            webhook_url=args.webhook_url,
        )
    else:
        logger.info("Starting bot in POLLING mode")
        app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()


