# ✨ Lumi — a personal AI assistant with memory and safe computer abilities

Lumi is a warm, bilingual (Turkish / English) AI assistant built with **Python + Flask**.
It remembers things about you, can do a few useful things on your computer
(open a link, set a timer, find / open / move / rename files, launch an allow-listed app),
and **always asks first** before anything that changes your machine.

It is an assistant, not a game: there is no XP, no levels, no streaks.

<p align="center">
  <img src="docs/screenshots/home.png" alt="Lumi home screen" width="720">
</p>

## Live demo (real model: Gemini, run on Windows)

Permission flow: the model asks to rename a file, Lumi shows what will change, and only after
the person approves does the stored original request run. Memory persisted across conversations.

<p align="center">
  <img src="docs/screenshots/permission-card.png" alt="Permission card and file rename" width="360">
  &nbsp;&nbsp;
  <img src="docs/screenshots/memory.png" alt="Memory screen" width="360">
</p>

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
- Real model replies in Turkish and English, awareness of the current time, opening a browser
  search via `browser.open_url`, English-practice mode.
- **Memory across conversations:** told its name and interest in one chat, it recalled both in a new
  chat and listed them on the Memory screen.
- **Timer:** "5 dakikalık zamanlayıcı kur" created a real timer (tool activity shown in chat) and
  the finish alert appeared. Lumi has timers, not alarms: "alarm kur" creates a timer.
- **Permission flow end to end:** rename request -> permission card -> approval -> the file on disk
  was actually renamed.

Findings from these live runs, and what was done about them:
1. Provider failures were swallowed silently, so Lumi just looked "dumb" -> now logged.
2. Gemini `503 high demand` dropped Lumi straight to the fallback -> transient 5xx are retried.
3. After opening a search page Lumi claimed to know the weather -> prompt now forbids claiming to
   have seen page contents (unit-tested; **not re-verified live**).
4. A rejected tool call showed the model's own "I'm doing it!" message although nothing ran, and the
   Turkish folder name "İndirilenler" was not recognised -> rejected calls now give an honest
   "nothing was changed" message and localized folder names map onto the same two allow-listed
   folders (unit-tested; the Turkish-folder-name case was **not re-verified live**; the live rename
   above used the English name "Downloads").
5. In the web version a finished timer vanished silently (notifications existed only in the untested
   desktop shell) while Lumi promised to "let you know on time" -> the page now shows an alert, plays a
   short beep, flashes the tab title and, if permitted, sends a browser notification. Verified in
   headless Chromium (alert fires once; a cancelled timer does not alert) and by hand on Windows
   (the alert appeared when the timer finished; sound and system-notification behaviour were not
   checked individually). Limitation: the page must stay open — a timer that ends while the browser tab is
   closed is not announced.
6. English-practice mode stays on until switched off in Settings, so Lumi keeps answering in English
   even if you write Turkish. By design, but easy to miss.

**Not tested yet — please read**
- Anthropic and Voyage (semantic memory) have never been called with a real key. The Gemini
  path is the only one live-tested.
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
