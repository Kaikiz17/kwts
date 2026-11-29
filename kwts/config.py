import os
from datetime import timezone, timedelta

def _load_dotenv():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(here, ".env")
    if not os.path.exists(path):
        return
    for line in open(path):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

_load_dotenv()

def env(k, d=None):
    v = os.environ.get(k)
    return v if v not in (None, "") else d

TZ_NAME = env("KWTS_TZ", "Africa/Lagos")
try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo(TZ_NAME)
except Exception:  # no tzdata: fall back to WAT
    TZ = timezone(timedelta(hours=1), "WAT")

DATA_DIR = os.path.expanduser(env("KWTS_DATA_DIR", "~/.kwts"))
DB_PATH = os.path.join(DATA_DIR, "kwts.db")
PORT = int(env("PORT", env("KWTS_PORT", "8080")))
HOST = env("KWTS_HOST", "0.0.0.0")
ACCESS_KEY = env("KWTS_ACCESS_KEY")          # optional shared secret for the web UI/API

# --- Brain (Ollama) ---
# LLM_MODE: auto | gateway | ollama | mock
LLM_MODE = env("KWTS_LLM_MODE", "auto")
OLLAMA_MODEL = env("OLLAMA_MODEL", "glm-5.3-flash")
OLLAMA_FALLBACK_MODELS = [m.strip() for m in env("OLLAMA_FALLBACK_MODELS", "gpt-oss:120b,gpt-oss:20b").split(",") if m.strip()]
OLLAMA_API_KEY = env("OLLAMA_API_KEY")
OLLAMA_HOST = env("OLLAMA_HOST", "https://ollama.com")   # direct Ollama Cloud (or local ollama)
# Full gateway base URL of the Sprites Ollama Cloud connector, e.g.
# https://api.sprites.dev/v1/gateway/<provider>/<connection_id>
SPRITES_OLLAMA_GATEWAY = env("SPRITES_OLLAMA_GATEWAY")
SPRITES_GATEWAY_LIST = env("SPRITES_GATEWAY_LIST", "https://api.sprites.dev/v1/gateway/list")
LLM_TIMEOUT = int(env("KWTS_LLM_TIMEOUT", "60"))

# --- Proactive loop ---
CHECK_MINUTES = int(env("KWTS_CHECK_MINUTES", "10"))
ALERT_THRESHOLD = float(env("KWTS_ALERT_THRESHOLD", "0.55"))   # P(landfall within 60 min)
MORNING_HOUR = int(env("KWTS_MORNING_HOUR", "7"))
KEEP_AWAKE = env("KWTS_KEEP_AWAKE", "0") == "1"   # hold the Sprite awake via Tasks API

# --- Push ---
NTFY_TOPIC = env("NTFY_TOPIC")
NTFY_SERVER = env("NTFY_SERVER", "https://ntfy.sh")
TELEGRAM_BOT_TOKEN = env("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = env("TELEGRAM_CHAT_ID")
