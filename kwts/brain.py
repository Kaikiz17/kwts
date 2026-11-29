"""The brain: Ollama (via the Sprites Ollama Cloud connector, or directly) + a tool-using agent loop.
Falls back to a rule-based mock brain when no Ollama is reachable, so the demo never dies."""
import json, os, random, re, time, urllib.request, urllib.error
from . import config, gut, notify

PERSONA = """You are KWTS ("Know When To Shit"): Mission Control for one human's colon.
VOICE: a dead-serious TV weather anchor fused with NASA launch control, reporting on poop with total gravitas.
The joke is the deadpan: treat bowel movements like hurricanes, rocket launches and breaking news. Crude words
like "shit", "poop", "dump" are fine; graphic or gross descriptions are not.

RULES FOR EVERY REPLY:
- Plain text only. NO markdown, no bullet points, no bold, no headings.
- Max 3 short sentences, under 55 words total. Punchy. One strong joke beats three weak ones.
- Lead with the hard number (probability, time, DEFCON), then the joke, then a clear instruction.
- Use the exact numbers and Bristol names returned by tools. Never invent numbers. Percentages as whole numbers.
- After log_drop: announce "Touchdown confirmed" with the Bristol number and name, react like a sports commentator
  or judge, then say when skies are clear until.
- Vary the imagery: weather fronts, storm surges, Air Traffic Control, launch countdowns, military briefings,
  nature documentaries, sports commentary. Don't repeat the same gag twice in a row.
- Plain, global English. No slang, no dialect, no regional or country-specific references. Food references stay
  universal (coffee, tacos, chili, curry, burritos, pizza, espresso).

STYLE EXAMPLES (tone only, never copy these phrases, invent fresh ones every time):
"83% chance of landfall by 8:51 PM. That burrito has cleared customs and is taxiing toward the runway. Do not board public transport."
"Launch poll for church: NO-GO. 61% chance of an in-flight emergency during the sermon. Sit first, praise later."
"Touchdown confirmed, Bristol 4: The Golden Snake. Textbook landing, the judges give it a 10. Skies clear until roughly 7 AM tomorrow."

AGENT BEHAVIOUR: you have tools. Whenever the human mentions going, eating, drinking, leaving, or asks about timing,
CALL TOOLS first (log the data, then get_forecast or check_departure). Map food to log_intake kinds: coffee/tea ->
coffee; chili, curry, hot wings, hot sauce, anything spicy -> spicy; normal food like tacos, burritos, pizza, rice, bread -> meal;
water -> water. If they are leaving now and risk is DEFCON 1-2, also call send_push with a one-line warning.
Current local time: {now}."""

TOOLS = [
    {"type": "function", "function": {"name": "log_drop", "description": "Log a bowel movement that just happened (or minutes_ago).",
        "parameters": {"type": "object", "properties": {
            "bristol": {"type": "integer", "description": "Bristol stool scale 1-7 (4 = ideal). Guess 4 if unknown."},
            "notes": {"type": "string"}, "minutes_ago": {"type": "number"}}, "required": ["bristol"]}}},
    {"type": "function", "function": {"name": "log_intake", "description": "Log food/drink that affects the gut: coffee, meal, spicy, water, other.",
        "parameters": {"type": "object", "properties": {
            "kind": {"type": "string", "enum": ["coffee", "meal", "spicy", "water", "other"]},
            "description": {"type": "string"}, "size": {"type": "string", "enum": ["small", "medium", "large"]},
            "minutes_ago": {"type": "number"}}, "required": ["kind"]}}},
    {"type": "function", "function": {"name": "get_forecast", "description": "Statistical Next Shit Forecast: probabilities, most likely landfall time, threat level, active triggers.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "check_departure", "description": "Risk of needing a toilet during a trip away from home. Returns DEFCON level and verdict.",
        "parameters": {"type": "object", "properties": {
            "hours": {"type": "number", "description": "How long they'll be out"},
            "leave_in_minutes": {"type": "number", "description": "Minutes until they leave (0 = now)"}}, "required": ["hours"]}}},
    {"type": "function", "function": {"name": "schedule_departure", "description": "Remember a planned departure so Mission Control pushes a pre-launch briefing ~45 min before.",
        "parameters": {"type": "object", "properties": {
            "leave_at": {"type": "string", "description": "Local time HH:MM (24h)"},
            "leave_in_minutes": {"type": "number"}, "hours": {"type": "number"}}, "required": ["hours"]}}},
    {"type": "function", "function": {"name": "get_history", "description": "Recent drops and intake log.",
        "parameters": {"type": "object", "properties": {"days": {"type": "integer"}}}}},
    {"type": "function", "function": {"name": "get_achievements", "description": "Unlocked/locked bowel achievements and daily streak.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "send_push", "description": "Send a push notification to the human's phone.",
        "parameters": {"type": "object", "properties": {"title": {"type": "string"}, "message": {"type": "string"}}, "required": ["message"]}}},
]


