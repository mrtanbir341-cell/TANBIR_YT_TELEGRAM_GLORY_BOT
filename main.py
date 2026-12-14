# -*- coding: utf-8 -*-
import asyncio
import sys

if sys.platform != "win32":
    try:
        import uvloop
        uvloop.install()
    except Exception:
        pass

import warnings
warnings.filterwarnings("ignore")
try:
    import urllib3
    urllib3.disable_warnings()
except Exception:
    pass

from bot_state import bot_state
import br_engine
from telegram_bot import run_bot


async def main():
    br_engine.set_bot_state(bot_state)
    bot_state.log("=" * 50, "info")
    bot_state.log("  TANBIR YT — Telegram Bot Started", "success")
    bot_state.log("  Admin ID: 7198873848", "info")
    bot_state.log("=" * 50, "info")
    app = await run_bot()
    bot_state.log("[BOT] Telegram bot polling started. Send /start in Telegram.", "success")
    try:
        while True:
            await asyncio.sleep(3600)
    except (KeyboardInterrupt, asyncio.CancelledError):
        bot_state.log("[BOT] Shutting down...", "warning")
    finally:
        try: await app.updater.stop()
        except Exception: pass
        try: await app.stop()
        except Exception: pass
        try: await app.shutdown()
        except Exception: pass


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nShutdown.")
