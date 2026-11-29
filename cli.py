#!/usr/bin/env python3
"""KWTS command line. Talks to the local database directly (works on the Sprite via `sprite exec`).
  python3 cli.py forecast | went [bristol] | ate <what> | coffee | spicy <what> | water
                 leaving <hours> | chat "<message>" | tick | achievements | reset | push-test | ollama-check | serve"""
import json, sys
from kwts import gut, brain, scheduler, notify, server

def main(a):
    gut.init_db()
    cmd = a[0] if a else "forecast"
    rest = " ".join(a[1:])
    if cmd == "serve": return server.main()
    if cmd == "forecast":
        f = gut.forecast(); f.pop("hourly"); print(brain.MockLLM()._say("get_forecast", f)); print(json.dumps(f, indent=1, default=str))
    elif cmd == "went": print(brain.MockLLM()._say("log_drop", gut.log_drop(int(a[1]) if len(a) > 1 else 4)))
    elif cmd in ("ate", "coffee", "spicy", "water"):
        kind = {"ate": "meal"}.get(cmd, cmd); print(brain.MockLLM()._say("log_intake", gut.log_intake(kind, rest or cmd)))
    elif cmd == "leaving": print(brain.MockLLM()._say("check_departure", gut.check_departure(float(a[1]) if len(a) > 1 else 2)))
    elif cmd == "chat":
        r = brain.agent(rest)
        for t in r["tools"]: print(f"  🔧 {t['tool']}({json.dumps(t.get('args'))})")
        print(f"[{r['brain']}] {r['reply']}")
    elif cmd == "tick": print(json.dumps(scheduler.tick(force="--force" in a), indent=1, default=str))
    elif cmd == "achievements": print(json.dumps(gut.achievements(), indent=1))
    elif cmd == "seed": print(gut.seed_demo())  # developer sample data
    elif cmd == "reset": print(gut.reset_all())
    elif cmd == "ollama-check":
        l = brain.get_llm(); print("backend:", l.label)
        try: print("reply:", (l.chat([{"role": "user", "content": "Reply with exactly: MISSION CONTROL ONLINE"}]).get("content") or "(empty text, but the call succeeded)").strip())
        except Exception as e: print("FAILED:", e)
    elif cmd == "push-test": print(notify.push("💩 KWTS test", "Comms check from Mission Control."))
    else: print(__doc__)

if __name__ == "__main__":
    main(sys.argv[1:])
