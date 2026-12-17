# ✨ Lumi — a personal AI assistant with memory and safe computer abilities

Lumi is a warm, bilingual (Turkish / English) AI assistant built with **Python + Flask**.
It remembers things about you, can do a few useful things on your computer
(open a link, set a timer, find / open / move / rename files, launch an allow-listed app),
and **always asks first** before anything that changes your machine.

It is an assistant, not a game: there is no XP, no levels, no streaks.

<p align="center">
  <img src="docs/screenshots/home.png" alt="Lumi home screen" width="720">
</p>

> The screenshot shows the Home screen. A screenshot of a real conversation with a live model
> will be added after live-API testing (see [Status](#status--what-is-and-isnt-tested)).

## Highlights

- **Multi-provider AI** — Anthropic (Claude) or Google Gemini, switchable with one env variable.
  Both use the same prompted-JSON protocol, and the conversation orchestrator contains no
  provider-name branching (enforced by a test). With no API key Lumi still runs on a built-in
  deterministic fallback.
- **Long-term memory** — facts, preferences, goals and episodes; hybrid retrieval
  (semantic + keyword + importance + recency + access); contradictions are handled
  ("I now prefer backend" supersedes "I prefer frontend"); secrets are never stored;
  every memory can be inspected ("Why do you remember this?"), edited or deleted.
- **Safe tool system** — the model can only *request* a registered tool by name.
  A single `ToolRegistry` validates and executes. No `eval`, no `exec`, no arbitrary shell.
- **Permission system** — medium-risk actions (move / rename a file) show an Allow / Cancel card.
  Tokens are random, single-use, expire after 5 minutes, and the approve endpoint accepts
  *only a token*, so the tool and arguments cannot be swapped after the fact.
- **Desktop companion** — pywebview window, tray icon, global hotkey (Ctrl+Shift+L),
  timer notifications; localhost only.
- **Relationship stages** — Stranger → Best Friend; it only ever moves forward.
- **Privacy** — API keys stay server-side: never logged, never returned by any route,
  never sent to the browser.

## Quick start

```bash
git clone https://github.com/sedanurpeker/lumi-ai-assistant.git
cd lumi-ai-assistant
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env               # then edit .env (optional – works without keys)
python run.py                      # open http://127.0.0.1:5000
```

### Use a real model

Edit `.env`:

```ini
# Google Gemini
AI_PROVIDER=gemini
GEMINI_API_KEY=your-key-here        # https://aistudio.google.com/apikey

# or Anthropic
# AI_PROVIDER=anthropic
# AI_API_KEY=your-key-here
```

Optional semantic memory search uses Voyage AI (`EMBEDDING_API_KEY`); without it, memory
retrieval falls back to keyword + importance + recency. **Never commit `.env`** (it is in `.gitignore`).

### Desktop mode (experimental)

```bash
pip install -r requirements-desktop.txt
python run_desktop.py
```

## Tests

```bash
pip install -r requirements.txt
pytest -q          # 562 tests
```

## Tools Lumi can request

| Tool | Risk | Notes |
|---|---|---|
| `browser.open_url` | low | `http` / `https` only |
| `timer.create` | low | 1–180 min, stored in DB |
| `file.search` | low | inside allow-listed folders (Downloads, Documents) |
| `file.open` | low | same folders, opens with the OS default app |
| `application.open` | medium → asks permission | fixed allow-list: VS Code, Chrome, Edge, Notepad, Calculator, Explorer |
| `file.move` / `file.rename` | medium → asks permission | no overwrite, no path traversal, symlink escapes blocked |

There is intentionally **no delete tool**.

## Architecture

```
User → Frontend (vanilla JS) → Flask API → ConversationOrchestrator
  → context builder (memories + relationship + emotion + time + tool list)
  → AI provider (Anthropic | Gemini | fallback)  → validated LumiAIResponse
  → ToolRegistry (single execution boundary)
       ├─ low risk  → runs immediately
       └─ medium    → PermissionManager → Allow/Cancel card → runs the stored original request
  → second AI call turns the tool result into a natural reply
```

Layers: `app/core` (engine, no Flask/DB) · `app/memory` (no AI/Flask imports) · `app/ai` ·
`app/tools` · `app/permissions` · `app/services` · `app/api` (thin routes) · `desktop/` · `web/`.

The detailed, phase-by-phase engineering log (design decisions, bugs found and fixed,
security reasoning) is in [`docs/DEVELOPMENT_LOG.md`](docs/DEVELOPMENT_LOG.md).

## Status — what is and isn't tested

**Verified**
- 562 backend tests pass (`pytest`).
- Real Chromium (Playwright) end-to-end runs of the web UI: 0 console errors, 0 page errors,
  no failed / 5xx requests.
- Provider code, HTTP request shapes and error handling are tested against **mocked** HTTP responses.
- Security checks: path traversal, symlink escape, bad URL schemes, token reuse / expiry /
  tampering, no `eval` / `exec` / shell execution.

**Live-tested (manually, web version on Windows, Gemini `gemini-3.5-flash-lite`)**
- Real model replies in Turkish, awareness of the current time, opening a browser search via the
  `browser.open_url` tool, switching to English-practice mode in the same chat.
- Findings from this first live run, fixed afterwards: (1) provider failures were swallowed silently
  and Lumi looked "dumb" — they are now logged; (2) Gemini `503 high demand` dropped Lumi straight to
  the fallback — transient 5xx errors are now retried; (3) after opening a search page Lumi claimed
  to know what the weather looked like — the follow-up prompt now forbids claiming to have seen
  page contents (prompt-level fix; covered by a unit test, **not re-verified against the live model**).

**Not tested yet — please read**
- **Live model: memory recall across conversations, timers, and the file rename permission card**
  have not been exercised with a real model yet. Anthropic and Voyage have never been called with a
  real key.
- **Windows desktop shell.** Only `python run.py` (web) was run on Windows. Tray icon, global hotkey,
  toast notifications, WebView2 rendering, `os.startfile` app launching, "start with Windows" and
  `.exe` packaging are **Not tested — requires Windows**.
- Browsers other than Chromium, and touch input.
- Without an API key the built-in fallback is deliberately simple; it is a safety net,
  not a chatbot.

## Roadmap

1. Live testing with real keys + screenshots / demo video
2. Windows verification and packaging
3. `file.delete` (high-risk, with a stronger confirmation flow)
4. Proactive assistant behaviour

## Tech

Python · Flask · SQLAlchemy / SQLite · vanilla JS (ES modules) · pytest · Playwright ·
pywebview · pystray