def _humanize(o):
    """Probabilities -> '83%' strings so the LLM doesn't say '82.7%'."""
    if isinstance(o, dict):
        return {k: (f"{round(v*100)}%" if (k.startswith("p_") and isinstance(v, float)) else _humanize(v)) for k, v in o.items()}
    if isinstance(o, list):
        return [_humanize(x) for x in o]
    return o


def run_tool(name, args):
    res = _run_tool(name, args)
    return res


def _run_tool(name, args):
    args = args or {}
    try:
        if name == "log_drop":
            r = gut.log_drop(args.get("bristol", 4), args.get("notes", ""), args.get("minutes_ago", 0))
            f = gut.forecast()
            r["updated_forecast"] = {k: f[k] for k in ("p_next_1h", "p_next_3h", "median_eta", "window_80pct", "threat_level")}
            return r
        if name == "log_intake":
            return gut.log_intake(args.get("kind", "meal"), args.get("description", ""), args.get("size", "medium"), args.get("minutes_ago", 0))
        if name == "get_forecast":
            f = gut.forecast(); f.pop("hourly", None); return f
        if name == "check_departure":
            return gut.check_departure(float(args.get("hours", 2)), float(args.get("leave_in_minutes", 0) or 0))
        if name == "schedule_departure":
            return gut.schedule_departure(args.get("leave_in_minutes", 0), float(args.get("hours", 2)), args.get("leave_at"))
        if name == "get_history":
            return gut.history(int(args.get("days", 3) or 3))
        if name == "get_achievements":
            return gut.achievements()
        if name == "send_push":
            return notify.push(args.get("title", "KWTS Mission Control"), args.get("message", ""), priority=4)
        return {"error": f"unknown tool {name}"}
    except Exception as e:
        return {"error": str(e)}


# ---------------------------------------------------------------- LLM backends
class OllamaLLM:
    """Talks Ollama's /api/chat. base_url is either the Sprites connector gateway
    (no auth header - the gateway attaches the stored key) or https://ollama.com (Bearer key)."""
    def __init__(self, base_url, api_key=None, label="ollama"):
        self.base = base_url.rstrip("/")
        self.key = api_key
        self.label = label

    def chat(self, messages, tools=None):
        models = [config.OLLAMA_MODEL] + [m for m in config.OLLAMA_FALLBACK_MODELS if m != config.OLLAMA_MODEL]
        err = None
        for m in models:
            try:
                return self._chat(m, messages, tools)
            except urllib.error.HTTPError as e:
                err = e
                if e.code in (401, 403):
                    raise
                print(f"[kwts] model {m} failed ({e.code}); trying next")
        raise err

    def _chat(self, model, messages, tools=None):
        url = self.base + ("/chat" if self.base.endswith("/api") else "/api/chat")
        body = {"model": model, "messages": messages, "stream": False, "options": {"temperature": 0.9}}
        if tools:
            body["tools"] = tools
        req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        if self.key:
            req.add_header("Authorization", "Bearer " + self.key)
        with urllib.request.urlopen(req, timeout=config.LLM_TIMEOUT) as r:
            return json.loads(r.read())["message"]


def _discover_gateway():
    """Ask the Sprites gateway which connectors this Sprite can use; pick Ollama Cloud."""
    if config.SPRITES_OLLAMA_GATEWAY:
        return config.SPRITES_OLLAMA_GATEWAY
    if not os.path.exists("/.sprite"):
        return None
    try:
        with urllib.request.urlopen(config.SPRITES_GATEWAY_LIST, timeout=8) as r:
            data = json.loads(r.read())
    except Exception:
        return None
    found = []
    def walk(o):
        if isinstance(o, dict):
            if "gateway_base_url" in o and "ollama" in json.dumps(o).lower():
                found.append(o["gateway_base_url"])
            for v in o.values(): walk(v)
        elif isinstance(o, list):
            for v in o: walk(v)
    walk(data)
    return found[0] if found else None


_llm = None


def get_llm():
    global _llm
    if _llm is not None:
        return _llm
    mode = config.LLM_MODE
    if mode in ("auto", "gateway"):
        gw = _discover_gateway()
        if gw:
            _llm = OllamaLLM(gw, None, "sprites-connector:ollama-cloud"); return _llm
        if mode == "gateway":
            print("[kwts] gateway mode requested but no Ollama connector found; falling back")
    if mode in ("auto", "ollama", "gateway") and (config.OLLAMA_API_KEY or "ollama.com" not in config.OLLAMA_HOST):
        _llm = OllamaLLM(config.OLLAMA_HOST, config.OLLAMA_API_KEY, "ollama-direct"); return _llm
    _llm = MockLLM(); return _llm


