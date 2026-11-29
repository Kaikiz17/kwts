"""Push notifications: ntfy.sh (default, free, no account) and/or Telegram."""
import json, urllib.request, urllib.parse
from . import config


def push(title, message, priority=3, tags="poop"):
    sent, errors = [], []
    if config.NTFY_TOPIC:
        try:
            req = urllib.request.Request(f"{config.NTFY_SERVER.rstrip('/')}/{config.NTFY_TOPIC}",
                                         data=message.encode("utf-8"), method="POST")
            req.add_header("Title", title.encode("ascii", "ignore").decode() or "KWTS")
            req.add_header("Priority", str(priority))
            req.add_header("Tags", tags)
            urllib.request.urlopen(req, timeout=10).read()
            sent.append("ntfy")
        except Exception as e:
            errors.append(f"ntfy: {e}")
    if config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID:
        try:
            data = urllib.parse.urlencode({"chat_id": config.TELEGRAM_CHAT_ID, "text": f"{title}\n{message}"}).encode()
            urllib.request.urlopen(f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage", data=data, timeout=10).read()
            sent.append("telegram")
        except Exception as e:
            errors.append(f"telegram: {e}")
    if not sent and not errors:
        print(f"[kwts push - no channel configured] {title}: {message}")
        return {"sent": [], "note": "No NTFY_TOPIC/Telegram configured; printed to log instead."}
    return {"sent": sent, "errors": errors}
