"""KWTS web server (stdlib only) + scheduler bootstrap."""
import json, os, random, urllib.parse, urllib.request
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from . import config, gut, brain, scheduler, notify

DEMO = os.environ.get("KWTS_DEMO", "0") == "1"   # sample data + /api/seed only when explicitly enabled
STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static")

PANIC_LINES = [
    "Breathe in through the nose. Clench with the confidence of a man who has never lost a battle.",
    "Do not cough. Do not laugh. Do not trust any fart. This is not a drill.",
    "Walk like a penguin with purpose. Short steps. Maximum dignity.",
    "Think dry thoughts: deserts. Crackers. Hand dryers.",
    "Do not trust a fart right now. Not even a little one.",
    "No sudden movements. The payload is armed.",
]


def find_toilets(lat, lon, radius=1500):
    q = f'[out:json][timeout:8];(node["amenity"="toilets"](around:{radius},{lat},{lon});' \
        f'node["amenity"~"fuel|fast_food|restaurant|cafe"](around:{radius // 2},{lat},{lon}););out 8;'
    try:
        req = urllib.request.Request("https://overpass-api.de/api/interpreter",
                                     data=urllib.parse.urlencode({"data": q}).encode(), headers={"User-Agent": "kwts-hackathon"})
        with urllib.request.urlopen(req, timeout=7) as r:
            els = json.loads(r.read()).get("elements", [])
    except Exception:
        els = []
    out = []
    for e in els:
        tags = e.get("tags", {})
        out.append({"name": tags.get("name") or tags.get("amenity", "toilet").replace("_", " ").title(),
                    "type": tags.get("amenity"),
                    "maps": f"https://www.google.com/maps/dir/?api=1&destination={e['lat']},{e['lon']}"})
    out.sort(key=lambda x: x["type"] != "toilets")
    return out[:6]


class H(BaseHTTPRequestHandler):
    server_version = "KWTS/1.0"

    def log_message(self, fmt, *a):
        print("[http] " + fmt % a)

    def _json(self, obj, code=200):
        b = json.dumps(obj, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers(); self.wfile.write(b)

    def _file(self, rel, ctype, cache=True):
        fp = os.path.join(STATIC, rel)
        if not os.path.isfile(fp):
            return self._json({"error": "not found"}, 404)
        b = open(fp, "rb").read()
        self.send_response(200); self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "public, max-age=86400" if cache else "no-cache")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def _authed(self):
        if not config.ACCESS_KEY:
            return True
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        return self.headers.get("X-KWTS-Key") == config.ACCESS_KEY or q.get("key", [None])[0] == config.ACCESS_KEY

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n: return {}
        try: return json.loads(self.rfile.read(n))
        except Exception: return {}

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path in ("/", "/index.html"):
            return self._file("index.html", "text/html; charset=utf-8", cache=False)
        if path == "/sw.js":
            return self._file("sw.js", "application/javascript", cache=False)
        if path == "/manifest.json":
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            k = q.get("key", [""])[0]
            m = json.load(open(os.path.join(STATIC, "manifest.json")))
            if k:
                m["start_url"] = "/?key=" + urllib.parse.quote(k)
            b = json.dumps(m).encode()
            self.send_response(200); self.send_header("Content-Type", "application/manifest+json")
            self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b); return
        if path.startswith("/icons/") and path.endswith(".png") and "/.." not in path:
            return self._file(path.lstrip("/"), "image/png")
        if path == "/healthz":
            return self._json({"ok": True})
        if not self._authed():
            return self._json({"error": "Wrong key. KWTS doesn't recognise this ass."}, 401)
        if path == "/api/status":
            return self._json({"brain": brain.brain_status(), "stage": gut.stage(), "forecast": gut.forecast(), "demo": DEMO, "achievements": gut.achievements(),
                               "history": gut.history(3), "alerts": gut.recent_alerts(5), "chat": gut.recent_chat(40), "last_tick": gut.kv_get("last_tick"),
                               "push": {"ntfy_topic": config.NTFY_TOPIC, "telegram": bool(config.TELEGRAM_BOT_TOKEN)}})
        if path == "/api/forecast":
            return self._json(gut.forecast())
        self._json({"error": "not found"}, 404)

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        if not self._authed():
            return self._json({"error": "bad key"}, 401)
        b = self._body()
        try:
            if path == "/api/chat":
                gut.kv_set("onboarded", True)  # talking to it counts as started: don't show the first-run screen again
                return self._json(brain.agent(str(b.get("message", ""))[:1000]))
            if path == "/api/drop":
                r = gut.log_drop(b.get("bristol", 4), b.get("notes", ""), b.get("minutes_ago", 0))
                fb = brain.MockLLM()._say("log_drop", r)
                say = brain.react("a shit", {"logged": r, "now": gut.today_summary()}, fb) if b.get("react", True) else fb
                gut.add_chat("assistant", say)
                return self._json({"result": r, "say": say, "stage": gut.stage()})
            if path == "/api/intake":
                r = gut.log_intake(b.get("kind", "meal"), str(b.get("description", ""))[:120], b.get("size", "medium"), b.get("minutes_ago", 0))
                fb = brain.MockLLM()._say("log_intake", r)
                say = brain.react("food or drink", {"logged": r, "now": gut.today_summary()}, fb) if b.get("react", True) else fb
                gut.add_chat("assistant", say)
                return self._json({"result": r, "say": say, "stage": gut.stage()})
            if path == "/api/onboard":
                return self._json(gut.onboard(b.get("last"), b.get("usual_times")))
            if path == "/api/reset":
                if b.get("confirm") != "RESET":
                    return self._json({"error": "confirm required"}, 400)
                return self._json(gut.reset_all())
            if path == "/api/leaving":
                return self._json(brain.agent(f"I'm leaving now for {b.get('hours', 2)} hours. Should I shit first?"))
            if path == "/api/tick":
                return self._json(scheduler.tick(force=bool(b.get("force"))))
            if path == "/api/seed":
                if not DEMO:
                    return self._json({"error": "demo mode is off"}, 403)
                return self._json(gut.seed_demo(int(b.get("days", 14))))
            if path == "/api/test-push":
                return self._json(notify.push("💩 KWTS test", "Test shit alert. If you can read this, the pipes work.", 3))
            if path == "/api/panic":
                lat, lon = b.get("lat"), b.get("lon")
                toilets = find_toilets(lat, lon) if lat and lon else []
                maps = f"https://www.google.com/maps/search/toilet/@{lat},{lon},16z" if lat and lon else "https://www.google.com/maps/search/public+toilet+near+me"
                gut.add_alert("panic", "Emergency protocol engaged")
                return self._json({"instructions": random.sample(PANIC_LINES, 3), "toilets": toilets, "maps_search": maps})
        except Exception as e:
            return self._json({"error": str(e)}, 500)
        self._json({"error": "not found"}, 404)


def main():
    import sys
    sys.stdout.reconfigure(line_buffering=True)
    gut.init_db()
    if DEMO and not gut.drops(60):
        print("[kwts] KWTS_DEMO=1 and empty database - loading sample history", gut.seed_demo())
    print(f"[kwts] brain: {brain.brain_status()}")
    scheduler.start()
    print(f"[kwts] online at http://{config.HOST}:{config.PORT}")
    ThreadingHTTPServer((config.HOST, config.PORT), H).serve_forever()


if __name__ == "__main__":
    main()