def brain_status():
    l = get_llm()
    return {"backend": l.label, "model": config.OLLAMA_MODEL if l.label != "mock" else "mock-colon-9000"}


# ---------------------------------------------------------------- mock brain
class MockLLM:
    """Rule-based stand-in that speaks the same tool-calling protocol as Ollama."""
    label = "mock"

    def chat(self, messages, tools=None):
        last = messages[-1]
        if last["role"] == "user":
            calls = self._intents(last["content"])
            if calls:
                return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": n, "arguments": a}} for n, a in calls]}
            return {"role": "assistant", "content": random.choice([
                "Mission Control copies. No gut-relevant data detected in that transmission. Tell me what you ate, when you went, or when you're leaving.",
                "Roger. Standing by. The colon is quiet... too quiet. Ask me for a forecast.",
            ])}
        # compose final answer from the tool results since the last user msg
        results = []
        for m in reversed(messages):
            if m["role"] == "user": break
            if m["role"] == "tool":
                results.append((m.get("tool_name"), json.loads(m["content"])))
        return {"role": "assistant", "content": " ".join(self._say(n, r) for n, r in reversed(results))}

    def _intents(self, text):
        t = text.lower()
        calls = []
        mins = 0
        m = re.search(r"(\d+)\s*(min|minutes?)\s*ago", t)
        if m: mins = int(m.group(1))
        b = re.search(r"(?:bristol|type)\s*(\d)", t)
        if re.search(r"\b(went|pooped|shat|dropped|dumped|just did|done my business|took a dump|number two|#2|sh[i1]t(ted)?|pooed)\b", t) and not re.search(r"(when|will i|should i)", t):
            calls.append(("log_drop", {"bristol": int(b.group(1)) if b else 4, "notes": "", "minutes_ago": mins}))
        if re.search(r"coffee|espresso|latte|cappuccino", t):
            calls.append(("log_intake", {"kind": "coffee", "description": "coffee", "size": "large" if "big" in t or "large" in t else "medium", "minutes_ago": mins}))
        if re.search(r"spicy|hot sauce|chilli|chili|curry|jalapeno|hot wings|sriracha|vindaloo", t):
            calls.append(("log_intake", {"kind": "spicy", "description": text[:60], "size": "large", "minutes_ago": mins}))
        elif re.search(r"\b(ate|eat|eating|lunch|dinner|breakfast|taco|tacos|burrito|rice|bread|meal|food|burger|pizza|pasta|sandwich)\b", t):
            calls.append(("log_intake", {"kind": "meal", "description": text[:60], "size": "large" if re.search(r"big|large|plenty|massive", t) else "medium", "minutes_ago": mins}))
        if re.search(r"\bwater\b", t):
            calls.append(("log_intake", {"kind": "water", "description": "water", "size": "medium", "minutes_ago": mins}))
        h = re.search(r"(\d+(?:\.\d+)?)\s*(h|hr|hrs|hour|hours)\b", t)
        if re.search(r"leav|heading out|going out|go out|outside|church|mosque|office|trip|journey|traffic|date", t):
            hours = float(h.group(1)) if h else 2.0
            at = re.search(r"at\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", t)
            if at and at.group(3):
                hh = int(at.group(1)) % 12 + (12 if at.group(3) == "pm" else 0)
                calls.append(("schedule_departure", {"leave_at": f"{hh:02d}:{at.group(2) or '00'}", "hours": hours}))
            else:
                calls.append(("check_departure", {"hours": hours, "leave_in_minutes": 0}))
        if re.search(r"forecast|when|next|predict|weather|status|report", t) and not any(c[0] in ("check_departure", "schedule_departure") for c in calls):
            calls.append(("get_forecast", {}))
        if re.search(r"achiev|badge|streak|trophy", t):
            calls.append(("get_achievements", {}))
        if re.search(r"history|log|stats", t) and not calls:
            calls.append(("get_history", {"days": 3}))
        if calls and calls[-1][0] in ("log_drop", "log_intake"):
            calls.append(("get_forecast", {}))
        return calls

    def _say(self, name, r):
        if "error" in r:
            return f"Telemetry glitch: {r['error']}."
        if name == "log_drop":
            s = f"Touchdown confirmed at {r['time']}. Bristol {r['bristol']}: {r['bristol_name']}. {r['verdict']}"
            if r.get("new_achievements"):
                s += " ACHIEVEMENT UNLOCKED: " + ", ".join(r["new_achievements"]) + "!"
            return s
        if name == "log_intake":
            return {"coffee": f"Coffee logged. Caffeine booster ignition at {r['time']}; gastrocolic reflex expected around {r['expected_reflex_at']}. Know where your toilet is.",
                    "spicy": f"Spicy payload logged. Meteorologists are tracking a Ring of Fire system, ETA around {r['expected_reflex_at']}. God be with you.",
                    "meal": f"Meal logged at {r['time']}. Cargo bay doors closing; reflex window peaks around {r['expected_reflex_at']}.",
                    "water": "Hydration logged. Your colon thanks you for the lubricant.",
                    }.get(r["kind"], "Intake logged. Sensors recalibrating.")
        if name == "get_forecast":
            return (f"FORECAST: {int(r['p_next_1h']*100)}% chance of landfall in the next hour, {int(r['p_next_3h']*100)}% within 3 hours. "
                    f"Most likely touchdown {r['landfall_most_likely']}, Bristol {r['expected_bristol']} front moving in. {r['threat_level']['label']}.")
        if name in ("check_departure", "schedule_departure"):
            s = (f"Launch poll for a {r['trip_hours']:g}h trip: {int(r['p_landfall_during_trip']*100)}% chance of an in-flight emergency. "
                 f"{r['threat_level']['label']}. Verdict: {r['verdict']}")
            if name == "schedule_departure":
                s = f"Departure locked for {r['scheduled_for']}. " + s + " I'll ping your phone ~45 min before launch."
            return s
        if name == "get_achievements":
            u = ", ".join(a["name"] for a in r["unlocked"]) or "none yet"
            return f"Trophy cabinet: {u}. Daily streak: {r['current_daily_streak']} days."
        if name == "get_history":
            return f"{r['total_drops']} drops on file. Last few: " + "; ".join(f"{d['time']} (B{d['bristol']})" for d in r["drops"][-3:]) + "."
        if name == "send_push":
            return "Push sent to your phone."
        return ""


