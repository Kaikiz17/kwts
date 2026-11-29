# Hacksgiving submission: final answers

Form: https://docs.google.com/forms/d/e/1FAIpQLSfZ_xearoDOSRXI3VjAbM4BJlObUdxSFO0SDwyZ8G6M2lapRQ/viewform
(linked from https://fly.io/hacksgiving; due 11:59 PM Pacific, Sun Nov 29 = 8:59 AM WAT, Mon Nov 30)

| Form field | Answer |
|---|---|
| Your name | Majestic |
| Email address | kizik855@gmail.com |
| The email on your Fly.io account, if different | (leave blank, same as above) |
| What is your agent called? | KWTS (Know When To Shit) |
| What does your agent do? | KWTS predicts when you'll need to take a shit, so you never get caught out away from a toilet. Log what you eat and drink and when you go, and it learns your pattern, tells you whether to go before you leave the house, texts your phone when one's coming, and roasts you about it. |
| Which Sprites connector(s) did you use? | Ollama (Ollama Cloud, via the Sprites gateway, so the API key never touches the Sprite) |
| Link to your code | https://github.com/Kaikiz17/kwts |
| Link to your demo | <DEMO VIDEO LINK: the X post with the video, or a YouTube/Drive link> |
| Link to your post on X (tagging @flydotio) | <X POST LINK: https://x.com/sinister1790/status/...> |
| Anything else for the judges? | Going for the Weird Uncle Award. Solo build by Majestic (X: @sinister1790). Try it live: https://kwts-b65bz.sprites.app/?key=4PKVh_xA196B (it starts empty and learns only from your own logs; Add to Home Screen to install it like an app). It runs as a Sprite service with a background loop that checks your forecast every 10 minutes and pushes phone alerts through ntfy. The AI is glm-5.3-flash on Ollama Cloud, using tool calls to log, forecast and check trips. The prediction maths is a real statistical model, not the LLM guessing. |

Extra details, in case a field asks:
- Team or solo: solo
- X handle: @sinister1790
- Prize aimed for: The Weird Uncle Award (strangest agent)
