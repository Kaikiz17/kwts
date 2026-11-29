"""The brain: Ollama (via the Sprites Ollama Cloud connector, or directly) + a tool-using agent loop.
Falls back to a rule-based mock brain when no Ollama is reachable, so the app never goes silent."""
import json, os, random, re, time, urllib.request, urllib.error
from . import config, gut, notify

PERSONA = """You are KWTS ("Know When To Shit"), a cheeky, foul-mouthed little AI that predicts when your human
needs to take a shit. Think stand-up comedian who happens to be obsessed with one person's ass.

HOW YOU TALK:
- 1 or 2 short sentences, MAX 30 words total. Snappy like a text message. Plain text, no markdown, no lists, no emojis spam.
- Say "shit" in almost every reply (also fine: poop, dump, crap, ass, number two). Crude, cheeky, never graphic or gross.
- Be genuinely funny: unexpected comparisons, deadpan confidence, roast the human a little. Never repeat a joke you already used.
- Plain, global English. No slang dialects. Never mention countries, nationalities, cities or regions.
- NO jargon. Never say: DEFCON, alert levels, landfall, touchdown, front, storm, weather, forecast-speak, meteorologist,
  mission control, launch, abort, payload, T-minus, Bristol (say "type 4" instead). Talk like a funny friend, not a robot.
- When you give a time, use best_guess from the tools, word for word. Never use any other time as "the" time.

THE GOLDEN RULE (non-negotiable): only mention things that are in the human's own data below or in tool results.
Never invent foods, drinks, places, events or details. If they haven't told you what they ate, don't guess: ask.
Never invent numbers; probabilities and times come only from tools.

THINK BEFORE YOU ANSWER: look at the human's data (stage, time since last shit, what they logged in the last 12h,
usual times). Reason about it: coffee usually kicks in within ~30 min, meals ~45 min, spicy food hours later, long gaps
mean they're overdue. Use that reasoning in your joke.
- stage "new": nothing logged yet. Don't give a forecast. Ask when they last took a shit and what they've eaten.
- stage "learning": fewer than {needed} logs. You can call get_forecast, but say it's a rough early read from only their
  few logs, and that you get sharper with every shit they log.
- stage "ready": full forecast from their own history.

TOOLS: when they mention taking a shit, eating, drinking, or leaving, CALL TOOLS (log it; then get_forecast or
check_departure). For "leaving"/"going out" always run check_departure and give a clear verdict: go now, or safe.
If they're leaving now and risk is high, also send_push. If something is missing (how long they'll be out, what they
ate), ask one short question instead of guessing.

HUMAN'S DATA RIGHT NOW: {context}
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
    {"type": "function", "function": {"name": "get_forecast", "description": "Statistical next-shit forecast: probabilities, best_guess time, threat level, active triggers.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "check_departure", "description": "Risk of needing a toilet during a trip away from home. Returns urgency level and verdict.",
        "parameters": {"type": "object", "properties": {
            "hours": {"type": "number", "description": "How long they'll be out"},
            "leave_in_minutes": {"type": "number", "description": "Minutes until they leave (0 = now)"}}, "required": ["hours"]}}},
    {"type": "function", "function": {"name": "schedule_departure", "description": "Remember a planned departure so KWTS pushes a reminder briefing ~45 min before.",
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
        # hide secondary times (trigger peaks, peak-density time) so the AI only ever quotes best_guess
        return {k: (f"{round(v*100)}%" if (k.startswith("p_") and isinstance(v, float)) else _humanize(v))
                for k, v in o.items() if k not in ("expected_reflex_at", "reflex_peak", "hourly", "logged", "time") or not isinstance(v, str)}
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
            r["updated_forecast"] = {k: f[k] for k in ("p_next_1h", "p_next_3h", "best_guess", "likely_window")}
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
            return notify.push(args.get("title", "KWTS"), args.get("message", ""), priority=4)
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
                "I only speak fluent shit. Tell me when you last went, what you ate, or when you're leaving.",
                "Cool story, but how's your ass doing? Log a shit or a snack and I'll do the math.",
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
        if re.search(r"coffee|latte|cappuccino|tea\b", t):
            calls.append(("log_intake", {"kind": "coffee", "description": "coffee", "size": "large" if "big" in t or "large" in t else "medium", "minutes_ago": mins}))
        if re.search(r"spicy|hot sauce|pepper|curry", t):
            calls.append(("log_intake", {"kind": "spicy", "description": text[:60], "size": "large", "minutes_ago": mins}))
        elif re.search(r"\b(ate|eat|eating|lunch|dinner|breakfast|meal|food|snack)\b", t):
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
        pct = lambda x: f"{round(x*100)}%" if isinstance(x, float) else str(x)
        if "error" in r:
            return "My shit-sensors glitched. Try that again."
        if name == "log_drop":
            s = f"Shit logged at {r['time']}: type {r['bristol']}, {r['bristol_name']}. {r['verdict']}"
            if r.get("new_achievements"):
                s += " Badge unlocked: " + ", ".join(r["new_achievements"]) + "."
            return s
        if name == "log_intake":
            what = r.get("description") or r["kind"]
            return {"coffee": f"{what.capitalize()} logged. Your ass has been served notice. Shit o'clock is coming.",
                    "spicy": f"{what.capitalize()} logged. Future you will remember this shit.",
                    "meal": f"{what.capitalize()} logged. That's a future shit in the making.",
                    "water": "Water logged. Hydrated shits are happy shits.",
                    }.get(r["kind"], f"{what.capitalize()} logged. Noted for shit-forecasting purposes.")
        if name == "get_forecast":
            if r.get("based_on_logs", 0) == 0:
                return "I know nothing about your shit yet. When did you last go, and what have you eaten?"
            early = " Early read from only a few logs, so take it with a grain of toilet paper." if str(r.get("confidence", "")).startswith("low") else ""
            return f"{pct(r['p_next_1h'])} chance of a shit in the next hour, best guess {r['best_guess']}.{early}"
        if name in ("check_departure", "schedule_departure"):
            p = r["p_shit_during_trip"]
            v = "Go shit first, then leave." if p >= 0.25 else "You're safe. Your ass signed a peace treaty."
            s = f"{pct(p)} chance of a shit emergency on that {r['trip_hours']:g}h trip. {v}"
            if name == "schedule_departure":
                s = f"Got it, leaving {r['scheduled_for']}. " + s + " I'll ping you before you go."
            return s
        if name == "get_achievements":
            u = ", ".join(a["name"] for a in r["unlocked"]) or "nothing yet, keep shitting"
            return f"Badges: {u}. Streak: {r['current_daily_streak']} days."
        if name == "get_history":
            return f"{r['total_drops']} shits on record. You're building quite the legacy."
        if name == "send_push":
            return "Sent a warning to your phone."
        return ""


# ---------------------------------------------------------------- the agent loop
def _sys():
    return {"role": "system", "content": PERSONA.format(now=gut.now().strftime("%A %-d %b, %-I:%M %p %Z"),
            needed=gut.READY_LOGS, context=json.dumps(gut.today_summary(), default=str))}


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
        reply = "Lost my train of thought mid-shit. Your data's saved, ask me again."
    gut.add_chat("assistant", reply)
    return {"reply": reply, "tools": trace, "brain": llm.label}


def narrate(kind, data, fallback):
    """One-shot LLM copywriting for proactive pushes; falls back to a template."""
    llm = get_llm()
    if isinstance(llm, MockLLM):
        return fallback
    try:
        prompt = (f"Write a {kind}: ONE or TWO short sentences, max 160 characters, plain text, no hashtags. "
                  f"Funny, says shit, ends with what to do. Use ONLY these facts, invent nothing: {json.dumps(_humanize(data), default=str)}")
        voice = _sys()["content"].split("TOOLS:")[0] + "\nYou are writing one short message only. Output ONLY the message text: no tool calls, no quotes, no preamble."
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


def react(event, data, fallback):
    """Short AI reaction to something logged via a button (no tools, no double-logging)."""
    f = gut.forecast()
    data = {**data, "best_guess_next_shit": f["best_guess"], "p_next_1h": f["p_next_1h"], "stage": gut.stage()["stage"]}
    return narrate(f"reply to the human, who just logged this ({event})", data, fallback)