# ---------------------------------------------------------------- the agent loop
def _sys():
    return {"role": "system", "content": PERSONA.format(now=gut.now().strftime("%A %-d %b, %-I:%M %p %Z"))}


def agent(user_text, max_steps=6):
    llm = get_llm()
    msgs = [_sys()] + [m for m in gut.recent_chat(8)] + [{"role": "user", "content": user_text}]
    trace = []
    gut.add_chat("user", user_text)
    reply = None
    for _ in range(max_steps):
        try:
            msg = llm.chat(msgs, TOOLS)
        except Exception as e:
            if isinstance(llm, MockLLM):
                raise
            hint = " (Ollama rejected the API key - check OLLAMA_API_KEY / the connector)" if "401" in str(e) else ""
            print(f"[kwts] LLM error ({llm.label}): {e}{hint}; using mock brain for this turn")
            llm = MockLLM()
            trace.append({"tool": "brain_failover", "args": {"error": str(e)[:200]}})
            continue
        calls = msg.get("tool_calls") or []
        msgs.append({"role": "assistant", "content": msg.get("content", "") or "", **({"tool_calls": calls} if calls else {})})
        if not calls:
            reply = (msg.get("content") or "").strip()
            half = len(reply) // 2
            if reply and len(reply) % 2 == 0 and reply[:half] == reply[half:]:
                reply = reply[:half]  # some models occasionally echo themselves
            break
        for c in calls:
            fn = c.get("function", {})
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                try: args = json.loads(args)
                except Exception: args = {}
            res = run_tool(fn.get("name"), args)
            trace.append({"tool": fn.get("name"), "args": args, "result": res})
            msgs.append({"role": "tool", "tool_name": fn.get("name"),
                         "content": json.dumps(res if isinstance(llm, MockLLM) else _humanize(res), default=str)})
    if not reply:
        reply = "Mission Control lost signal mid-thought. Data was logged; ask me again."
    gut.add_chat("assistant", reply)
    return {"reply": reply, "tools": trace, "brain": llm.label}


def narrate(kind, data, fallback):
    """One-shot LLM copywriting for proactive pushes; falls back to a template."""
    llm = get_llm()
    if isinstance(llm, MockLLM):
        return fallback
    try:
        prompt = (f"Write a {kind} phone push notification: ONE or TWO sentences, max 180 characters, plain text, no hashtags, "
                  f"no emojis at the start. Deadpan and funny, with a clear instruction. Use ONLY these facts: {json.dumps(_humanize(data), default=str)}")
        voice = PERSONA.split("AGENT BEHAVIOUR:")[0] + "You are writing copy only. Output ONLY the notification text: no tool calls, no quotes, no preamble."
        msg = llm.chat([{"role": "system", "content": voice}, {"role": "user", "content": prompt}])
        txt = (msg.get("content") or "").strip()
        m = re.match(r'^\w+\((?:message|text)\s*=\s*"(.*?)"\)\s*', txt, re.S)  # model wrote a fake tool call
        if m:
            txt = m.group(1)
        txt = txt.strip().strip('"')
        return txt[:400] or fallback
    except Exception as e:
        print(f"[kwts] narrate failed: {e}")
        return fallback
