"""
__main__.py - Starts the web app:  python -m web

Then get a sign-in link with /weblink in Telegram, or with `python -m web.login`.
"""

import uvicorn

import memory
from core import config
from core.assistant import Assistant
from pricewatch import storage as pricewatch_storage
from web.app import create_app


def main() -> None:
    if not config.ALLOWED_USER_ID:
        raise SystemExit(
            "TELEGRAM_USER_ID is missing in .env. The web app speaks as that user, so that your tracked "
            "products and memory are the same ones you see in Telegram."
        )
    memory.init_db()  # The same databases the Telegram bot uses.
    pricewatch_storage.init_db()

    app = create_app(Assistant(), user_id=config.ALLOWED_USER_ID)

    if config.WEB_HOST not in ("127.0.0.1", "localhost"):
        print(f"WARNING: listening on {config.WEB_HOST}. Put HTTPS in front of it (for example Tailscale) "
              "and set WEB_ALLOWED_HOSTS; the browser also needs HTTPS to allow the microphone.")
    print(f"Web app at {config.WEB_PUBLIC_URL} (listening on {config.WEB_HOST}:{config.WEB_PORT}).")
    print("Get a sign-in link with /weblink in Telegram, or run: python -m web.login")
    uvicorn.run(app, host=config.WEB_HOST, port=config.WEB_PORT, log_level="info")


if __name__ == "__main__":
    main()
