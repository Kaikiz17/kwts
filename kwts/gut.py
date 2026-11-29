"""Gut data store + the Next Shit Forecast engine (pure statistics, no LLM)."""
import json, math, os, random, sqlite3, threading
from datetime import datetime, timedelta
from . import config

BRISTOL = {
    1: ("Rabbit Pellets", "Separate hard lumps. Constipation Front. Drink water, soldier."),
    2: ("Lumpy Log", "Sausage-shaped but lumpy. Mild drought conditions."),
    3: ("Cracked Sausage", "Sausage with cracks. Respectable. Solid B+."),
    4: ("The Golden Snake", "Smooth and soft. Textbook. The gods weep with joy."),
    5: ("Soft Nuggets", "Soft blobs, clear edges. Slight humidity."),
    6: ("Mushy Mudslide", "Fluffy, ragged edges. Storm warning."),
    7: ("Liquid Apocalypse", "Entirely liquid. Category 5. Hydrate and pray."),
}

# trigger kinds: (peak minutes after intake, spread minutes, strength)
TRIGGERS = {
    "coffee": (30, 15, 0.85),
    "meal":   (45, 20, 0.55),
    "spicy":  (8 * 60, 3 * 60, 0.7),   # the ring of fire arrives later
    "water":  (60, 30, 0.08),
    "other":  (45, 25, 0.25),
}
SIZE_MULT = {"small": 0.6, "medium": 1.0, "large": 1.5}

_lock = threading.RLock()
READY_LOGS = int(os.environ.get("KWTS_READY_LOGS", "5"))
USUAL_SLOTS = {"morning": 8, "midday": 13, "evening": 19, "night": 23}


def now():
    return datetime.now(config.TZ)


