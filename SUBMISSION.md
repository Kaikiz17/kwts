# Hacksgiving submission

**Project:** KWTS — Know When To Shit

**One-liner (for the form):**
KWTS is an autonomous "bowel meteorologist" agent on a Fly.io Sprite. It logs your drops (Bristol scale) and your coffee, tacos and extra-hot chili, forecasts your next landfall with a real statistical model, and uses Ollama Cloud through the Sprites connector to reason, call tools and push DEFCON-level "GO NOW before you leave the house" alerts to your phone, so you never get caught out in traffic again.

**Links:**
- Code: https://github.com/<you>/kwts
- Demo video: <X post link>
- Live: https://<sprite-url>

**Rules checklist:**
- [x] Runs on a Fly.io Sprite (persistent service via `sprite-env services`, SQLite on the Sprite disk)
- [x] Uses a Sprites connector: Ollama Cloud via the Sprites gateway (no API key on the Sprite)
- [x] Built during Hacksgiving week
