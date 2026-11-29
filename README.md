# 💩 KWTS — Know When To Shit

**An autonomous bowel-forecasting agent that lives on a Fly.io Sprite, thinks with Ollama, and texts your phone before your colon does.**

Built for Fly.io **Hacksgiving 2026** (gunning for the Weird Uncle Award).

> "93% chance of an in-flight emergency mid-sermon. NO-GO. Toilet first, then praise." — KWTS, deciding whether I can go to church

**Runs on a [Fly.io Sprite](https://sprites.dev)** as a persistent service. **Ollama Cloud is the brain**, reached through the **Sprites Ollama connector** (the Sprites gateway holds the API key, so the Sprite never sees it).

KWTS is not a chatbot. It's Mission Control for your gut:

- **Gut telemetry** — log drops (time + Bristol Stool Scale 1-7) and intake (coffee, meals, spicy food, water). Stored in SQLite on the Sprite's persistent disk.
- **Starts empty, learns only from you** — no sample data. A 10-second first-run flow asks when you last went and your usual times; forecasts run in an honest "learning" mode until you've logged 5 shits, then unlock fully. Every number comes from your own logs.
- **Installable app (PWA)** — Add to Home Screen on iOS/Android and it opens full-screen like a native app. Data lives on the Sprite.
- **Next Shit Forecast** — a real statistical model: renewal hazard from your average interval, your personal time-of-day pattern, gastrocolic-reflex trigger curves (coffee ~30 min, meals ~45 min, spicy food ~8 h "Ring of Fire"), and a post-drop refractory period. It outputs probability windows (next 1h / 3h / 24h), peak landfall time, 50/50 ETA, an expected Bristol "front", and a DEFCON threat level.
- **Leaving-the-house check** — "heading out for 3 hours" → probability of an in-flight emergency, DEFCON level, verdict: **GO NOW** or **safe to leave**. Schedule a departure and it pushes a go/no-go briefing ~45 min before launch.
- **Ollama is the brain** — natural-language chat goes through an agent loop: Ollama (`glm-5.3-flash` by default, falls back to `gpt-oss:120b`) gets the tools (`log_drop`, `log_intake`, `get_forecast`, `check_departure`, `schedule_departure`, `get_history`, `get_achievements`, `send_push`) via `/api/chat` tool calling, decides what to call, and narrates the results as a deadpan bowel meteorologist / NASA launch controller. It never invents numbers: the stats engine does the maths, the LLM does the vibes.
- **Proactive loop** — a background scheduler re-runs the forecast every 10 min and pushes to your phone (ntfy.sh, no account; Telegram optional): landfall warnings, pre-departure briefings, and a morning gut weather report. Ollama writes every push.
- **Achievements** — Iron Colon (7-day streak), Swiss Clockwork, Golden Snake Charmer, Coffee Rocket, Ring of Fire, Double Tap, Night Shift…
- **🆘 Panic mode** — big red button: breathing/clenching protocol + nearest toilets from OpenStreetMap (falls back to a map search).
- **Never dies on stage** — if Ollama is unreachable, a rule-based mock brain speaks the same tool-calling protocol so the demo keeps going.

Stack: Python 3 **standard library only** (no pip install), SQLite, one HTML file.

```
kwts/
  kwts/config.py     env + .env loader
  kwts/gut.py        data store, forecast engine, departure risk, achievements, onboarding
  kwts/brain.py      Ollama client (Sprites connector or direct), tools, agent loop, mock brain
  kwts/scheduler.py  proactive loop (+ optional Sprite Tasks API keep-awake)
  kwts/notify.py     ntfy / Telegram push
  kwts/server.py     HTTP API + web UI server
  static/index.html  Mission Control UI
  cli.py             command line
  deploy/sprite-setup.sh   registers the Sprite service
```

## Run locally (30 seconds)

```bash
cp .env.example .env          # optional
KWTS_LLM_MODE=mock ./run.sh   # http://localhost:8080  (starts empty, with a first-run flow)
python3 cli.py chat "had 2 coffees, leaving for a 3 hour meeting"
python3 cli.py forecast
```

## Deploy on a Fly.io Sprite

Commands below are from the Sprites docs (docs.sprites.dev / docs.fly.io/sprites), checked on 29 Nov 2026.

**1. Install the CLI and log in (on your laptop)**
```bash
curl -fsSL https://sprites.dev/install.sh | sh
sprite login
```

**2. Create the Sprite**
```bash
sprite create kwts --skip-console
sprite use kwts
```

**3. Get the code onto it** (pick one)
```bash
# a) upload the zip directly (no GitHub needed)
sprite exec --file kwts.zip:/home/sprite/kwts.zip -- python3 -m zipfile -e /home/sprite/kwts.zip /home/sprite/
# b) or clone your repo
sprite exec -- git clone https://github.com/<you>/kwts.git /home/sprite/kwts
```

**4. Configure** — open a shell and edit `.env` (set `NTFY_TOPIC`, `KWTS_ACCESS_KEY`):
```bash
sprite console
cd ~/kwts && cp .env.example .env && nano .env    # (or vi)
```

**5. Set up the Ollama Cloud connector (this is the "Sprites connector" rule)**
1. Create an API key at <https://ollama.com/settings/keys>.
2. Fly.io dashboard → your org → **Sprites → Connectors → Add connection → Ollama Cloud**, paste the key.
3. In the connector's **Access Configuration**: turn off "Allow all sprites", set **Name Prefix = `kwts`**, save.
4. Test it from the **Gateway Playground** (pick the `kwts` Sprite).

KWTS auto-discovers the connector at boot by calling `https://api.sprites.dev/v1/gateway/list` from inside the Sprite and picking the Ollama entry's `gateway_base_url`, then sends `POST <gateway_base_url>/api/chat` **without any API key** — the Sprites gateway attaches the stored credential. The key never touches the Sprite. If auto-discovery doesn't find it, copy the gateway URL from the connector detail page into `.env` as `SPRITES_OLLAMA_GATEWAY=...`.

Check the brain is reachable: `cd ~/kwts && python3 cli.py ollama-check` (must say `MISSION CONTROL ONLINE`, not `401`).

**6. Run it as a persistent service** (inside `sprite console`):
```bash
cd ~/kwts && bash deploy/sprite-setup.sh
# = sprite-env services create kwts --cmd python3 --args "-u,-m,kwts.server" --dir /home/sprite/kwts --http-port 8080
tail -f /.sprite/logs/services/kwts.log     # look for: brain: {'backend': 'sprites-connector:ollama-cloud', ...}
```
After editing `.env` later, restart it: `sprite-env services restart kwts` (or re-run the create command).

**7. Get the public URL** (laptop):
```bash
sprite url                       # shows the URL + auth mode
sprite url update --auth public  # make it reachable from your phone
```
Open `https://<your-sprite-url>/?key=<KWTS_ACCESS_KEY>` once on your phone (the key is remembered). Install the **ntfy** app and subscribe to your `NTFY_TOPIC`. Hit "test push" in the UI.

### The proactive loop and Sprite sleep
Sprites pause when idle (no compute bill). The service survives that: it is frozen on a warm pause, restarted on a cold wake, and catches up on its next tick, but **while paused it can't push alerts**. Options:
- `KWTS_KEEP_AWAKE=1` — the scheduler refreshes a 5-minute hold through the Sprite **Tasks API** (`/.sprite/api.sock`, `PUT /v1/tasks/kwts-loop`) every minute, so the agent runs 24/7. This uses compute the whole time.
- Or keep it asleep and point a free external cron (e.g. cron-job.org) at `POST https://<sprite-url>/api/tick?key=<key>` every 10-15 min. Each request wakes the Sprite.

## API
| Method | Path | Body |
|---|---|---|
| GET | `/api/status` | full dashboard state |
| GET | `/api/forecast` | forecast JSON |
| POST | `/api/chat` | `{"message": "..."}` → agent reply + tool trace |
| POST | `/api/drop` | `{"bristol": 4, "notes": ""}` |
| POST | `/api/intake` | `{"kind": "coffee|meal|spicy|water|other", "description": "", "size": "small|medium|large"}` |
| POST | `/api/leaving` | `{"hours": 3}` |
| POST | `/api/tick` | `{"force": true}`: run the proactive loop now (demo) |
| POST | `/api/panic` | `{"lat":.., "lon":..}` |
| POST | `/api/onboard` | `{"last": "just_now|few_hours|this_morning|yesterday", "usual_times": ["morning"]}` |
| POST | `/api/reset` | `{"confirm": "RESET"}` wipes all data |
| POST | `/api/test-push` | send a test push notification |

Auth: header `X-KWTS-Key` or `?key=` when `KWTS_ACCESS_KEY` is set.

## Doc uncertainties (honest notes)
- The Ollama Cloud connector is listed in the Sprites ecosystem catalog ("Ollama Cloud · API key · BYOK", "availability varies by organization during rollout"). The exact provider slug in the gateway URL isn't documented. That's why KWTS discovers it from `/v1/gateway/list` and also accepts `SPRITES_OLLAMA_GATEWAY`. If the connector isn't enabled for your org yet, set `OLLAMA_API_KEY` in `.env` to call ollama.com directly, or add a **Custom API** connector (base URL `https://ollama.com`, header auth, Bearer).
- Model: defaults to `glm-5.3-flash`. In tests on 29 Nov it had the most reliable tool calls, was the funniest and took about 2-3 s per turn. Tested against `gpt-oss:120b` (fast but sometimes nonsensical), `gpt-oss:20b` (slower, weaker) and `kimi-k2.6` (once skipped the departure tool). Change it with `OLLAMA_MODEL`.

*Not medical advice. Consult a doctor, not a forecaster, about your bowels.*