def _conn():
    os.makedirs(config.DATA_DIR, exist_ok=True)
    c = sqlite3.connect(config.DB_PATH, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c


def init_db():
    with _lock, _conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS drops(id INTEGER PRIMARY KEY, ts TEXT, bristol INTEGER, notes TEXT);
        CREATE TABLE IF NOT EXISTS intake(id INTEGER PRIMARY KEY, ts TEXT, kind TEXT, size TEXT, description TEXT);
        CREATE TABLE IF NOT EXISTS departures(id INTEGER PRIMARY KEY, leave_at TEXT, hours REAL, warned INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS chat(id INTEGER PRIMARY KEY, ts TEXT, role TEXT, content TEXT);
        CREATE TABLE IF NOT EXISTS alerts(id INTEGER PRIMARY KEY, ts TEXT, kind TEXT, message TEXT);
        CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
        """)


def _iso(dt):
    return dt.astimezone(config.TZ).isoformat(timespec="seconds")


def _parse(s):
    return datetime.fromisoformat(s).astimezone(config.TZ)


def fmt(dt):
    d = (dt.date() - now().date()).days
    return dt.strftime("%-I:%M %p") + {0: "", 1: " tomorrow", -1: " yesterday"}.get(d, dt.strftime(" %a %-d %b"))


# ---------------- writes ----------------
def log_drop(bristol=4, notes="", minutes_ago=0):
    bristol = max(1, min(7, int(bristol or 4)))
    ts = now() - timedelta(minutes=float(minutes_ago or 0))
    with _lock, _conn() as c:
        c.execute("INSERT INTO drops(ts,bristol,notes) VALUES(?,?,?)", (_iso(ts), bristol, notes or ""))
    name, desc = BRISTOL[bristol]
    return {"logged": "drop", "time": fmt(ts), "bristol": bristol, "bristol_name": name, "verdict": desc,
            "new_achievements": check_new_achievements()}


def log_intake(kind="meal", description="", size="medium", minutes_ago=0):
    kind = (kind or "other").lower().strip()
    if kind not in TRIGGERS:
        txt = f"{kind} {description}".lower()
        if any(w in txt for w in ("spicy", "chilli", "chili", "hot sauce", "curry", "jalapeno", "hot wings", "sriracha", "vindaloo")): kind = "spicy"
        elif any(w in txt for w in ("coffee", "tea", "espresso", "latte", "energy drink")): kind = "coffee"
        elif any(w in txt for w in ("water",)): kind = "water"
        elif any(w in txt for w in ("drink", "juice", "soda", "beer", "malt")): kind = "other"
        else: kind = "meal"
    size = {"big": "large", "huge": "large", "massive": "large", "little": "small", "tiny": "small"}.get(str(size).lower(), str(size).lower())
    size = size if size in SIZE_MULT else "medium"
    ts = now() - timedelta(minutes=float(minutes_ago or 0))
    with _lock, _conn() as c:
        c.execute("INSERT INTO intake(ts,kind,size,description) VALUES(?,?,?,?)", (_iso(ts), kind, size, description or ""))
    peak, _, _ = TRIGGERS[kind]
    return {"logged": "intake", "kind": kind, "size": size, "description": description, "time": fmt(ts),
            "expected_reflex_at": fmt(ts + timedelta(minutes=peak))}


def schedule_departure(leave_in_minutes=0, hours=2.0, leave_at=None):
    if leave_at:
        hh, mm = [int(x) for x in str(leave_at).split(":")[:2]]
        t = now().replace(hour=hh, minute=mm, second=0, microsecond=0)
        if t < now() - timedelta(minutes=5):
            t += timedelta(days=1)
    else:
        t = now() + timedelta(minutes=float(leave_in_minutes or 0))
    with _lock, _conn() as c:
        c.execute("INSERT INTO departures(leave_at,hours,warned) VALUES(?,?,0)", (_iso(t), float(hours or 2)))
    res = check_departure(hours=float(hours or 2), leave_in_minutes=max(0, (t - now()).total_seconds() / 60))
    res["scheduled_for"] = fmt(t)
    res["note"] = "Mission Control will push a pre-departure briefing ~45 min before launch."
    return res


def add_chat(role, content):
    with _lock, _conn() as c:
        c.execute("INSERT INTO chat(ts,role,content) VALUES(?,?,?)", (_iso(now()), role, content))


def recent_chat(n=10):
    with _lock, _conn() as c:
        rows = c.execute("SELECT role,content FROM chat ORDER BY id DESC LIMIT ?", (n,)).fetchall()
    return [dict(r) for r in reversed(rows)]


def add_alert(kind, message):
    with _lock, _conn() as c:
        c.execute("INSERT INTO alerts(ts,kind,message) VALUES(?,?,?)", (_iso(now()), kind, message))


def recent_alerts(n=10):
    with _lock, _conn() as c:
        return [dict(r) for r in c.execute("SELECT ts,kind,message FROM alerts ORDER BY id DESC LIMIT ?", (n,))]


def kv_get(k, d=None):
    with _lock, _conn() as c:
        r = c.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
    return json.loads(r["v"]) if r else d


def kv_set(k, v):
    with _lock, _conn() as c:
        c.execute("INSERT OR REPLACE INTO kv(k,v) VALUES(?,?)", (k, json.dumps(v)))


# ---------------- reads ----------------
def drops(days=60):
    since = _iso(now() - timedelta(days=days))
    with _lock, _conn() as c:
        rows = c.execute("SELECT * FROM drops WHERE ts>=? ORDER BY ts", (since,)).fetchall()
    return [{"id": r["id"], "ts": _parse(r["ts"]), "bristol": r["bristol"], "notes": r["notes"]} for r in rows]


def intakes(hours=24):
    since = _iso(now() - timedelta(hours=hours))
    with _lock, _conn() as c:
        rows = c.execute("SELECT * FROM intake WHERE ts>=? ORDER BY ts", (since,)).fetchall()
    return [{"id": r["id"], "ts": _parse(r["ts"]), "kind": r["kind"], "size": r["size"], "description": r["description"]} for r in rows]


def pending_departures():
    with _lock, _conn() as c:
        rows = c.execute("SELECT * FROM departures WHERE warned=0").fetchall()
    return [{"id": r["id"], "leave_at": _parse(r["leave_at"]), "hours": r["hours"]} for r in rows]


def mark_departure_warned(i):
    with _lock, _conn() as c:
        c.execute("UPDATE departures SET warned=1 WHERE id=?", (i,))


def history(days=7):
    d = drops(days)
    i = intakes(days * 24)
    return {
        "drops": [{"iso": x["ts"].isoformat(), "time": x["ts"].strftime("%a %-d %b %-I:%M %p"), "bristol": x["bristol"],
                   "type": BRISTOL[x["bristol"]][0], "notes": x["notes"]} for x in d][-30:],
        "intake": [{"iso": x["ts"].isoformat(), "time": x["ts"].strftime("%a %-I:%M %p"), "kind": x["kind"], "size": x["size"],
                    "what": x["description"]} for x in i][-30:],
        "total_drops": len(d),
    }


# ---------------- forecast engine ----------------
def _gauss(x, mu, sd):
    return math.exp(-0.5 * ((x - mu) / sd) ** 2) / (sd * math.sqrt(2 * math.pi))


def _norm_cdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def _model():
    d = drops(30)
    times = [x["ts"] for x in d]
    intervals = [(b - a).total_seconds() / 3600 for a, b in zip(times, times[1:])]
    intervals = [x for x in intervals if 0.5 < x < 72]
    if len(intervals) >= 3:
        mu = sum(intervals) / len(intervals)
        sd = max(2.0, math.sqrt(sum((x - mu) ** 2 for x in intervals) / len(intervals)))
    else:
        mu, sd = 20.0, 7.0  # population-ish prior: about once a day
    # circular time-of-day density (hourly bins, smoothed), blended with uniform prior
    hist = [0.0] * 24
    for t in times:
        h = t.hour + t.minute / 60
        for b in range(24):
            dist = min(abs(b + 0.5 - h), 24 - abs(b + 0.5 - h))
            hist[b] += math.exp(-0.5 * (dist / 1.3) ** 2)
    # user's own "I usually go in the ..." answers act as soft pseudo-observations
    for slot in kv_get("usual_times", []) or []:
        c = USUAL_SLOTS.get(slot)
        if c is None: continue
        for b in range(24):
            dist = min(abs(b + 0.5 - c), 24 - abs(b + 0.5 - c))
            hist[b] += 2.0 * math.exp(-0.5 * (dist / 2.0) ** 2)
    tot = sum(hist)
    w = min(0.75, (len(times) + 4 * bool(kv_get("usual_times"))) / 20)  # trust the pattern more as data grows
    tod = [(1 - w) * 0.6 + w * (24 * hist[b] / tot if tot else 1) for b in range(24)]
    return d, mu, sd, tod


def _hazard(t, last, mu, sd, tod, ints):
    """Landfall hazard (events/hour) at time t."""
    if last:
        e = (t - last).total_seconds() / 3600
        f = _gauss(e, mu, sd)
        S = max(1e-4, 1 - _norm_cdf((e - mu) / sd))
        base = min(f / S, 0.45)  # overdue colons get nervous, but not infinitely
    else:
        base = 1 / mu
    base *= tod[t.hour]
    trig = 0.0
    for x in ints:
        peak, spread, strength = TRIGGERS[x["kind"]]
        m = (t - x["ts"]).total_seconds() / 60
        if m > 0:
            spent = 0.2 if (last and x["ts"] <= last) else 1.0  # trigger already "cashed in" by a drop
            trig += spent * strength * SIZE_MULT.get(x["size"], 1) * _gauss(m, peak, spread) * 60
    if last and (t - last).total_seconds() < 45 * 60:  # refractory period
        base *= 0.15; trig *= 0.15
    return base + trig


def stage():
    """new = nothing logged; learning = < READY_LOGS drops; ready = enough of the user's own data."""
    d = drops(60)
    n = len(d)
    last = d[-1]["ts"] if d else None
    st = "new" if n == 0 else ("learning" if n < READY_LOGS else "ready")
    return {"stage": st, "logs": n, "needed": READY_LOGS, "onboarded": bool(kv_get("onboarded")),
            "last": fmt(last) if last else None,
            "hours_since_last": round((now() - last).total_seconds() / 3600, 1) if last else None,
            "usual_times": kv_get("usual_times", [])}


def today_summary():
    """Compact facts for the brain: only what the user actually logged."""
    st = stage()
    ints = intakes(12)
    return {"stage": st["stage"], "drops_logged_total": st["logs"], "drops_needed_for_full_forecast": st["needed"],
            "last_drop": st["last"], "hours_since_last_drop": st["hours_since_last"],
            "usual_times": st["usual_times"],
            "intake_last_12h": [{"what": x["description"] or x["kind"], "kind": x["kind"], "size": x["size"], "at": fmt(x["ts"])} for x in ints],
            "recent_bristol": [x["bristol"] for x in drops(7)][-5:]}


def onboard(last_choice=None, usual_times=None):
    t = now()
    mins = None
    if last_choice == "just_now": mins = 0
    elif last_choice == "few_hours": mins = 120
    elif last_choice == "this_morning":
        m = t.replace(hour=8, minute=0, second=0, microsecond=0)
        mins = max(60, (t - m).total_seconds() / 60) if t.hour >= 9 else 60
    elif last_choice == "yesterday":
        y = (t - timedelta(days=1)).replace(hour=18, minute=0, second=0, microsecond=0)
        mins = (t - y).total_seconds() / 60
    res = {}
    if mins is not None:
        res = log_drop(4, "first-run estimate", mins)
    if usual_times is not None:
        kv_set("usual_times", [u for u in usual_times if u in USUAL_SLOTS])
    kv_set("onboarded", True)
    return {"logged": res, "stage": stage()}


def reset_all():
    with _lock, _conn() as c:
        for t in ("drops", "intake", "departures", "chat", "alerts", "kv"):
            c.execute(f"DELETE FROM {t}")
    return {"reset": True}


def forecast(horizon_hours=24, step_min=5):
    d, mu, sd, tod = _model()
    t0 = now()
    last = d[-1]["ts"] if d else None
    ints = intakes(18)
    steps = int(horizon_hours * 60 / step_min)
    surv, curve, cum = 1.0, [], []
    dt_h = step_min / 60
    for i in range(1, steps + 1):
        t = t0 + timedelta(minutes=i * step_min)
        h = _hazard(t, last, mu, sd, tod, ints)
        p_step = 1 - math.exp(-h * dt_h)
        curve.append((t, surv * p_step))
        surv *= (1 - p_step)
        cum.append((t, 1 - surv))

    def p_within(hours):
        idx = min(len(cum), int(hours * 60 / step_min)) - 1
        return cum[idx][1] if idx >= 0 else 0.0

    peak_t, peak_p = max(curve, key=lambda x: x[1])
    median = next((t for t, c in cum if c >= 0.5), None)
    lo = next((t for t, c in cum if c >= 0.2), None)
    hi = next((t for t, c in cum if c >= 0.8), None)
    hourly = []
    for hidx in range(min(12, horizon_hours)):
        seg = curve[hidx * 12:(hidx + 1) * 12]
        hourly.append({"hour": seg[0][0].strftime("%-I %p"), "p": round(sum(p for _, p in seg), 3)})
    active = []
    for x in ints:
        peak, spread, _ = TRIGGERS[x["kind"]]
        pk = x["ts"] + timedelta(minutes=peak)
        if pk + timedelta(minutes=2 * spread) > t0:
            active.append({"kind": x["kind"], "what": x["description"], "logged": fmt(x["ts"]), "reflex_peak": fmt(pk)})
    since = (t0 - last).total_seconds() / 3600 if last else None
    p1 = p_within(1)
    return {
        "now": fmt(t0),
        "landfall_most_likely": fmt(peak_t),
        "median_eta": fmt(median) if median else "beyond 24h (concerning)",
        "window_80pct": f"{fmt(lo) if lo else '?'} - {fmt(hi) if hi else 'tomorrow-ish'}",
        "p_next_1h": round(p1, 3), "p_next_3h": round(p_within(3), 3),
        "p_next_6h": round(p_within(6), 3), "p_next_24h": round(p_within(24), 3),
        "hours_since_last": round(since, 1) if since is not None else None,
        "last_bristol": d[-1]["bristol"] if d else None,
        "expected_bristol": _expected_bristol(d, ints),
        "avg_interval_h": round(mu, 1), "interval_sd_h": round(sd, 1), "drops_logged_30d": len(d),
        "active_triggers": active,
        "threat_level": threat(p1),
        "based_on_logs": len(d),
        "confidence": "high" if len(d) >= 3 * READY_LOGS else ("medium" if len(d) >= READY_LOGS else "low (still learning, few logs)"),
        "hourly": hourly,
    }


def _expected_bristol(d, ints):
    recent = [x["bristol"] for x in d[-5:]] or [4]
    b = sum(recent) / len(recent)
    if any(x["kind"] == "spicy" for x in ints): b += 1.2
    if any(x["kind"] == "coffee" for x in ints): b += 0.4
    if not any(x["kind"] == "water" for x in ints): b -= 0.3
    return max(1, min(7, round(b)))


def threat(p):
    if p >= 0.70: return {"defcon": 1, "label": "DEFCON 1 - LANDFALL IMMINENT", "color": "#ff2d2d"}
    if p >= 0.45: return {"defcon": 2, "label": "DEFCON 2 - BROWN ALERT", "color": "#ff7a00"}
    if p >= 0.25: return {"defcon": 3, "label": "DEFCON 3 - RUMBLINGS DETECTED", "color": "#ffc400"}
    if p >= 0.10: return {"defcon": 4, "label": "DEFCON 4 - PARTLY CLOUDY", "color": "#7ac943"}
    return {"defcon": 5, "label": "DEFCON 5 - ALL CLEAR", "color": "#2ecc71"}


def check_departure(hours=2.0, leave_in_minutes=0):
    f = forecast(horizon_hours=max(24, int(hours + leave_in_minutes / 60 + 2)))
    # recompute probability inside the trip window [leave, leave+hours]
    fc = forecast_cum(max(24, int(hours + leave_in_minutes / 60 + 2)))
    def cum_at(mins):
        idx = min(len(fc), int(mins / 5)) - 1
        return fc[idx] if idx >= 0 else 0.0
    before = cum_at(leave_in_minutes)
    during = cum_at(leave_in_minutes + hours * 60) - before
    p_trip = during / max(1e-6, 1 - before)  # conditional: you haven't gone before leaving
    t = threat(p_trip)
    if p_trip >= 0.45:
        verdict = "GO NOW. Do not pass Go. Do not collect your keys. Toilet first."
    elif p_trip >= 0.25:
        verdict = "Strongly advise a precautionary sit. Plant the seed, see what grows."
    elif p_trip >= 0.10:
        verdict = "Probably safe. Know where the nearest clean toilet is. Just in case."
    else:
        verdict = "Safe to leave. Your colon has signed the non-aggression pact."
    if leave_in_minutes > 60 and p_trip >= 0.25:
        verdict = "Mandatory pre-launch sit before you leave. Mission Control will remind you."
    return {"confidence": f["confidence"], "based_on_logs": f["based_on_logs"],
            "trip_hours": hours, "leave_in_minutes": round(leave_in_minutes),
            "p_landfall_during_trip": round(p_trip, 3), "threat_level": t, "verdict": verdict,
            "landfall_most_likely": f["landfall_most_likely"], "active_triggers": f["active_triggers"]}


def forecast_cum(horizon_hours):
    # small helper: cumulative curve only
    d, mu, sd, tod = _model()
    return [c for c in _cum_curve(d, mu, sd, tod, horizon_hours)]


def _cum_curve(d, mu, sd, tod, horizon_hours, step_min=5):
    t0 = now(); last = d[-1]["ts"] if d else None; ints = intakes(18)
    surv, out, dt_h = 1.0, [], step_min / 60
    for i in range(1, int(horizon_hours * 60 / step_min) + 1):
        t = t0 + timedelta(minutes=i * step_min)
        h = _hazard(t, last, mu, sd, tod, ints)
        surv *= math.exp(-h * dt_h)
        out.append(1 - surv)
    return out


# ---------------- achievements ----------------
ACHIEVEMENTS = {
    "first_blood": ("First Contact", "Logged your first drop. Houston, we have a log."),
    "iron_colon": ("Iron Colon", "7-day streak with at least one drop per day."),
    "clockwork": ("Swiss Clockwork", "5+ drops with time-of-day spread under 1 hour."),
    "golden_snake": ("Golden Snake Charmer", "Three Bristol 4s in a row. Perfection."),
    "coffee_rocket": ("Coffee Rocket", "Dropped within 45 min of coffee. Caffeine-assisted launch."),
    "night_shift": ("Night Shift", "A drop between midnight and 4 AM. The owls salute you."),
    "early_bird": ("Early Bird Gets the Turd", "A drop before 6 AM."),
    "double_tap": ("Double Tap", "Two drops within 2 hours. The sequel nobody asked for."),
    "ring_of_fire": ("Ring of Fire", "Logged spicy food, then a Bristol 6+ within 12 hours."),
}


def achievements():
    d = drops(60)
    got = set()
    if d: got.add("first_blood")
    days = {x["ts"].date() for x in d}
    today = now().date()
    if all((today - timedelta(days=k)) in days for k in range(7)) or \
       all((today - timedelta(days=k)) in days for k in range(1, 8)):
        got.add("iron_colon")
    if len(d) >= 5:
        hs = [x["ts"].hour + x["ts"].minute / 60 for x in d[-5:]]
        m = sum(hs) / 5
        if math.sqrt(sum((h - m) ** 2 for h in hs) / 5) < 1.0: got.add("clockwork")
    for a, b, c in zip(d, d[1:], d[2:]):
        if a["bristol"] == b["bristol"] == c["bristol"] == 4: got.add("golden_snake")
    for a, b in zip(d, d[1:]):
        if (b["ts"] - a["ts"]).total_seconds() < 7200: got.add("double_tap")
    for x in d:
        if 0 <= x["ts"].hour < 4: got.add("night_shift")
        if x["ts"].hour < 6: got.add("early_bird")
    ints = intakes(24 * 60)
    for x in d:
        for i in ints:
            dm = (x["ts"] - i["ts"]).total_seconds() / 60
            if i["kind"] == "coffee" and 0 < dm <= 45: got.add("coffee_rocket")
            if i["kind"] == "spicy" and 0 < dm <= 720 and x["bristol"] >= 6: got.add("ring_of_fire")
    streak = 0
    k = 0 if today in days else 1
    while (today - timedelta(days=k)) in days:
        streak += 1; k += 1
    return {"unlocked": [{"id": a, "name": ACHIEVEMENTS[a][0], "desc": ACHIEVEMENTS[a][1]} for a in ACHIEVEMENTS if a in got],
            "locked": [{"id": a, "name": ACHIEVEMENTS[a][0], "desc": ACHIEVEMENTS[a][1]} for a in ACHIEVEMENTS if a not in got],
            "current_daily_streak": streak}


def check_new_achievements():
    have = set(kv_get("achievements", []))
    cur = {a["id"] for a in achievements()["unlocked"]}
    new = cur - have
    kv_set("achievements", sorted(cur))
    return [ACHIEVEMENTS[a][0] for a in new]


# ---------------- demo seed ----------------
def seed_demo(days=14):
    random.seed(42)
    cutoff = now() - timedelta(minutes=20)
    def ins(c, sql, args):
        if _parse(args[0]) <= cutoff:
            c.execute(sql, args)
    with _lock, _conn() as c:
        for t in ("drops", "intake", "departures", "chat", "alerts", "kv"):
            c.execute(f"DELETE FROM {t}")
        base = now().replace(second=0, microsecond=0)
        for k in range(days, -1, -1):
            day = (base - timedelta(days=k)).replace(hour=0, minute=0)
            coffee = day + timedelta(hours=7, minutes=random.randint(10, 40))
            ins(c, "INSERT INTO intake(ts,kind,size,description) VALUES(?,?,?,?)", (_iso(coffee), "coffee", "medium", "coffee"))
            ins(c, "INSERT INTO intake(ts,kind,size,description) VALUES(?,?,?,?)", (_iso(day + timedelta(hours=8)), "meal", "medium", random.choice(["breakfast"])))
            ins(c, "INSERT INTO drops(ts,bristol,notes) VALUES(?,?,?)", (_iso(coffee + timedelta(minutes=random.randint(22, 48))), random.choice([3, 4, 4, 4, 5]), ""))
            lunch = day + timedelta(hours=13, minutes=random.randint(0, 50))
            spicy = random.random() < 0.3
            ins(c, "INSERT INTO intake(ts,kind,size,description) VALUES(?,?,?,?)", (_iso(lunch), "spicy" if spicy else "meal", "large", "spicy lunch" if spicy else "lunch"))
            if random.random() < 0.55 or spicy:
                ins(c, "INSERT INTO drops(ts,bristol,notes) VALUES(?,?,?)", (_iso(lunch + timedelta(hours=random.uniform(5, 8))), 6 if spicy else random.choice([4, 5]), "" if spicy else ""))
            ins(c, "INSERT INTO intake(ts,kind,size,description) VALUES(?,?,?,?)", (_iso(day + timedelta(hours=15)), "water", "large", "water"))
    kv_set("achievements", [a["id"] for a in achievements()["unlocked"]])
    return {"seeded_days": days, "drops": len(drops(60))}
