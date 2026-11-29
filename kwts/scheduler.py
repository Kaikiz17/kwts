"""The proactive loop: every N minutes Mission Control re-runs the forecast and decides whether to bug you."""
import json, socket, threading, time, http.client
from datetime import timedelta
from . import config, gut, brain, notify


def _alerted_recently(kind, minutes):
    last = gut.kv_get(f"last_{kind}")
    return last and (time.time() - last) < minutes * 60


def tick(force=False):
    """One pass of the agent loop. Returns what it decided (handy for demos: POST /api/tick)."""
    actions = []
    f = gut.forecast()
    now = gut.now()
    recently_went = f["hours_since_last"] is not None and f["hours_since_last"] < 1

    # 1. Incoming landfall alert
    if (f["p_next_1h"] >= config.ALERT_THRESHOLD and not recently_went and not _alerted_recently("landfall", 90)) or force:
        fb = (f"{int(f['p_next_1h']*100)}% chance of landfall within the hour. Most likely touchdown {f['landfall_most_likely']}. "
              f"{f['threat_level']['label']}. Locate porcelain.")
        msg = brain.narrate("incoming-landfall alert", {k: f[k] for k in ("p_next_1h", "landfall_most_likely", "expected_bristol", "threat_level", "active_triggers")}, fb)
        r = notify.push("🚨 KWTS: Landfall Warning", msg, priority=5, tags="rotating_light,poop")
        gut.add_alert("landfall", msg); gut.kv_set("last_landfall", time.time())
        actions.append({"alert": "landfall", "message": msg, "push": r})

    # 2. Pre-departure briefings for scheduled trips
    for d in gut.pending_departures():
        mins = (d["leave_at"] - now).total_seconds() / 60
        if mins <= 45:
            c = gut.check_departure(d["hours"], max(0, mins))
            fb = f"Launch in {max(0,int(mins))} min ({d['hours']:g}h mission). {int(c['p_landfall_during_trip']*100)}% in-flight risk. {c['verdict']}"
            msg = brain.narrate("pre-departure go/no-go briefing", c, fb)
            r = notify.push("🚀 KWTS: Pre-Launch Briefing", msg, priority=4, tags="rocket")
            gut.add_alert("departure", msg); gut.mark_departure_warned(d["id"])
            actions.append({"alert": "departure", "message": msg, "push": r})

    # 3. Morning gut weather report (once a day)
    today = now.date().isoformat()
    if config.MORNING_HOUR <= now.hour < config.MORNING_HOUR + 4 and gut.kv_get("morning_report") != today:
        fb = (f"Good morning. Today's gut weather: most likely landfall {f['landfall_most_likely']}, "
              f"{int(f['p_next_3h']*100)}% chance within 3h, Bristol {f['expected_bristol']} expected. Plan accordingly.")
        msg = brain.narrate("morning gut weather report", {k: f[k] for k in ("landfall_most_likely", "window_80pct", "p_next_3h", "expected_bristol", "avg_interval_h")}, fb)
        r = notify.push("☀️ KWTS Morning Gut Weather", msg, priority=3, tags="sunny")
        gut.add_alert("morning", msg); gut.kv_set("morning_report", today)
        actions.append({"alert": "morning", "message": msg, "push": r})

    gut.kv_set("last_tick", {"at": now.isoformat(timespec="seconds"), "p_next_1h": f["p_next_1h"], "actions": len(actions)})
    return {"forecast": {k: f[k] for k in ("p_next_1h", "landfall_most_likely", "threat_level")}, "actions": actions}


def _sprite_task_heartbeat():
    """Optional: hold the Sprite awake with the Tasks API so the loop never pauses (costs compute!)."""
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.settimeout(5); s.connect("/.sprite/api.sock")
        conn = http.client.HTTPConnection("sprite"); conn.sock = s
        conn.request("PUT", "/v1/tasks/kwts-loop", body=json.dumps({"expire": "5m"}), headers={"Content-Type": "application/json"})
        conn.getresponse().read(); conn.close()
    except Exception as e:
        print(f"[kwts] task heartbeat failed: {e}")


def start():
    def loop():
        time.sleep(5)
        while True:
            try:
                if config.KEEP_AWAKE:
                    _sprite_task_heartbeat()
                tick()
            except Exception as e:
                print(f"[kwts] tick error: {e}")
            # sleep in 60s slices so a warm Sprite wake catches up quickly
            for _ in range(config.CHECK_MINUTES):
                if config.KEEP_AWAKE:
                    _sprite_task_heartbeat()
                time.sleep(60)
    threading.Thread(target=loop, daemon=True, name="kwts-scheduler").start()
