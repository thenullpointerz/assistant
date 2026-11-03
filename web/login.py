"""
login.py - Sign-in links from the terminal, for when the Telegram bot is not at hand.

  python -m web.login               prints a one-time link (valid for 5 minutes)
  python -m web.login --revoke-all  signs every device out
"""

import sys

from core import config
from web import auth


def main() -> None:
    if sys.argv[1:] == ["--revoke-all"]:
        print(f"Signed out {auth.end_all_sessions()} session(s) and cancelled any pending sign-in link.")
        return
    code = auth.create_login_code()
    print("Open this link in the browser where you want to sign in (it works once, for 5 minutes):")
    print(f"\n  {config.WEB_PUBLIC_URL}/login?code={code}\n")


if __name__ == "__main__":
    main()
