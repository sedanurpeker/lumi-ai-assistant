# Lumi — Development Log (phases 1–10)

> This is the long-form engineering log written phase by phase. For a short overview, see the [main README](../README.md).

# Lumi 🌙

A personal AI companion that can now genuinely act on the person's own
computer — opening applications and files, moving and renaming files —
behind a real permission system, not just trust, and now runs on either
Anthropic or Google Gemini as its AI brain, chosen with one config
value. Semantic memory lets Lumi understand what a person means even
when they phrase it differently the second time; a real desktop
presence means Lumi isn't just a browser tab. Bilingual
(Turkish/English), with a warm expressive character. This README covers
the architecture through **Phase 10** (multi-provider AI), building on
Phase 1 (core architecture), Phase 2 (persistence), Phase 3 (AI +
memory), Phase 4 (assistant-first UI), Phase 5 (product direction
correction), Phase 6 (safe tool system), Phase 7 (semantic memory),
Phase 8 (desktop companion), and Phase 9 (computer agent + permission
system).

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
python run.py
```

Open http://127.0.0.1:5000.

## Run tests

```bash
pip install -r requirements.txt
python -m pytest tests/ -v
```

**553 tests, all passing.** Core logic (`app/core`, `app/emotion`,
`app/personality`, `app/relationship`) is tested with **zero Flask/DB
dependency** — it's plain Python you can import and test directly.
`tests/test_api.py` covers the HTTP layer separately, against a temp
SQLite file so tests never touch your real data. See "Phase 4:
Verification status" below for what was additionally verified with a
real browser, and what wasn't.

## Architecture

```
app/
├── core/              # LumiEngine — orchestrates everything below.
│                        Zero Flask/SQLAlchemy/AI dependency.
├── emotion/            # EmotionState + deterministic decay/action rules
├── personality/         # Fixed trait model — now actually consumed by app/ai
├── relationship/        # Friendship stage progression
├── memory/              # Memory domain model — zero AI dependency,
│                          see Phase 2.5 notes below
├── ai/                   # NEW (Phase 3) — the AI subsystem, see below
├── services/            # LumiService, MemoryService, ConversationService,
│                          ConversationOrchestrator — bridge DB rows <-> domain
├── models/              # SQLAlchemy ORM models
├── database/             # Engine/session setup
├── api/                  # Flask blueprints (thin — just call the services)
└── config.py              # Env-driven config

web/
├── templates/           # index.html
└── static/              # css/js

tests/                    # pytest — core logic + services + AI + API
run.py                    # entry point
```

**Why this shape:** `app/core` never imports Flask or SQLAlchemy. The
Flask app in `app/api` and `app/__init__.py` is a thin client of
`LumiService`, which is the only module that knows about both the
database and the engine. When we build the desktop client later, it can
import `LumiEngine` + `LumiService` directly (pointing at the same SQLite
file) without touching a single line in `app/core`.

```
LumiEngine (pure logic)
    ↑
LumiService (DB <-> engine bridge)
    ↑
   ┌────────────┬──────────────┐
   Flask API     Desktop client   (future)
```

## Memory architecture (Phase 2.5)

**Domain model — why 4 stored types instead of the 7 originally listed:**

| Spec's concept | How it's actually built | Why |
|---|---|---|
| Working memory | Computed on demand (`app/memory/working_memory.py`), not stored | It's "what's relevant right now" — a view over conversation + long-term memory, not a fact worth persisting on its own |
| Short-term conversation memory | `Conversation` / `Message` tables | Real storage, but explicitly separate from long-term memory (see below) |
| Long-term semantic memory | `Memory` row, `memory_type="semantic"` | |
| Episodic memory | `Memory` row, `memory_type="episodic"` | |
| User preferences | `Memory` row, `memory_type="preference"` | |
| Goals | `Memory` row, `memory_type="goal"` | |
| "Important events" | Not a separate type — this is what episodic memory *is* | |

The four durable types share one table because they differ in *content
shape*, not in lifecycle, validation, retrieval, or pruning — splitting
them would mean four copies of the same CRUD/relevance/pruning logic.

**Conversation ≠ memory (requirement 8), enforced concretely:** sending
"What's the weather like?" stores a `Message` but creates zero `Memory`
rows (`test_conversation_history_is_not_long_term_memory`). Only content
that matches an extraction pattern — or is submitted directly via the
memory API — becomes a long-term memory.

### Database schema

```
memory
  id, user_id, memory_type, content, importance, confidence,
  created_at, updated_at, last_accessed_at, access_count,
  source, metadata_json, is_archived

conversation
  id, user_id, started_at, updated_at

message
  id, conversation_id (FK), role, content, created_at
```

`metadata_json` is a Text column holding a JSON string rather than a
native JSON column — SQLite's JSON support is limited, and this keeps a
migration to Postgres (a native JSON column) from touching any code that
reads/writes it, since everything goes through the `metadata_dict`
property.

### Memory lifecycle

- **Creation** goes through `validate_memory_input` (type, non-empty
  content, importance/confidence in `[0,1]`, known source) — the same
  validation whether the memory comes from the API, the extractor, or a
  test.
- **Deduplication**: before creating, `MemoryService` checks for a
  similar existing memory (`difflib` similarity ≥ 0.85, same user+type). A
  match reinforces the existing memory (bumps importance/confidence,
  refreshes recency) instead of creating a duplicate row. Saying "I like
  tea" three times produces one memory, not three.
- **Access tracking**: every time a memory is returned by
  `retrieve_relevant`, its `access_count` increments and
  `last_accessed_at` updates — this feeds both future relevance and
  pruning decisions.
- **Pruning (bounded growth)**: capped at 200 active memories per
  `(user, type)`. Going over triggers archival (`is_archived=True`, not
  deletion) of the lowest-`retention_score` memories until back under
  budget. `retention_score` = `0.7×importance + 0.3×recency_decay +
  access_bonus` — halves roughly every 30 days without being touched.
  Archived memories are excluded from retrieval by default but still
  exist; nothing is silently destroyed by the pruning process itself.
- **Deletion is separate from archival and is user-initiated only**
  (`DELETE /api/memory/<id>`, `DELETE /api/memory` to clear everything).
  This is a hard delete — the privacy-critical path — because "delete
  everything Lumi remembers about me" has to actually mean gone.

### Retrieval strategy

`KeywordRelevanceScorer` (`app/memory/relevance.py`) scores each memory
against a query as `0.6×keyword_overlap + 0.3×importance +
0.1×recency`, where overlap is Jaccard similarity between tokenized query
and memory content (English stopwords removed). Deterministic, fast,
debuggable, and tested against actual topic-vs-off-topic cases.

The seam for embeddings-based retrieval: `RelevanceScorer` is a
`Protocol` with a single `score(memory, query, now) -> float` method. An
embeddings-based scorer implements the same signature and drops into
`MemoryService(scorer=EmbeddingScorer(...))` — no change to
`retrieve_relevant`, the API routes, or any caller. Retrieval is still
keyword-based as of Phase 3; embeddings remain a future upgrade along
this seam, not yet built.

The seam for extraction was used, not just planned: `MemoryExtractor` is
a `Protocol` (`extract(text) -> List[ExtractedMemoryCandidate]`) that
`RuleBasedExtractor` implemented in Phase 2.5. Phase 3 added
`LLMExtractor` as a second implementation of the exact same protocol —
see "The AI subsystem (Phase 3)" below.

### Tests (60 new, 85 total, all passing)

- `test_memory_domain.py` — validation, retention scoring, duplicate
  detection, pruning selection, relevance ranking, rule-based extraction
  (pure Python, no DB)
- `test_memory_service.py` — creation, dedup/reinforcement, retrieval,
  update, deletion, clear-all, **per-user isolation**, pruning against a
  real SQLite DB
- `test_conversation_service.py` — message persistence, ordering, role
  validation, and the conversation-vs-memory separation directly
- `test_memory_api.py` — full HTTP surface, including invalid input (400s)
  and missing-resource (404s)

## The AI subsystem (Phase 3)

```
app/ai/
├── provider.py          # AIProvider protocol, AIProviderError, LumiAIResponse
├── context.py            # AIContext (structured, budgeted) + AIContextBuilder
├── prompt.py              # System prompt, anti-manipulation rules, budgeted context block
├── response.py             # Validates ALL model output — the "never trust the LLM" layer
├── extraction.py            # LLMExtractor + CombinedExtractor (implements MemoryExtractor)
├── factory.py                # Picks (primary, fallback) providers from config
└── providers/
    ├── anthropic_provider.py   # Real provider — actual HTTP calls to api.anthropic.com
    ├── fallback_provider.py     # Real, always-available deterministic provider
    └── fake_provider.py          # Test double only — not used at runtime

app/services/conversation_orchestrator.py   # The actual pipeline, owns persistence + generation
```

**Dependency direction, enforced, not just documented:** `app/core`,
`app/emotion`, `app/personality`, `app/relationship`, and `app/memory`
have zero imports from `app/ai`. `app/ai` depends on `app/memory` (for
`ExtractedMemoryCandidate`, `RuleBasedExtractor`) and `app/core` (for
`ALLOWED_ACTIONS`, to validate `suggested_action`), never the reverse.
Flask routes only ever import `ConversationOrchestrator` — no AI logic
lives in a route, in `LumiEngine`, or in a SQLAlchemy model.

**Note on `app/services/memory_pipeline.py`:** this is the Phase 2.5
extraction-only pipeline (persist message → extract → retrieve → build
working memory, no AI generation). It's no longer used by
`/api/conversation/message` — that route now goes through
`ConversationOrchestrator`, which supersedes it — but the file is kept
because `tests/test_conversation_service.py` still exercises it directly
as a regression check on the Phase 2.5 conversation/memory separation
behavior, independent of anything AI-related.

### 1. AI provider abstraction

`AIProvider` (`app/ai/provider.py`) is a `Protocol` with two methods:
`generate_response(context) -> LumiAIResponse` and
`extract_memories(text) -> List[ExtractedMemoryCandidate]`. Three
implementations exist:

- **`AnthropicProvider`** — real. Makes actual HTTPS calls to
  `api.anthropic.com/v1/messages` via `urllib` (no new dependency for a
  single JSON-in/JSON-out POST). Verified against the live API during
  development — an invalid key correctly produces a 401 that gets wrapped
  as `AIProviderError`, proving the wiring is real, not simulated.
- **`DeterministicFallbackProvider`** — real, always available. Templated
  replies that vary by relationship stage, mood, and top relevant memory
  (rephrased into direct address, not read back mechanically). This is
  what Lumi runs on with zero configuration.
- **`FakeAIProvider`** — test double only. Fully controllable
  (`response=`, `memory_candidates=`, `raise_on_generate=`,
  `raise_on_extract=`), tracks calls for assertions. Never constructed
  outside `tests/`.

Provider selection is config-driven (`app/ai/factory.py`):
`AI_PROVIDER=anthropic` + a non-empty `AI_API_KEY` builds a real
`AnthropicProvider`; anything else (no key, `AI_ENABLED=false`, an
unrecognized provider name) returns the fallback provider as *both*
primary and fallback. This means calling code never branches on "is AI
configured" — it just always calls `primary_provider`, and gets
deterministic output either way.

### 2 & 3. AI context + context builder

`AIContext` (`app/ai/context.py`) holds exactly what's needed and nothing
else: the message, recent conversation, relevant memories (via
`MemoryService.retrieve_relevant` — the memory system decides relevance,
nothing dumps the whole table), current `EmotionState`, mood, relationship
score/stage, personality, time, and day period.

`AIContextBuilder` depends on `ConversationService`, `MemoryService`, and
`LumiService` — the same services routes already use — plus the static
`Personality`. No prompt strings get built inside a route; the builder
returns a structured object, and `app/ai/prompt.py` is the only place that
turns it into text.

### 4 & 5 & 6. Personality, emotion, and relationship awareness

`build_system_prompt()` describes Lumi's fixed traits (warmth,
playfulness, curiosity) and states the anti-manipulation rules
unconditionally — no guilt, no "you abandoned me," no dependency pressure
— as hard rules the model is told to never break, not left to its
judgment (requirement 6, tested directly via
`test_build_system_prompt_includes_anti_manipulation_rules`).

Emotion state is passed as raw numbers (`happiness: 35, energy: 22...`)
plus the deterministic `mood` string. The AI can *suggest* an
`emotional_expression` in its response, but nothing in the pipeline lets
that suggestion write back into `EmotionState` — `EmotionSystem` remains
the sole authority, exactly as required. Relationship stage shapes the
fallback provider's opener directly and is included in every LLM prompt;
language naturally warms as stage progresses because the model is told
the stage, not because of hardcoded per-stage AI logic.

### 7. Memory-aware responses

Relevant memories are handed to the model as plain third-person
sentences ("The user is building a portfolio website") with an explicit
instruction never to mention memory mechanics. The fallback provider
rephrases these into second person ("your goal to learn Spanish") rather
than reading them back verbatim — both paths avoid "I retrieved memory
ID 43."

### 8. Structured AI output

`LumiAIResponse`: `message`, `emotional_expression`, `memory_candidates`,
`suggested_action`, `tool_intent` (always `None` — reserved for Phase 6,
no tool system exists to route it to yet). Every field is validated in
`app/ai/response.py` before anything downstream sees it — this is the
enforcement point for "the LLM is never trusted as an authority":
unknown `emotional_expression`/`suggested_action` values are silently
dropped (not passed through, not rejected-whole-response), messages are
capped at 2000 chars, memory candidates capped at 3 items, `tool_intent`
is dropped unconditionally regardless of what a model sends.

### 9. Memory extraction

`RuleBasedExtractor` is untouched and still runs on every message
(`app/ai/extraction.py: CombinedExtractor`). `LLMExtractor` is a thin
adapter satisfying the same `MemoryExtractor` protocol, calling
`provider.extract_memories()`. `CombinedExtractor` runs both, merging
LLM candidates in only if they're not near-duplicates
(`difflib` similarity ≥ 0.85, reusing the same threshold Phase 2.5's
dedup logic already uses) of something rule-based already caught. If the
LLM extractor raises, `CombinedExtractor` silently continues with
rule-based-only results — extraction failing never breaks the
conversation.

### 10. Conversation pipeline

`ConversationOrchestrator.handle_message()` (`app/services/conversation_orchestrator.py`),
zero Flask import:

```
persist user message
  -> extract candidates (rule-based + LLM if configured)
  -> validate + persist via MemoryService (dedup, importance/confidence clamping)
  -> build AIContext (pulls relevant memories + recent conversation + Lumi's live state)
  -> generate response: try primary provider, catch AIProviderError, fall back
  -> response-time memory_candidates also go through MemoryService (never a direct write)
  -> persist Lumi's reply
  -> return OrchestratorResult
```

Flask's `POST /api/conversation/message` is ~15 lines that construct the
services, call `handle_message()`, and serialize the result — no
orchestration logic in the route itself.

### 11. Failure / fallback

Verified live (not just unit-tested): running with a real but invalid
`AI_API_KEY` produces a genuine 401 from Anthropic's API, which
`ConversationOrchestrator` catches and transparently retries against
`DeterministicFallbackProvider` — the person gets a normal reply, the
response body says `"used_fallback": true, "provider": "fallback"`, and
the conversation is still persisted correctly. No API key at all skips
the network entirely (`primary is fallback`), so there's no error to
catch in the first place — Lumi just runs on the deterministic provider
from the start.

### 12. AI configuration

```
AI_ENABLED=true            # force-disable AI even with a key present
AI_PROVIDER=anthropic      # only supported value today
AI_MODEL=claude-haiku-4-5-20251001
AI_API_KEY=                # blank = fallback-only, no network calls attempted
AI_TEMPERATURE=0.8
AI_MAX_TOKENS=400
AI_MAX_RECENT_MESSAGES=6   # context budgeting (requirement 13)
AI_MAX_RELEVANT_MEMORIES=4
```

### 13. Context/token budget

Counts, not a real tokenizer, for v1 — `AIContextBuilder` caps recent
messages and relevant memories at request time, and `app/ai/prompt.py`
additionally truncates any single message or memory to 300 chars when
assembling the prompt block, so one very long item can't blow the budget
the counts already set. Prioritization matches the spec order: current
message (untruncated up to 2000 chars) -> recent conversation (capped
count + per-item length) -> memory-scored-relevant items (capped count +
per-item length) -> current Lumi state (always included, it's small).

### 14. Model selection

Default is **`claude-haiku-4-5-20251001`**, not the largest available
model. Reasoning: a companion's chat reply is a short, low-latency,
personality-consistent response — not a reasoning-heavy task. Haiku-class
models are meaningfully cheaper and faster for this shape of call, and
"cheap enough to run on every message, indefinitely, for a personal
project" matters more here than peak capability. `AI_MODEL` is fully
configurable if a larger model is wanted for higher-quality replies.

### 15. Security

- Structured output is validated field-by-field (`app/ai/response.py`);
  invalid fields are dropped, not trusted.
- No code execution, no shell access, no filesystem access exists
  anywhere in the AI pipeline — `LumiAIResponse` is inert data.
- `suggested_action` must be one of `app.core.engine.ALLOWED_ACTIONS` or
  it's dropped — and even when valid, it's returned to the client as a
  *suggestion*; nothing in this phase auto-applies it to `LumiEngine`.
- `tool_intent` is unconditionally discarded — there's no tool system to
  route it to, so nothing reads it regardless of what a model sends.
- API keys only ever come from environment variables (`AI_API_KEY`),
  read server-side in `app/config.py`; never sent to or readable from the
  browser.

### 16. Tests (64 new, 149 total, all passing, zero real API calls in the suite)

- `test_ai_response.py` — every validation rule in isolation: JSON
  parsing, code-fence stripping, field dropping, truncation, extraction
  candidate clamping
- `test_ai_provider.py` — factory/config branching (key present/absent,
  `AI_ENABLED` off, unknown provider name), `FakeAIProvider` correctness,
  `DeterministicFallbackProvider` behavior, `LLMExtractor`/`CombinedExtractor`
  merging, duplicate-dropping, and failure survival
- `test_ai_context.py` — personality/emotion/relationship/time all present
  in context, relevance integration, budgeting (`max_recent_messages`,
  `max_relevant_memories` actually enforced), prompt truncation, and that
  the prompt text never mentions memory mechanics
- `test_conversation_orchestrator.py` — full pipeline: persistence of both
  turns, extraction integration, response-time memory candidates,
  fallback-on-failure (`used_fallback`/`provider_name` correctness),
  no-API-key scenario, multi-turn history
- All AI tests use `FakeAIProvider` or pure functions — nothing in the
  suite requires network access or a real key. The one live-API check
  (confirming `AnthropicProvider` actually reaches Anthropic and fails
  cleanly on a bad key) was run manually during development, not as part
  of the automated suite.

### How to configure a real AI provider

1. Get an API key from Anthropic.
2. `cp .env.example .env`, set `AI_API_KEY=sk-...`.
3. Optionally adjust `AI_MODEL` (default is a good starting point),
   `AI_TEMPERATURE`, `AI_MAX_TOKENS`.
4. Run `python run.py` and talk to Lumi — the response body's `"provider"`
   field will say `"anthropic"` instead of `"fallback"`.

No code changes needed to switch providers, models, or to turn AI off
entirely (`AI_API_KEY=` blank, or `AI_ENABLED=false`).

## What changed from the prototype

| Before | Now | Why |
|---|---|---|
| Global mutable dict | SQLite-backed state, survives restarts | A companion that forgets itself on restart defeats the point |
| Everything in `app.py` | Layered `app/` package | Testable without booting a server; ready for a desktop client |
| 3 emotion vars, ad hoc math | 5-dimension `EmotionState`, one decay function | Each dimension has a real behavioral effect (see `app/emotion/emotion_system.py` docstring) |
| `GET` for actions | `POST` for actions | State mutation shouldn't happen via a cacheable, prefetchable GET |
| No tests | 25 tests, all passing | Confidence to keep building without regressions |

## Data model

Single-user for now (`lumi_state` is effectively a single row) — this is
a personal companion, not a multi-tenant app, so a `users` table would be
premature. `user_id` columns exist on both tables so multi-user support
is a migration, not a rewrite, if it's ever needed.

`interaction_log` exists now so Phase 4 (memory system) has real history
to build on instead of starting from nothing.

## Phase 4: Product experience

The backend (Phases 1-3) was solid; the frontend still looked and felt
like the original prototype. Phase 4 is the UI/UX rebuild — a real app
shell, chat interface, memory management screen, and settings — on top of
the existing architecture, with **no backend logic changes** beyond three
small, genuinely-needed additions (below).

### What changed

- **New frontend architecture**: the old single `lumi.js` file is now 12
  small ES modules (`api.js`, `state.js`, `ui.js`, `character.js`,
  `relationship.js`, `stats.js`, `chat.js`, `memory.js`, `settings.js`,
  `nav.js`, `home.js`, `app.js`), each with one job. `api.js` is the only
  file that talks to the backend — no AI logic, no mood logic, no
  relevance logic lives in JavaScript anywhere.
- **App shell**: a real navigation structure (Home / Chat / Memory /
  Settings, plus an honestly-labeled "Tasks — coming soon" placeholder
  instead of fake functionality), left-rail on desktop, bottom bar on
  mobile.
- **Chat view**: message bubbles, a thinking indicator while the AI
  responds, retry on failure, Enter-to-send / Shift+Enter-for-newline,
  auto-scroll, and a "new conversation" control.
- **Memory view**: renamed from a database-style list to "Lumi remembers,"
  memory type shown as a friendly label instead of an enum, importance
  shown as a five-dot rating instead of a raw float, inline edit, delete
  with confirmation, clear-all with confirmation.
- **Settings**: AI status (read-only, no key ever sent to the browser),
  theme (light/dark via CSS custom properties), an "animations" toggle
  scoped to the character's idle motion, a "reduce motion" toggle that
  also respects the OS-level `prefers-reduced-motion` automatically,
  reset Lumi (mood/relationship only — memories untouched), and clear
  all memories.
- **Character**: kept the exact shape, colors, and mood-to-color mapping
  from Phase 1 — the redesign is around the character, not a replacement
  of it. Added blink, breathe, thinking, and talk animations, plus a
  mood-reactive ambient glow behind the character (presentation-only;
  the mood string itself still comes from the backend exclusively).
- **Small backend additions** (routes stay thin, logic stays in
  services): `POST /api/lumi/reset`, `GET /api/system/info` (no secrets —
  just provider name and active/inactive), `POST /api/conversation/new`,
  and `relationship_score` + message `timestamp` added to existing
  response payloads the new UI needed.

### A real bug found and fixed during this phase

The chat response (`POST /api/conversation/message`) originally didn't
include `relationship_score` — only `relationship_stage` — so the
frontend's relationship progress bar had nothing to compute a percentage
from after every chat message. Fixed by adding `relationship_score` to
`OrchestratorResult` and threading it through the route response, with
regression tests at both the orchestrator level
(`test_handle_message_reports_relationship_score`) and the API level
(`test_ai_response_includes_relationship_score`) so this can't silently
regress again.

### Verification status — what was and wasn't tested, honestly

**Verified with a real browser (Playwright + actual Chromium, not
simulated):** boot and initial render, the character showing a real
`mood-*` class after a real `fetch()` completed (not the HTML's static
fallback class), stat bars getting their width set by JS, quick actions
updating the speech bubble, navigation between all views, a full chat
round-trip (send, thinking indicator, reply, indicator removed),
starting a new conversation, memory list rendering from a real chat,
memory deletion with its confirmation modal, settings (AI status badge,
theme toggle, reduced-motion toggle, animations toggle), reset Lumi with
its confirmation modal, and clear-all-memories with its confirmation
modal — 30 checks, all passing, zero JavaScript console errors and zero
uncaught page errors captured during the full session.

This caught one real bug: `.mini-lumi-bar` has `display: flex` and also
uses the `hidden` attribute for visibility — those have equal CSS
specificity, and source order let `display: flex` win, so the mini
character bar stayed visible on Home when it should have been hidden.
Fixed with an explicit `.mini-lumi-bar[hidden] { display: none; }` rule.
Neither static code review nor a jsdom-based check caught this — only
rendering it in a real browser and checking whether the element was
actually, visibly hidden did.

**An earlier verification attempt using jsdom was discarded as invalid.**
jsdom does not execute `<script type="module">` — confirmed directly by
monkey-patching `window.fetch` and observing zero network calls during a
full boot cycle, despite the module `<script>` tag being present in the
parsed DOM. Every "pass" from that attempt was a false positive coming
from static HTML defaults (the mood class, relationship label text, and
`hidden` attributes already present in the server-rendered HTML before
any JS runs), not evidence that the JavaScript executed. That test and
its results are not used as evidence anywhere in this report.

**Verified without a browser, reliably:**
- Every JS module passes `node --check` (syntax-valid).
- All 12 JS modules and the stylesheet are served with `200` by the real
  Flask app (`test_home_page_serves_all_js_modules`,
  `test_home_page_serves_stylesheet`) — a broken import path or typo'd
  filename would fail these.
- Every element ID, API field name, and endpoint path referenced in the
  JS was manually cross-checked against the actual HTML template and API
  route/response code during development (this is how the
  `relationship_score` gap above was originally found, before the
  browser test independently confirmed the fix).
- The full API surface (159 backend tests) that the frontend depends on:
  snapshot shape, chat response shape, memory CRUD, conversation
  persistence, mood/relationship values, AI fallback behavior.

**Not independently re-verified in this pass:** cross-browser behavior
(only Chromium was available), real assistive-technology testing (screen
reader behavior), and touch-specific mobile interaction (Chromium ran in
default desktop viewport/pointer mode, not mobile emulation). The
responsive CSS breakpoints exist and were reviewed but not exercised
under a real narrow-viewport browser session in this pass.

## Phase 5: Product direction correction — assistant first, not a pet

Mid-Phase-5, the product direction was deliberately corrected. An earlier
pass had implemented XP/levels, daily rewards, and pet/clean/gift
mechanics; that direction was reversed **before** it shipped, in favor of
what the product was always meant to be: *a personal AI assistant with a
character*, not a virtual pet game. This section documents what changed
and why, honestly, including the mid-course correction.

### What was removed, cleanly (not hidden, not commented out)

- **XP/level system** — `app/game/` (the whole package), the `xp` and
  `last_daily_reward_date` database columns, XP awards in
  `apply_action`, and every XP-related test file.
- **Daily reward mechanic** — `claim_daily_reward`, `POST
  /api/lumi/daily-reward`, and the reward-card UI.
- **`pet`, `clean`, `gift` actions** and the **`cleanliness`** emotion
  dimension — removed from `ACTION_EFFECTS`, `ACTION_TRANSIENT_MOOD`,
  `ACTION_ANIMATION`, `Relationship.INTERACTION_POINTS`, the database
  schema, and the frontend entirely.
- **`particles.js`** and the 6-icon pet-action grid on Home — deleted;
  they only existed to support the mechanics above.

Nothing here was "deprecated" or left toggled off — it's gone from the
codebase, per the explicit instruction not to leave dead code or fake
compatibility layers behind.

### What was kept and is now the actual product

- **Bilingual AI (Turkish/English, AUTO/TR/EN)** — unchanged, now
  correctly positioned as the centerpiece feature rather than one item
  among many.
- **English practice mode** — unchanged.
- **Memory, conversation history, relationship, emotion, personality
  systems** — all unchanged at the domain level.
- **`account_service.py` (Reset Lumi vs. Forget Everything)** — kept in
  full; this was a real bug fix (conversations/memories were previously
  undeletable), not a game mechanic, and remains exactly as built.
- **`feed`/`play`/`sleep`** — kept as optional, secondary interactions
  only. On Home they live inside a collapsed `<details>` element labeled
  "A few optional things you can do for Lumi," closed by default. This
  was a deliberate UI decision, not an oversight: the same three actions
  that existed since Phase 1 remain available, but nothing about their
  presentation suggests "take care of Lumi to earn a reward."
- **"talk" nudging relationship/emotion per chat turn** — kept exactly as
  Phase 3 built it (a chat message still counts as a real interaction),
  minus the XP award that Phase 5 had briefly added on top of it.

### Home, rebuilt around the assistant

The Home view is now: a personal greeting (time-of-day aware), the
character, a speech bubble, a **primary composer** that sends straight to
Lumi (no detour through a separate Chat tab required), six **assistant**
quick actions (Talk to Lumi / Plan my day / Practice English / Focus
session / What do you remember / Something else — each either opens a
purposeful conversation or navigates, never a game action), a subtle
relationship chip (label only — "💜 Friend," never a score to watch tick
up), a real memory teaser (the 2-3 most recent memories, sourced from the
same data the Memory page shows — never a fabricated "today's tasks"
list, since there's no task backend to back one), a conversation preview,
subtle status indicators, and the collapsed optional companion actions
at the very bottom.

### Character: conversation-driven states, not game reactions

Two new interaction states were added to `character.js`, both cosmetic
and layered on top of the backend-authoritative baseline mood, the same
architectural pattern the action-animation system already used:

- **`listening`** — a subtle tilt while the person is typing in the chat
  input (debounced, clears after a pause).
- **`thinking-character`** — a gentle drift while awaiting the AI's
  reply, paired with the existing speech-bubble thinking pulse.

A third piece was wired up that already existed but had never actually
been used: the AI's own `emotional_expression` field (part of
`LumiAIResponse` since Phase 3, validated server-side against the same
mood vocabulary) now triggers a brief reaction via `flashExpression()`
after each reply — a genuine, already-real signal that was sitting
unused in the API response until now, not a new invented mechanic.
"Surprised" and "focused" states described in the product brief were
**not** added, because the backend's validated `emotional_expression`
vocabulary doesn't include them (`app/ai/response.py:
ALLOWED_EMOTIONAL_EXPRESSIONS`) — adding UI states with no real backend
signal behind them would have been exactly the kind of fake affordance
this correction was meant to eliminate. Expanding that vocabulary is a
reasonable future addition, not done here.

### Verification

**Backend: 180/180 tests passing** (down from 208 — the difference is
entirely removed game-mechanic tests, not weakened coverage; nothing
that tests currently-shipping behavior was deleted).

**Real browser (Playwright + actual Chromium): 28/28 checks passed**,
zero console errors, zero page errors, zero failed or 5xx requests.
Covered: Home boot and layout (confirming XP/level/pet-grid/daily-reward
elements are genuinely absent from the DOM, not just hidden), the home
composer sending straight into Chat, all six assistant quick actions
(including the Practice-English action actually flipping the settings
toggle), the collapsed companion actions expanding and functioning,
the real memory teaser appearing only when real memories exist, TR/EN/
AUTO language switching with actual Turkish and English replies, Reset
Lumi preserving conversation history, Forget Everything actually
clearing both chat and memory views, dark/light theme, mobile viewport,
and the `listening`/`thinking-character` interaction states (verified
with an artificially delayed API response, since the deterministic
fallback provider normally replies in under 50ms — too fast to observe
the transient state without slowing it down for the test).

### Known limitations after this phase

- "Surprised" and "focused" character states are not implemented — no
  backend signal exists for them yet (see above).
- The assistant quick actions are prompt shortcuts into real
  conversations, not distinct backend features — "Plan my day" and
  "Focus session" work by sending a purposeful message to the same AI
  pipeline as any other chat, not via dedicated planning/timer logic.
  This was a deliberate choice to avoid building fake-looking mini-tools
  ahead of the real tool-registry work described below.
- No computer/tool integration exists yet — intentionally. See the next
  section for how the architecture is positioned for it.

## Phase 6: Safe tool system

Lumi can now do three real things on the person's own computer, through
an architecture designed so a fourth, fifth, and twentieth tool can be
added later without touching the AI pipeline, the orchestrator, or the
security boundary. This section documents what was built, how the
security boundary actually works in code (not just in intent), and
exactly what was and wasn't verified.

### Tool architecture

```
app/tools/
├── models.py       # RiskLevel, ToolCallRequest, ToolResult, error types
├── protocol.py      # Tool interface + shared schema validation helper
├── registry.py       # ToolRegistry — the single execution boundary
├── factory.py          # builds a registry per request (mirrors the services pattern)
├── browser.py            # BrowserTool
├── timer.py                # TimerTool
└── file_search.py            # FileSearchTool
```

The end-to-end flow, matching the approved architecture exactly:

```
User message
    -> ConversationOrchestrator
    -> AIContextBuilder (includes ToolRegistry.describe_for_prompt())
    -> AI provider generates a response — either plain conversation,
       or a tool_call: {"tool": "...", "arguments": {...}}
    -> app/ai/response.py sanitizes the tool_call structurally
       (name pattern, primitive-only arguments, size caps) — this does
       NOT know about any specific tool's schema
    -> ToolRegistry.validate_and_execute(name, arguments)
         - looks up the tool (raises UnknownToolError if not registered)
         - the TOOL validates its own arguments against its own schema
           (raises ToolValidationError if invalid)
         - executes, returns a structured ToolResult
         - logs a structured audit event
    -> the tool's result is summarized in plain language (never raw JSON)
    -> a SECOND AI call receives that summary and produces the actual
       natural-language reply — the person never sees "tool_call" or
       ToolResult, only "Lumi opened github.com" and a normal sentence
```

### ToolRegistry: the single execution boundary

This is the load-bearing security property, and it's enforced in code,
not just documented as an intention: **`ToolRegistry.validate_and_execute`
is the only method in the entire codebase that calls `tool.execute()`.**
`ConversationOrchestrator` never executes a tool directly, no route
executes a tool directly, and nothing else holds a reference to a tool
instance capable of calling `.execute()` outside the registry's own
method. An AI response can *name* a tool, but naming one only ever
reaches `ToolRegistry.get()`, which raises `UnknownToolError` for
anything not explicitly registered via `registry.register(tool)` at
startup (see `app/tools/factory.py`). There is no code path from
"the model said a string" to "arbitrary code ran" — the string has to
match one of exactly three registered names, and even then only that
tool's own narrow `execute()` implementation runs, never anything the
model itself supplied as code.

### Why arbitrary shell execution is prohibited, structurally

There is no `eval()`, `exec()`, `subprocess`, `os.system`, `os.popen`, or
any `shell=True` call anywhere in `app/` (verified by grep as part of
every verification pass in this phase — see "Security verification"
below). The AI is never given a way to submit a command string that gets
run — it can only submit `{tool: name, arguments: {...}}`, and every
argument is validated against that specific tool's own declared schema
(`app/tools/protocol.py: validate_against_schema`) before the tool ever
sees it. A model attempting to smuggle a shell command through, say,
`file.search`'s `query` argument just gets treated as a literal filename
substring to search for — there's no path from that string to a shell.

### The three tools

**`BrowserTool` (`browser.open_url`)** — opens a URL via Python's stdlib
`webbrowser.open()`, which asks the OS to open the person's own default
browser (Lumi runs locally, so this opens *their* browser, not a
server's). Scheme is checked before `webbrowser` ever sees the URL —
only `http`/`https` are allowed; `javascript:`, `file:`, `data:`, and
anything else are rejected outright. The tool never fetches, parses, or
renders any page content itself.

**`TimerTool` (`timer.create`)** — creates a real timer, persisted via a
new `TimerService`/`TimerModel` (same pattern as every other piece of
Lumi's state — a database row, not an in-memory value that vanishes on
restart). Duration is bounded to 1–180 minutes. Status ("running" /
"completed") is computed lazily on read, the same pattern
`LumiStateModel` already uses for emotion decay — no background
scheduler or "always-running process" concept was introduced for one
small feature. **Honest limitation:** there is no desktop notification
system. A completed timer is only visible if the person has the app open
and looking at it — Home polls `GET /api/timers` the same way it polls
Lumi's mood. This is stated plainly rather than implied away.

**`FileSearchTool` (`file.search`)** — searches by filename and/or
extension, metadata only (name, path, size, modified time — file
*contents* are never read). Search, never write, modify, delete, or
execute.

### Filesystem allowlisting, path traversal, and symlink protection

This is the tool with the largest attack surface, so its safety
properties are worth spelling out precisely:

- The AI can never supply a raw filesystem path as the search root. The
  `root` argument's schema is an **enum** of known keys (`"downloads"`,
  `"documents"`) resolved server-side, in config, to actual paths — a
  model can say `"downloads"`, never `/etc` or `../../whatever`.
- Every candidate result's path is resolved with `os.path.realpath()`
  and checked to still be inside the resolved allowed root before it's
  ever included in results. This blocks both `..`-style traversal and
  **symlink escapes** — a symlink placed inside an allowed folder
  pointing outside it does not leak its target, because the check
  compares *real*, resolved paths, not the symlink's apparent location.
  Both properties are directly tested
  (`test_path_traversal_in_query_does_not_escape_root`,
  `test_symlink_escape_is_blocked` in `tests/test_tool_file_search.py`).
- Results are capped (50 matches, 4 directory levels deep) so a broad
  query can't return an unbounded filesystem dump.

### Permission / risk model

`RiskLevel` (`LOW` / `MEDIUM` / `HIGH`) exists on every tool, with
`requires_confirmation` derived from it (`True` for anything above
`LOW`). All three tools implemented in this phase are `LOW` risk and may
execute automatically. The confirmation seam is real, not decorative —
`ConversationOrchestrator._handle_tool_call` checks `risk_level` before
executing — but it's currently unreachable in practice because no
`MEDIUM`/`HIGH` tool exists yet. Adding one later (e.g. a tool that
deletes or modifies files) means implementing that tool with
`risk_level = RiskLevel.MEDIUM` and building the actual confirmation UI;
the orchestrator-side branch is already there waiting for it.

### Tool validation, concretely

Two layers, matching the architecture diagram above:

1. **Structural sanitization** (`app/ai/response.py`) — tool-agnostic.
   Rejects anything that isn't shaped like `{tool: "namespace.action",
   arguments: {...primitives only...}}`, caps argument count and string
   length. This layer doesn't know what `browser.open_url` or
   `timer.create` actually expect.
2. **Schema validation** (each tool's own `validate_arguments()`, via the
   shared `validate_against_schema()` helper) — tool-specific. Checks
   required fields are present, types match, enum values are valid,
   and rejects any *unexpected* field outright rather than silently
   ignoring it.

A tool call failing either layer never crashes the conversation — it
degrades to whatever plain-language message the first AI call produced,
logged as a warning, with no tool activity shown in the UI (see
`ConversationOrchestrator._handle_tool_call`, and
`tests/test_orchestrator_tools.py` /
`tests/test_tool_routes.py::test_unknown_tool_request_rejected_safely_over_http` /
`::test_invalid_tool_arguments_rejected_safely_over_http` for the
tested behavior).

### Frontend: tool activity UI

`chat.js` renders a small, plain-language chip above Lumi's reply
whenever a tool ran — e.g. "🌐 Lumi opened github.com", "⏱ Lumi started a
25-minute timer", "🔍 Lumi found 4 matching files" — sourced from the
same friendly summary text the backend already generates
(`_summarize_tool_result` in `conversation_orchestrator.py`), never the
raw `ToolResult` JSON. A failed tool call renders the chip in a visually
distinct (not alarming) failed state. A new `#active-timers` area on
Home polls `GET /api/timers` every 5 seconds and shows a countdown chip
with a cancel button for anything currently running.

### Focus Session

The Home "Focus session" quick action sends a natural-language prompt
("Let's do a 25 minute focus session — can you start a timer?") through
the *exact same* chat pipeline as anything else — it does not call any
timer API directly, and there is deliberately no `POST /api/timers`
creation endpoint at all. Timer creation only ever happens because the
AI decided to call `timer.create`, exactly like every other tool
invocation. This was a specific design choice to keep "Tool Decision"
genuinely going through the AI rather than the UI quietly bypassing it
for one convenient case.

### Verification — what was and wasn't actually tested

**Backend: 249 tests, all passing** — see "Run tests" above for the
exact count at packaging time. Covers `ToolRegistry` (registration,
lookup, unknown tool, duplicate registration, schema validation),
`BrowserTool` (valid/invalid schemes, no-browser-available,
exceptions), `TimerTool` (duration bounds, persistence, cancellation),
`FileSearchTool` (allowlisting, path traversal, symlink escape,
extension/filename filtering, result capping), the full orchestrator
tool loop (detection, execution, the second AI call, graceful failure
at every stage), and route-level tests exercising the real HTTP
endpoint end-to-end.

**Real browser (Playwright + actual Chromium): 26/26 checks passed**,
zero console errors, zero page errors, zero failed or 5xx requests.

**Important honesty note about how tool-calling was verified:** no live
Anthropic API key is available in this development/verification
environment. Real Anthropic API behavior — an actual language model's
own judgment about *when* to call a tool — was **not** tested, and this
README does not claim it was. What the browser verification actually
exercised: the real `create_app()`, the real `ConversationOrchestrator`,
the real `ToolRegistry`, the real `BrowserTool`/`TimerTool`/
`FileSearchTool`, real persistence, and the real HTTP/DOM pipeline —
with only the language-understanding step (the "does this message ask
for a tool, and which one" decision) substituted with a small
keyword-matching stand-in (`fake_ai_server.py`, a verification-only
script, not part of the shipped `app/` package), the same substitution
technique the automated test suite already uses via `FakeAIProvider`.
The `AnthropicProvider` code path itself (`app/ai/providers/
anthropic_provider.py`) is unit-tested and was previously confirmed to
correctly reach the real Anthropic API and handle a real 401 in Phase 3
— but a live, successful, tool-calling conversation with the real model
has not been observed in this environment, and won't be until a real
API key is configured.

One real, non-cosmetic result did come out of that browser session: the
`BrowserTool`, when actually invoked in this headless sandbox, correctly
and honestly reported failure (`"No browser was available to open the
URL"`) rather than faking success — because there genuinely is no
default browser in this environment. That's the tool behaving exactly as
designed, not a bug; a real desktop environment with an actual default
browser installed would see `success: true`.

### Known limitations after this phase

- **Tool-calling requires a real AI provider.** The deterministic
  fallback provider has no language understanding and will never
  populate `tool_call` — by construction, not by an explicit check. If
  no `AI_API_KEY` is configured, Lumi remains fully conversational but
  cannot use tools. This is consistent with the project's "the
  deterministic fallback is a safety net, not an intelligence" stance
  since Phase 3.
- **No desktop notifications.** A completed timer is only visible while
  the app is open; there is no OS-level notification integration yet.
- **Real Anthropic tool-calling behavior is unverified in this
  environment**, per the honesty note above — the architecture and every
  non-LLM code path are tested; the model's own tool-selection judgment
  is not, for lack of a live key here.
- **Only three tools exist, all `LOW` risk.** The `MEDIUM`/`HIGH` risk
  and confirmation-required code path exists and is exercised by the
  `RiskLevel.requires_confirmation` logic, but is not reachable through
  any currently-registered tool.
- **File search covers Downloads/Documents only**, and only on machines
  where those directories exist under the running user's home directory
  (checked at registry construction time via `default_allowed_roots()`).
- **Not every Home quick action is tool-backed.** "Focus session" now
  genuinely triggers `timer.create` through the real AI/tool pipeline
  (this phase's work). "Plan my day" and "What do you remember?" are
  still plain conversational prompts — they start a purposeful chat, but
  there's no dedicated "planning" tool behind them. Honest today; worth
  revisiting once Phase 8 adds more tools.

## Phase 7: Semantic memory & context

The success criterion for this phase, stated plainly: tell Lumi something
today, ask something related days later, and she connects the two
without you repeating yourself — even across Turkish and English, even
when the words don't match. Everything below is in service of that one
thing, not "Lumi has a vector database."

### The core problem this solves

Phase 2.5's `KeywordRelevanceScorer` only found memories that shared
literal words with the current message. "I enjoy backend development
more than frontend" and "what should I focus on in my career?" share
almost no words, but they're obviously related. Phase 7 adds a second
signal — semantic similarity — that catches this, without throwing away
the keyword signal, which is still fast, free, and often exactly right.

### EmbeddingProvider

`app/ai/embeddings.py` — a `Protocol` mirroring `AIProvider`'s shape
(`embed(text) -> List[float]`), plus `cosine_similarity()`. Lives in
`app/ai`, not `app/memory`, for the same reason `LLMExtractor` does:
`app/memory` stays free of any AI/ML dependency so it stays usable by a
future desktop client without one.

**"No embedding provider configured" is a valid, honest state — it means
semantic scoring is genuinely unavailable, not simulated.** There is no
fallback embedding model that quietly produces meaningless vectors to
keep the appearance of semantic search running; `HybridRelevanceScorer`
folds the semantic weight into keyword weight instead (see below), so
retrieval degrades to "keyword + importance + recency + access
frequency" — the same honest degradation philosophy `DeterministicFallbackProvider`
already established for chat in Phase 3.

### Why Voyage AI

Researched at the start of this phase rather than assumed. The
alternative seriously considered was bundling a local multilingual model
(e.g. BGE-M3 via sentence-transformers) — rejected because it requires a
heavy ML dependency (PyTorch and friends) that would balloon install
size and contradict this project's established "local dev simplicity"
and "no overengineering" principles for what's still a personal-project
scale of memory (dozens to low hundreds of memories, not millions).
Voyage AI is Anthropic's own recommended embedding partner, has strong
published multilingual retrieval quality (including Turkish), and —
like `AnthropicProvider` — needs nothing more than a single
JSON-in/JSON-out HTTPS call via `urllib`, so no new dependency is added
either way. `app/ai/providers/voyage_embedding_provider.py`.

**Honesty note, exactly like the one that's applied to `AnthropicProvider`
since Phase 3: no live Voyage API key exists in this development/verification
environment. Real Voyage model quality was NOT tested.** What
was tested (unit tests, `tests/test_embedding_provider.py`): the request
is shaped correctly (URL, headers, JSON body), successful responses
parse correctly, and HTTP errors / network failures / malformed
responses all raise `EmbeddingProviderError` cleanly rather than
crashing. The actual embedding *quality* — whether Voyage really does
put "İngilizcemi geliştirmek istiyorum" and "I want to practice English"
close together in vector space — has not been observed in this
environment.

### FakeEmbeddingProvider

`app/ai/providers/fake_embedding_provider.py` — test-only (same rule as
`FakeAIProvider`: never constructed outside `tests/`, and in this
phase's Playwright verification harness, which is also not shipped
code). Uses topic-bucket vectors: any text mentioning "backend" markers
(English or Turkish) gets a near-identical vector regardless of
language, and unrelated topics get orthogonal vectors. This proves the
**retrieval pipeline** — storage, scoring, ranking, cross-lingual
matching — is correct, using controlled, deterministic input. **It does
not prove real-world Voyage model quality.** Both the automated test
suite's cross-language tests
(`tests/test_semantic_retrieval.py::test_turkish_memory_retrieved_by_english_query`
etc.) and this phase's Playwright browser verification use this fake
provider, and both are explicit about that distinction in their code
comments and in this document.

### HybridRelevanceScorer

`app/ai/relevance.py`:

```
final_score = semantic_weight   * semantic_similarity   (0.0 if no embedding provider)
            + keyword_weight    * keyword_overlap
            + importance_weight * importance
            + recency_weight    * recency_factor
            + access_weight     * access_frequency_factor
```

Default weights: semantic 0.35, keyword 0.25, importance 0.20, recency
0.10, access 0.10 — configurable via constructor arguments (not
environment variables; four or five tunable numbers don't need a second
configuration surface, and tests exercise custom weights directly). When
no `EmbeddingProvider` is configured, `semantic_weight` becomes `0.0`
and its share folds into `keyword_weight` — an honest redistribution,
not a fake semantic score built from keyword data (tested explicitly:
`test_no_embedding_provider_folds_semantic_weight_into_keyword`). A
superseded memory (see below) gets a `0.5` multiplier applied after the
weighted sum — still findable, ranked lower.

Implements the exact same `RelevanceScorer` protocol
`KeywordRelevanceScorer` does (`app/memory/relevance.py`) —
`MemoryService` doesn't know or care which kind it was given.

### Cross-language retrieval

The literal spec test cases, both passing with `FakeEmbeddingProvider`:

- Memory: *"İngilizcemi geliştirmek istiyorum."* → Query: *"I want to
  practice English."* → retrieves the Turkish memory.
- Memory: *"I prefer backend development."* → Query: *"Backend tarafına
  mı odaklanmalıyım?"* → retrieves the English memory.

No translation layer exists or is needed — the embedding model itself
(when a real one is configured) is what's multilingual; this project
never translates text, it only compares vectors.

### Deduplication vs. supersession — the important distinction

**Deduplication** (Phase 2.5, unchanged): "I like backend development"
said again as "I really enjoy backend programming" reinforces the same
memory (`difflib` textual similarity ≥ 0.85) rather than creating a
second row.

**Supersession** (new): "I prefer frontend development" followed later
by "I've realized I prefer backend development" is a *different* fact
replacing an old one — not a restatement. Detection is
**explicit-signal-based, not inferred from similarity**, and this
matters more than it might sound: "I prefer frontend" and "I prefer
backend" are about 90% textually similar by `difflib` (same structure,
one word different) — well above the dedup threshold — despite being
opposite in meaning. A similarity-only approach would have silently
reinforced the *old* preference. `RuleBasedExtractor` gained a small set
of explicit contradiction patterns ("I've realized I prefer...", "I've
changed my mind...", "my goal is now...") that flag `supersedes=True`;
the LLM extraction prompt asks for the same flag with the same
conservative instruction. `MemoryService.create_memory(...,
supersedes=True)` then **skips the dedup check entirely** for that call
(a real bug found and fixed during this phase's testing — see "A bug
found and fixed" below) and instead marks the most recently updated
memory of the same type as superseded.

Superseded memories are **never deleted or archived** — they stay fully
intact, retrievable, and visible in the Memory UI (as "Previous
preference"), just ranked lower by `HybridRelevanceScorer`'s 0.5
penalty and marked via `metadata["superseded_by_id"]` (reusing the
existing JSON metadata column, not a schema change).

Supersession is scoped to `preference` and `goal` types only —
`semantic`/`episodic` facts don't have the same "current value" concept.

### A bug found and fixed during this phase

**Dedup/supersession collision.** Initially, `create_memory` ran the
dedup check before the supersession logic regardless of the
`supersedes` flag. Since "I prefer frontend" and "I prefer backend" are
~90% textually similar, dedup fired first and silently reinforced the
*old* preference instead of creating the new authoritative one — the
exact failure mode the supersession feature exists to prevent, caught
by `test_superseded_memories_handled_correctly_in_conversation`. Fixed
by having `supersedes=True` skip the dedup check entirely, not just
deprioritize it.

**Secret-detection false positive.** The initial guard's "32+ character
unbroken alphanumeric string" pattern flagged an ordinary long test
string (`"x" * 1000`) as secret-shaped. Real secrets have character-class
diversity (mixed upper/lower/digits); a repeated character or ordinary
long word doesn't. Fixed by requiring genuine entropy
(`app/memory/privacy.py: _looks_like_high_entropy_token`), which also
raised the length threshold to 24 characters to further reduce
false-positive risk.

### Confidence

Distinguishes what the person actually said from what the AI is
guessing. Explicit statements ("remember that...", "my goal is...")
get confidence >= 0.75-0.8. The updated LLM extraction prompt
(`app/ai/prompt.py: build_extraction_prompt`) now gives the model
explicit confidence-calibration guidance: 0.9-1.0 for direct statements,
0.6-0.8 for clear-but-paraphrased, 0.3-0.5 for genuine inference — with
an explicit instruction never to mark an inference as high confidence
just because it seems likely true. Tested:
`tests/test_memory_confidence_importance.py`.

### Importance

Not every statement is equally worth remembering long-term. The
extractor's per-pattern importance weighting means "I ate pasta today"
(episodic, importance ~0.5) and "my goal is to become a backend
developer" (goal, importance ~0.65) are treated differently, and
`HybridRelevanceScorer`'s `importance_weight` term means this
measurably affects what surfaces in retrieval — tested directly
(`test_importance_affects_retrieval_ranking`).

### Privacy guard

`app/memory/privacy.py: looks_like_secret()` — a coarse safety net (per
its own docstring's caution: "not a security product"), not a
guarantee. Catches labeled secrets ("password:", "api_key=", "Bearer
...", `sk-...` shapes) and unlabeled high-entropy tokens (24+ characters
mixing upper/lower/digit case, the shape of a real API key or hash).
Deliberately does **not** flag long ordinary sentences, repeated
characters, or normal Turkish/English content — verified explicitly
(`tests/test_memory_privacy.py`) after the false-positive bug above was
found and fixed. A rejected memory raises `InvalidMemoryError`, which
`ConversationOrchestrator` now catches around the *entire* extraction
loop (previously only around response-time candidates — another small
gap closed this phase) so a secret-shaped statement never crashes the
conversation; it just doesn't become a memory.

### Working memory

`app/memory/working_memory.py`'s `WorkingMemory` gained `.goals()`,
`.preferences()`, and `.other_memories()` grouping methods — pure
presentation logic over the same `relevant_memories` list, no new
storage. **Still not persisted as a database table** (confirmed by a
structural test: `test_working_memory_not_persisted_as_table`) — it's a
computed snapshot assembled fresh every turn, same as it's been since
Phase 2.5.

### Context budget

Bounded, deterministic, and configurable — not "dump every memory into
every prompt." `AIContextBuilder` retrieves `max_relevant_memories`
(default 4) via `HybridRelevanceScorer` ranking, plus up to
`max_active_goals` (default 2) additional goal memories by importance
even when the current message doesn't share their keywords — because a
career goal should stay in mind even when a message doesn't literally
mention it, which is exactly the "I don't have to repeat myself"
scenario for goals specifically. This addition is itself bounded (never
unbounded — tested: `test_active_goals_bounded_by_max_active_goals`) and
additive to, not a replacement for, relevance-based retrieval.
`retrieve_relevant`'s `min_score` threshold (default 0.05) is what
actually excludes irrelevant memories from ever reaching the prompt.

### AIContext / prompt structure

`build_context_block` (`app/ai/prompt.py`) now produces clearly
labeled, separated sections instead of one flat paragraph:

```
CURRENT CONVERSATION
...
RELEVANT MEMORIES
...
ACTIVE GOALS
...
PREFERENCES
...  (marked "(older, since replaced)" if superseded)
RELATIONSHIP
...
EMOTIONAL STATE
...
TIME CONTEXT
...
TOOLS
...  (only present when tools are available or one just ran)
```

No internal database terminology (`memory_id`, `embedding`, "relevance
score") ever appears in what the model sees — tested directly
(`test_context_block_never_exposes_database_terminology`).

### Memory explanation

`MemoryService.explain_memory()` + `GET /api/memory/<id>/explain` — a
plain-language answer to "why do you remember this?", built entirely
from fields that already exist (`source`, `created_at`, `confidence`),
nothing new to maintain. Never mentions memory IDs, embeddings,
vectors, or database internals — tested directly
(`test_explanation_never_exposes_embedding_or_database_internals`). The
Memory UI's "Why do you remember this?" button calls this real endpoint
and shows loading/success/error states; nothing is invented client-side.

### Provider configuration

```
EMBEDDING_ENABLED=true
EMBEDDING_PROVIDER=voyage       # only supported value today
EMBEDDING_MODEL=voyage-3.5-lite
EMBEDDING_API_KEY=              # blank = keyword-only retrieval, no network calls attempted
```

Leaving `EMBEDDING_API_KEY` blank is a fully functional, honest
configuration — not a degraded error state.

### Privacy implications of external embeddings

If a real embedding provider is configured, **memory content is sent to
that external service** (Voyage AI) to be embedded — the same kind of
disclosure this project has made about `AnthropicProvider` since Phase
3. This is opt-in (blank `EMBEDDING_API_KEY` = nothing is ever sent
anywhere for embedding purposes) and applies only to memory *content*
being embedded, never to the person's full conversation history, tool
activity, or account data. The secret-content guard
(`app/memory/privacy.py`) runs *before* embedding generation, so
credential-shaped content is rejected before it would ever reach an
external API, not just before it's stored.

### Frontend: Memory UI

`memory.js` cards now show a type icon+label (💜 Preference, 🎯 Goal, 🧠
Fact, 📅 Event), a plain-language confidence label ("High confidence" /
"Moderate confidence" / "Low confidence" — never a raw 0.0-1.0 number),
and — for superseded memories — a "Previous preference/goal" note with
subdued (not hidden, not alarming) styling: reduced opacity, a muted
background, visible in the same list as active memories, per the
product's own "preserve history, don't hide it" stance. A "Why do you
remember this?" button calls the real explain endpoint with loading/
success/error states and toggles the explanation open/closed. No
embeddings, vectors, dimensions, provider names, or database IDs appear
anywhere in the normal UI — verified in the Playwright pass by asserting
"embedding" and "cosine" never appear anywhere in the rendered memory
list or explanation text.

Chat itself is intentionally unchanged in how it *feels* — memory
influences responses invisibly through better context, the same way it
has since Phase 3. No "memory retrieved" notification appears per
message; that would work against the actual goal ("Lumi remembers me,"
not "I am managing a vector database").

### Verification

**Backend: 358/358 tests passing** (357 reported approved baseline + 1
additional regression test — `test_deleting_memory_removes_its_embedding_too`
— added and reported here, not silently included). Deleting a memory
deletes its embedding together automatically, since `embedding_json` is
a column on the same row, not a separate table — no orphaned embedding
data is structurally possible, and this is now asserted directly rather
than left implicit.

**Real browser (Playwright + actual Chromium): 30/30 checks passed**,
zero console errors, zero page errors, zero failed or 5xx requests.
Covered: boot with no game-mechanic elements present, both
cross-language memory scenarios from the spec (via
`FakeEmbeddingProvider`, disclosed as such), memory card rendering
(type/confidence labels, no technical leakage), the explain interaction
(open, content, close), a real supersession note rendering correctly on
the first attempt, single and bulk memory deletion, full Phase 6
regression (browser/timer/file-search tools, Focus Session, Reset Lumi,
Forget Everything, dark/light mode, English practice mode), and
responsive layout at both desktop and mobile viewport widths for Home,
Chat, Memory, and Settings.

**Real Voyage test: NO.** **Real Anthropic test: NO.** No live API key
for either service exists in this environment. Both providers'
request/response handling is unit-tested with mocked HTTP; neither
provider's actual model output has been observed here.

## Phase 8: Desktop companion

Lumi can now run as a Windows desktop application — a real window with a
tray icon, a global hotkey, and desktop notifications — while the exact
same `python run.py` web version continues to work completely unchanged.
This section documents the architecture, the technology decision, and —
critically — exactly what could and could not be verified in this
Linux development sandbox versus what genuinely requires Windows.

### Why pywebview

Evaluated against Electron and Tauri, both rejected for reasons specific
to this project rather than general preference:

- **Electron** bundles an entire Chromium + Node.js runtime — hundreds of
  MB, a second language/toolchain (JavaScript backend logic would either
  duplicate the Python core or require an IPC bridge to it), and directly
  contradicts this project's repeated "lightweight, no unnecessary
  dependencies" principle from every prior phase.
- **Tauri** is lighter than Electron but requires a Rust toolchain and a
  separate build/packaging pipeline — real overhead for a Python-centric
  project with no existing Rust code, for a phase that explicitly says
  "do not sacrifice architecture just to produce an .exe prematurely."
- **pywebview** uses the operating system's *native* webview — WebView2
  on Windows 10/11, which ships with Windows itself, no separate runtime
  to bundle. It's pure Python, it directly loads a URL, and that URL can
  be the *exact* Flask app the web version already serves. Zero frontend
  duplication: the desktop window and the browser tab render the
  identical HTML/CSS/JS.

Paired with `pystray` (tray icon — lightweight, uses the native
platform backend, win32 on Windows via `pywin32`), `keyboard` (global
hotkey — pure Python, standard choice for exactly this use case on
Windows), and `plyer` (cross-platform notifications, backed by Windows
Toast notifications on Windows). All four together are still a small
dependency footprint compared to either alternative, and every one of
them is optional — see "Desktop dependencies" below.

### Architecture

```
Windows Desktop Shell (desktop/)
        |
        v
Lumi Application (AppLifecycle — desktop/app_lifecycle.py)
        |
        v
Existing Flask app (app.create_app() — UNMODIFIED)
        |
        v
AI / Memory / Tools (UNCHANGED from Phase 7)
```

```
desktop/
├── config.py            # desktop-only settings (port, hotkey, notifications) — separate from app.config
├── server_runner.py       # starts the EXISTING app.create_app() in a background thread, 127.0.0.1-only
├── tray.py                  # pystray wrapper — lazy import, fully guarded
├── hotkey.py                  # keyboard wrapper — lazy import, fully guarded
├── notifications.py             # plyer wrapper — fully guarded
├── timer_watcher.py                # observes the EXISTING TimerService, never duplicates timer state
└── app_lifecycle.py                  # the only place all of the above are wired together

run_desktop.py    # additional entry point — run.py is completely untouched and still works
```

**Nothing in `desktop/` contains memory, AI, emotion, relationship, or
tool-execution logic.** `ServerRunner.start()` calls the identical
`app.create_app()` factory `run.py` calls; `TimerWatcher` only ever
*reads* from `TimerService` (plus one new minimal read method,
`get_timer()` — see below); every conversation, memory, and tool call
from the desktop window goes through the exact same
`ConversationOrchestrator` / `ToolRegistry` / `MemoryService` a browser
tab would. A conversation started from the desktop window is the same
conversation the web version would see, because it's the same database,
the same running Flask app, the same everything — just a second window
pointed at it.

### Web vs. desktop launch

```bash
python run.py            # web version — unchanged, always available
python run_desktop.py    # desktop version — additional, opt-in
```

Both use the identical `app.create_app()`. Running `run.py` never
imports anything under `desktop/`; the reverse isn't true (the desktop
entry point imports and starts the Flask app internally), which is
exactly the intended one-way dependency — the web app must never become
dependent on desktop-only, Windows-leaning packages.

### Window behavior: close → hide, tray Exit → terminate

Closing the window does **not** quit Lumi — `AppLifecycle._on_window_closing`
intercepts the close event, calls `window.hide()`, and returns `False`
(pywebview's signal to cancel the close). The window reappears via the
tray's "Open Lumi" item or the global hotkey. Only the tray's "❌ Exit
Lumi" item calls `AppLifecycle.shutdown()`, which unregisters the
hotkey, stops the timer watcher, stops the tray icon, and destroys the
window, in that order — each step independently guarded so one failing
doesn't prevent the rest from running. Verified directly (mocked
window/tray/hotkey objects, real method-call assertions):
`tests/test_desktop_lifecycle.py`.

### System tray

Menu: 🌙 Open Lumi · 💬 Chat with Lumi · ⏱ Active Timers · ⚙ Settings ·
❌ Exit Lumi. Every item calls a real handler — "Chat"/"Timers"/"Settings"
show the window and navigate it to that view via
`window.evaluate_js("location.hash = '...'")`, reusing the exact
hash-navigation pattern already used elsewhere in the frontend (Home's
assistant quick-actions), not a new navigation mechanism. No placeholder
items.

`pystray` is imported lazily, inside `TrayManager.start()`, not at
module load time — confirmed necessary during this project's own
development: `pystray` fails to import at all without a GTK backend
present, and a top-level import would have crashed the entire `desktop`
package on any system without one, before the rest of the desktop shell
(server, window) ever got a chance to run.

### Global hotkey

Default `Ctrl+Shift+L`, configurable via `DESKTOP_HOTKEY`. If the window
is hidden, shows and focuses it; if already visible, focuses the chat
input via a small additive frontend hook
(`window.lumiDesktop.focusChat()` in `app.js` — inert for web users,
only ever called via `evaluate_js` from the desktop shell). Registration
is wrapped in `HotkeyManager.register()`, which raises a catchable
`HotkeyUnavailableError` on failure (permissions, unsupported platform)
rather than crashing Lumi — `keyboard` is well known to need elevated
permissions on Linux, and this was **confirmed for real** during this
project's own verification (see below), not just handled defensively in
theory.

### Notifications

Used only for one meaningful event: a timer completing. `TimerWatcher`
polls the *existing* `TimerService.list_active_timers()` (a real method
from Phase 6, not a new one) every `DESKTOP_TIMER_POLL_SECONDS` (default
5) and tracks which timer ids were active on the previous poll; when one
drops out, it looks that timer up directly
(`TimerService.get_timer()` — new, minimal, read-only, added specifically
so the desktop layer could distinguish "completed" from "cancelled"
without adding a second notion of timer state) and fires exactly one
notification, only if the timer genuinely completed. A cancelled timer
never triggers a notification. No synthetic/demo reminders exist
anywhere in this codebase.

### Localhost security

`desktop/server_runner.py`'s `HOST` constant is `"127.0.0.1"`, hardcoded
— not read from config, not read from environment, not overridable by
any `.env` value. `DesktopConfig` doesn't even expose a `host` field
that reads from `os.environ` (every other field does; `host` deliberately
doesn't) — there's no way to accidentally expose Lumi to the LAN via a
misconfigured `.env`. `find_available_port()` verifies each candidate
port by actually binding a throwaway socket to it (the only reliable way
to know a port is free), retrying up to 20 times before raising a clear
`PortUnavailableError` rather than hanging or silently picking a
possibly-wrong port.

### Desktop dependencies

Kept in a **separate** file, `requirements-desktop.txt`, not merged into
`requirements.txt` — plain web usage (`python run.py`) never needs
`pywebview`/`pystray`/`keyboard`/`plyer`/`Pillow` installed at all, which
is what keeps the web-only install light, per the "web app must keep
working, backend must not become Windows-only" requirement.

```bash
pip install -r requirements-desktop.txt   # includes requirements.txt too
python run_desktop.py
```

### Desktop configuration

```
DESKTOP_PORT=5000                  # falls back to a free nearby port automatically if taken
DESKTOP_HOTKEY=ctrl+shift+l
DESKTOP_NOTIFICATIONS_ENABLED=true
DESKTOP_START_MINIMIZED=false
DESKTOP_WINDOW_WIDTH=420
DESKTOP_WINDOW_HEIGHT=720
DESKTOP_TIMER_POLL_SECONDS=5
```

No "Start with Windows" setting exists yet — deliberately deferred per
the spec's own instruction not to build settings ahead of real
functionality; it's a reasonable Phase 9+ addition once installer
packaging is actually evaluated.

### A real bug found and fixed during this phase

`DesktopConfig`'s dataclass fields originally used bare default
expressions (`port: int = int(os.environ.get("DESKTOP_PORT", ...))`),
which Python evaluates exactly **once, at class-definition time** (module
import) — the same class of bug already fixed once before in
`app/memory/lifecycle.py` during Phase 2.5. A test written specifically
to verify env-var configurability
(`test_port_configurable_via_env`, monkeypatching the environment then
constructing a fresh `DesktopConfig()`) caught it immediately: the
monkeypatched value was silently ignored. Fixed using
`field(default_factory=lambda: ...)` for every environment-derived
field, which correctly re-reads the environment on every instantiation.
`app/config.py`'s `Config` class has the same latent pattern but was not
touched in this phase — it has never been observed to cause an actual
runtime problem (environment variables are set before the process
starts in normal usage, and its own tests always pass values directly
rather than relying on post-import monkeypatching), and fixing
unrelated, previously-untested Phase 1 code was out of scope for this
phase's actual task.

### Verification — what was genuinely tested vs. what requires Windows

**Backend: 418/418 tests passing** (358 Phase 7 baseline + 60 new
desktop-logic tests, covering config, port-conflict handling with real
socket binding, tray/hotkey/notification failure paths via mocking the
underlying OS libraries, `TimerWatcher`'s completion-vs-cancellation
detection against a real `TimerService` and real SQLite DB, and
lifecycle shutdown ordering/idempotency).

**Real browser (Playwright + actual Chromium) web regression: 14/14
checks passed**, zero console errors, zero page errors, zero failed or
5xx requests — confirms the Phase 8 desktop additions did not affect the
web application in any way: Turkish/English chat, memory cards with
confidence labels, memory explanation, all three tools (browser/timer/
file-search), Focus Session creating a real observable timer, Reset
Lumi, Forget Everything, dark/light mode.

**Real (not simulated) desktop verification performed in this Linux
sandbox, using Xvfb as a virtual display:**

- ✅ **`desktop.config.get_desktop_config()` loads correctly** — real.
- ✅ **`ServerRunner` starts the actual existing Flask app**, binds to
  `127.0.0.1` only, and a real HTTP request against it returns the
  actual Lumi frontend HTML (`<title>Lumi</title>`, `id="view-home"`
  present) — proving the desktop shell would load the *exact same*
  frontend the web version serves, because it is the same served page.
- ✅ **`TimerWatcher` starts and stops cleanly** against the real running
  app's database.
- ✅ **`webview.create_window()` succeeds** (creates the window object).
- ❌ **`webview.start()` fails** with a clean, informative
  `WebViewException: You must have either QT or GTK with Python
  extensions installed in order to use pywebview.` This sandbox has
  GTK3's Python bindings only partially installable (a package-mirror
  sync issue independently confirmed — `libjavascriptcoregtk-4.1-0` and
  the WebKit2GTK GObject-introspection bindings 404'd from
  `security.ubuntu.com` during a live install attempt) and no Qt
  bindings at all. **This is a genuine environment limitation, not a
  code defect** — the actual window-rendering step requires a real
  desktop compositor with a working WebKit2GTK or Qt+WebEngine install,
  which this headless sandbox does not have. On real Windows, WebView2
  ships with the OS, so this specific failure mode would not occur
  there.
- ✅ **Hotkey registration attempted for real (not mocked)** — failed
  with a clean, caught `HotkeyUnavailableError` (the `keyboard` library
  needs elevated permissions on Linux, which this sandbox process
  doesn't have), proving the graceful-degradation path works under a
  *real* failure, not just a simulated one in a unit test.
- ✅ **Tray start attempted for real** — failed with a clean, caught
  `TrayUnavailableError: Namespace Gtk not available`, same real
  verification of the degradation path.
- ✅ **Notification attempted for real** — `plyer`'s Linux backend threw
  a real `DBusException` internally (no session bus / notification
  daemon available in this sandbox); `NotificationManager.notify()`
  caught it and returned `False` cleanly, exactly as designed, with
  nothing propagating to the caller.

**Not tested — requires Windows** (stated plainly, not glossed over):

- Windows system tray — visual appearance, click behavior, icon
  rendering in the actual Windows notification area
- Windows global hotkey behavior — real system-wide key interception
  outside the application, Windows' own hotkey-conflict handling
- Windows native (Toast) notifications — actual visual appearance,
  click-through behavior, Windows Action Center integration
- Windows WebView2 behavior — actual window rendering, the real
  frontend running inside a real WebView2 control, resizing/DPI
  behavior, window chrome appearance
- Windows startup integration ("Start with Windows") — not implemented
  in this phase at all, so also not applicable to test
- Windows packaging / `.exe` build — not attempted; no installer or
  PyInstaller/similar packaging was built or tested in this phase
- Windows `.exe` execution — not applicable, since no `.exe` was built

### Known limitations after this phase

- Every Windows-specific item listed immediately above.
- `webview.start()` itself cannot be exercised end-to-end in this
  environment (see verification section) — the window-*creation* call,
  the underlying server, and every non-rendering desktop component were
  verified for real; the actual rendered-window step was not, for the
  documented environment reason.
- No installer/packaging exists yet — `python run_desktop.py` is the
  only supported desktop launch method for this phase, exactly as
  scoped ("a Python-based development launch is acceptable" for Phase
  8).
- `DESKTOP_START_MINIMIZED` and other desktop settings exist in config
  but have not been exercised through a real rendered window in this
  environment for the same reason.

## Phase 9: Computer agent + permission system

Lumi can now do real, meaningful things on the person's own computer —
open applications, open files, move files, rename files — while staying
inside the exact security boundaries this project has maintained since
Phase 6. This is the phase where "personal AI assistant" stopped being
mostly conversation and started being genuinely useful hands, gated by
a real permission system rather than trust alone.

### Architecture

```
User
  |
  v
Conversation (ConversationOrchestrator)
  |
  v
AIContext (includes tool descriptions + risk annotations)
  |
  v
AI Provider  ->  ToolCallRequest {tool, arguments}
  |
  v
ToolRegistry.validate()          <- structural + schema validation, no execution yet
  |
  v
risk_level.requires_confirmation?
  |
  +-- LOW  -> ToolRegistry.validate_and_execute()  (Phase 6 behavior, unchanged)
  |
  +-- MEDIUM/HIGH -> PermissionManager.create_request()
                        |
                        v
                    PermissionRequest stored (token, tool, arguments frozen)
                        |
                        v
                    frontend shows a confirmation card
                        |
                        v
                    person clicks Allow or Cancel
                        |
                        v
                    PermissionManager.approve(token) / .deny(token)
                        |
                        v
                    (approve only) ToolRegistry.validate_and_execute()
                                    using the EXACT stored tool + arguments
  |
  v
ToolResult
  |
  v
AI (second call, given the friendly result summary)
  |
  v
Natural language response
```

`ToolRegistry` remains the single hard execution boundary, exactly as it
has since Phase 6 — nothing new bypasses it. `PermissionManager` is the
one new boundary layered in front of it for medium/high-risk actions;
it's an additional gate, not a replacement for `ToolRegistry`'s own
validation.

### The four new tools

**`application.open`** (LOW risk) — opens an application chosen from a
small, fixed, server-side allowlist (`app/tools/application_registry.py`:
`vscode`, `chrome`, `edge`, `notepad`, `calculator`, `explorer`). The AI
can only supply one of these exact keys — enforced by the input schema's
`enum` before the tool code ever runs, so there is no argument shape
through which an arbitrary executable path or command string could
reach a process launch. Resolution order per key: an `APP_PATH_<KEY>`
environment override (if the file actually exists), then
platform-appropriate default candidates, then `shutil.which()`. If
nothing resolves, the tool returns a friendly `"I couldn't find
{app} on this computer"` — it never crashes and never guesses. Launch
mechanism: `os.startfile()` on Windows (the same mechanism Windows
Explorer itself uses to open an application — not a shell), or
`subprocess.Popen([path], shell=False)` elsewhere (this project's own
Linux dev/test verification only).

**`file.open`** (LOW risk) — opens a specific file with its OS default
handler (a PDF opens in the default PDF viewer). Reuses the exact same
allowlisted-root, realpath-resolved, symlink-safe path model
`file.search` has used since Phase 6 (see "Shared filesystem safety"
below) — the `path` argument is expected to be either a path a prior
`file.search` call already returned, or a relative filename within the
given root, and either way is re-resolved and re-verified here, never
trusted as-is.

**`file.move`** (MEDIUM risk) — moves a file between allowlisted roots.
Never overwrites an existing file at the destination (returns a clear
failure instead). This is the first tool in the project that's
genuinely destructive-adjacent, which is exactly why it's gated behind
the permission system rather than auto-executing.

**`file.rename`** (MEDIUM risk) — renames a file within its existing
root. The new name is validated to contain no path separators (so a
"rename" can't be used to smuggle a relocation), and the resolved
destination is re-verified to stay inside the same root.

**Deliberately not implemented this phase, per explicit instruction:**
`file.delete` and any form of permanent or recycle-bin deletion. The AI
is instructed (see the updated system prompt) to say plainly "I can't do
that yet" rather than invent a delete capability if asked — destructive
operations wait for a future phase, after this permission architecture
has been proven in real use.

### Shared filesystem safety

`app/tools/filesystem_safety.py` — extracted from `FileSearchTool`
during this phase (refactored without changing any of `file.search`'s
existing behavior; all its Phase 6 tests still pass unmodified) so
`file.open`/`file.move`/`file.rename` reuse the *identical* security
model rather than three slightly-different reimplementations of the
same allowlist logic:

- A root is always chosen from a fixed set of known *keys*
  (`"downloads"`, `"documents"`) resolved server-side from
  `Path.home()` — the AI never supplies a raw filesystem path as a root.
- Every candidate path — whether typed by the AI or copied from a prior
  tool result — is resolved with `os.path.realpath()` and checked to
  stay inside its allowed root's real path. This blocks both
  `..`-style traversal and symlink escapes (a symlink placed inside an
  allowed folder pointing outside it does not leak its target, because
  the check compares *real*, resolved paths).
- Destination filenames (for move/rename) are checked to contain no
  path separators at all, closing off "rename to `../../elsewhere/x`"
  as an escape route distinct from the path-traversal check above.

### PermissionManager: the security-critical core

`app/permissions/` — `models.py` (domain shapes: `PermissionRequest`,
typed exceptions), `store.py` (DB-backed CRUD via a new
`PermissionRequestModel`, following the exact pattern `TimerModel`
already established), `policy.py` (a deliberately thin, centralized
"does this risk level need confirmation" function — today it's a
one-line wrapper around `RiskLevel.requires_confirmation`, kept as its
own named module so future policy evolution has one obvious place to
live rather than being scattered across tools), `manager.py` (the
actual approve/deny logic).

**Security properties, each backed by a real test, not just a design
intention:**

- **Tokens are cryptographically random**
  (`secrets.token_urlsafe(32)`), not sequential or guessable —
  `test_generate_token_is_long_and_random` confirms zero collisions
  across 100 generations and a minimum length.
- **Approval only ever accepts a token — structurally, not just by
  convention.** `PermissionManager.approve(token, user_id)` has no
  `tool_name` or `arguments` parameter at all —
  `test_approve_modified_arguments_rejected` asserts this via
  `inspect.signature`, so a future edit that accidentally added such a
  parameter would fail a test immediately. At the HTTP layer,
  `test_approve_endpoint_ignores_any_request_body` goes further: it
  sends a real adversarial JSON body trying to redirect an approved
  rename onto a *different* file, and confirms the original file was
  renamed while the file only named in the adversarial body was never
  touched — the approve route doesn't even call `request.get_json()`.
- **One-time use.** A token can be approved or denied exactly once;
  either path immediately and atomically marks it resolved. Reusing a
  token — approve-then-approve, approve-then-deny, or deny-then-approve
  — is rejected with `PermissionAlreadyResolvedError` (`409` at the
  HTTP layer).
- **Expiration.** Requests expire 5 minutes after creation by default
  (`DEFAULT_EXPIRY_MINUTES` in `store.py`), checked lazily on read —
  same pattern `TimerService` already used for timer completion, no new
  background-sweeper process introduced. An expired token is rejected
  with `PermissionExpiredError` (`410`) and can never be approved,
  even if somehow re-presented before the lazy check runs (the atomic
  "only act on a still-pending row" check in `store.py` covers this).
- **Per-user scoping**, matching the pattern every other service in
  this project already uses (`MemoryService`, `ConversationService`,
  etc.) — a token issued for one `user_id` cannot be approved under a
  different one, even though this is currently a single-user
  (`"local"`) app; defense in depth for whenever multi-user support
  might exist.
- **Frozen argument snapshot.** Arguments are validated once, at
  request-creation time, and stored as JSON. Approval never re-reads
  arguments from anywhere except that stored snapshot.

### A real bug found and fixed during this phase's own verification

Several of this phase's own tests initially relied on the development
sandbox's real home directory happening to have `Downloads`/`Documents`
folders — they passed when those folders existed and broke the moment
routine cleanup removed them. This is exactly the kind of
environment-dependent flakiness a good test suite shouldn't have. Fixed
by giving every filesystem-tool test its own explicit, `tmp_path`-based
sandbox via `AllowedRoot` overrides — the same pattern `file.search`'s
own Phase 6 tests already used correctly, now applied consistently
everywhere in this phase's new tests too.

A second, smaller bug: `sendWithThinkingState`'s `finally` block in
`chat.js` unconditionally called `inputEl.focus()` after every message
— including right after a permission card had just deliberately moved
focus to its Allow button. The chat input was silently stealing
keyboard focus back from the button that matters most (the one that
authorizes a real action on the person's computer), breaking keyboard
navigation. Caught by real Playwright keyboard-focus verification, not
assumed to work — fixed by skipping that auto-refocus specifically when
a permission card was just shown.

### AI prompt changes

The system prompt (`app/ai/prompt.py`) now: lists each tool's risk
level via `ToolRegistry.describe_for_prompt()`'s
`[needs the person's permission first]` annotation, explicitly tells
the model that requesting a medium/high-risk tool does **not** mean it
ran yet, and explicitly instructs it never to invent a capability that
doesn't exist (e.g. if asked to delete something, say plainly "I can't
do that yet" rather than hallucinate a delete tool or claim an action
succeeded before the actual result is known).

### Frontend: permission card

A confirmation card renders inline in Chat whenever the backend response
includes `permission_required` — plain-language summary ("Move
report.pdf from downloads to documents"), a note that the action is
real, and Allow/Cancel buttons. Uses the exact same surface/accent/
radius CSS custom properties every other card in the app already uses,
so light mode, dark mode, and the overall visual language come for free
rather than needing a parallel style. The Allow button receives keyboard
focus automatically when the card appears (verified via real Playwright
`document.activeElement` inspection, not assumed) and both buttons have
visible `:focus-visible` outlines. `prefers-reduced-motion` and the
app's own reduced-motion setting both disable the card's entrance
animation.

Clicking Allow or Cancel calls the real backend endpoints
(`POST /api/conversation/permission/<token>/approve` or `.../deny`) —
only the token is ever sent, matching the backend's own "only a token,
never arguments" contract. The result renders through the exact same
rendering path (`renderOrchestratorResult`) a normal immediate tool
response does, so approving a permission looks and feels identical to
any other tool response, just delayed by however long the person took
to decide.

### Desktop integration

No new desktop-specific tool or permission code exists — verified
directly by grepping `desktop/` for any reference to `ToolRegistry`,
`PermissionManager`, or any tool name, which returns nothing. The
desktop shell (`desktop/server_runner.py`) starts the exact same
`app.create_app()` the web version uses; `ToolRegistry` and
`PermissionManager` are constructed fresh per HTTP request by the same
Flask routes either interface talks to. A permission card approved from
the desktop window executes through the identical code path a browser
tab would use, because it's the same running Flask app either way.

### Verification

**Backend: 503/503 tests passing** (came from the previous
502-test-approved baseline; net +1 after fixing the two environment-
dependent test bugs described above and adding one new adversarial-
redirect test — the math: -0 removed, +1 net new
(`test_approve_endpoint_ignores_any_request_body`), several existing
tests repaired to no longer depend on the real filesystem).

**Real browser (Playwright + actual Chromium): 23/23 checks passed**,
zero console errors, zero page errors, zero failed or 5xx requests.
Covered: Turkish/English chat, LOW-risk tools executing immediately
with no permission card, MEDIUM-risk tools showing a permission card
instead of executing, the card's summary correctly naming the exact
file and destination, keyboard focus landing on Allow automatically,
the card rendering correctly in both dark and light mode, the full
Allow flow (card resolves, tool activity appears, natural-language
reply appears, zero raw JSON), the full Cancel flow (Lumi explains the
cancellation naturally), a resolved card losing its Allow/Cancel
buttons so it can't be re-clicked, Timer/File-Search/Memory/semantic-
memory still working, Reset Lumi and Forget Everything, and responsive
mobile layout.

**Desktop verification, honestly scoped to what this Linux sandbox can
actually confirm** (same limitations as Phase 8, unchanged by this
phase): the desktop entry point still initializes correctly — config
loads, the real Flask app starts and binds to `127.0.0.1`, and a real
HTTP fetch of the desktop-served frontend succeeds — because none of
Phase 9's changes touched `desktop/` at all. **Not tested — requires
Windows:** everything already listed as untestable in the Phase 8
section (system tray, global hotkey, native notifications, WebView2
rendering, startup integration, packaging) remains untested for the
same reasons; Phase 9 adds no new Windows-specific surface beyond
those, since the new tools' Windows code paths (`os.startfile`,
Windows application paths in `application_registry.py`) were reviewed
but not executed on real Windows hardware.

**Security audit: fully clean.** No `eval`/`exec`/`os.system`/
`os.popen`/`shell=True` anywhere in `app/` or `desktop/`. Every
`subprocess` call is list-form with `shell=False`, confined to exactly
the two tools that need OS-level launch capability
(`application_launcher.py`, `file_open.py`). Confirmed structurally (not
just by convention) that: the AI cannot execute arbitrary commands (it
can only name one of a fixed set of registered tools); cannot supply an
arbitrary executable path (application keys are enum-validated against
a server-side allowlist); cannot supply an arbitrary filesystem path
(every path goes through `filesystem_safety.py`'s realpath-prefix
check); `ToolRegistry` remains the only execution boundary;
`PermissionManager` is the only approval boundary, and its `approve()`
method structurally cannot accept a redirected tool or arguments.

### Example natural-language commands (what now genuinely works, given a real AI provider)

- *"Lumi, open VS Code."* / *"Open Chrome."* / *"Notepad'ı aç."* → `application.open`, executes immediately (LOW risk).
- *"Open the PDF you found."* (after a `file.search` call) → `file.open`, executes immediately.
- *"Move this file to Documents."* / *"Bu dosyayı Belgeler'e taşı."* → `file.move`, shows a permission card first.
- *"Rename this to portfolio-final.pdf."* → `file.rename`, shows a permission card first.
- *"Delete this folder."* → Lumi explains plainly that she can't do that yet — no invented capability.

### Known limitations after this phase

- Every Windows-specific item still listed as untested in the Phase 8
  section, now also covering the new tools' Windows code paths.
- No multi-step tool chaining exists — one tool call per conversation
  turn, exactly as scoped ("do not create a general-purpose autonomous
  loop").
- `HIGH` risk level exists in the type system and is handled by the
  exact same confirmation flow as `MEDIUM`, but no tool currently uses
  it — reserved for genuinely more dangerous future actions (the phase
  spec's own example: deletion) once that's actually built.
- Real Anthropic tool-selection judgment for these four new tools is
  unverified in this environment (no live API key) — the same
  limitation documented since Phase 6, now applying to a larger tool
  set.
- The application allowlist (`app/tools/application_registry.py`) is
  intentionally small (6 apps) — expanding it is a simple, low-risk
  future addition, not an architectural change.

## Phase 10: Multi-provider AI — Gemini support

Lumi can now run on Google Gemini as well as Anthropic — chosen via one
config value, with zero orchestration changes, because the provider
abstraction built since Phase 3 turned out to need exactly nothing new
to support a second real vendor.

### Architecture (confirmed by audit before writing any code)

Before implementing anything, this phase started by reading
`app/ai/provider.py`, `app/ai/factory.py`, `AnthropicProvider`,
`AIContext`, `app/ai/prompt.py`, `app/ai/response.py`, and
`ConversationOrchestrator` end to end. What that audit found: the
`AIProvider` Protocol (`generate_response(context) -> LumiAIResponse`,
`extract_memories(text) -> List[ExtractedMemoryCandidate]`), the prompt
builders, and the response validator were *already* fully
provider-agnostic — nothing about them assumed Anthropic specifically.
`system_routes.py`'s `/api/system/info` endpoint already reported
`primary.name` generically, so the Settings UI needed zero code changes
to correctly show "Talking with gemini." the moment a `GeminiProvider`
instance existed. The only genuinely new code this phase needed was the
provider itself and its factory wiring.

```
Lumi
 └── AI Provider abstraction (app/ai/provider.py — unchanged since Phase 3)
       ├── AnthropicProvider   (unchanged)
       └── GeminiProvider      (new this phase)
```

`ConversationOrchestrator` contains, and has always contained, zero
provider-name branching — verified by a test that reads the
orchestrator's own source with `inspect.getsource()` and asserts
`"anthropic"` and `"gemini"` never appear in it as string comparisons.
Both providers, and `FakeAIProvider`, are proven interchangeable by a
test that runs the literal same orchestrator instance against all three
in sequence within one conversation.

### The architecture decision that matters most here

`GeminiProvider` does **not** use Gemini's native function-calling
feature (the `tools`/`functionDeclarations` request fields, or the
`functionCall` response field). It reuses the *exact same*
prompted-JSON-in-plain-text protocol `AnthropicProvider` already
uses — the shared system prompt (`app/ai/prompt.py`, unchanged, used by
both providers with zero modification) instructs the model to respond
with a JSON object matching `LumiAIResponse`'s shape, including a
`tool_call` field, and the existing `parse_llm_output_to_response()`
parses Gemini's output exactly as it would Anthropic's.

This was a deliberate choice, not a workaround. Using two structurally
different tool-calling mechanisms (Anthropic's prompted-JSON vs.
Gemini's native function-calling) would mean two different
response-shape-to-`LumiAIResponse` translation paths — exactly the kind
of "provider-specific JSON leaking downstream" this phase's own
requirements warned against. One shared protocol that two providers
both speak keeps "the rest of Lumi must not need to know which provider
generated the response" true in the strongest possible sense: there
isn't even a second code path in `response.py` to keep in sync.

### Why `urllib`, not the official SDK

Compared directly, as instructed, before choosing:

- **A) `google-genai` SDK** — official, well-maintained, but a real new
  dependency (and its own transitive dependencies) for what this
  project needs from it: one JSON-in/JSON-out POST per conversational
  turn. Would also mean two different HTTP-calling conventions living
  side by side (the SDK for Gemini, raw `urllib` for Anthropic) for no
  functional benefit.
- **B) Direct HTTPS via `urllib`** (chosen) — Gemini's REST API
  (`generateContent`) is simple enough that this project's existing
  `AnthropicProvider` pattern extends directly: same request-building
  approach, same error-handling categories, same "no SDK" dependency
  philosophy this project has held since Phase 3. Confirmed via the
  official REST reference and current documentation that this endpoint
  is simple, stable, and — despite Google's newer "Interactions API"
  being recommended for new projects as of mid-2026 — `generateContent`
  "remains fully supported," so there's no near-term deprecation risk
  in choosing the simpler, already-proven-pattern option.

`GeminiProvider` needed zero new dependencies — confirmed by
`requirements.txt` being unchanged by this phase.

### Model selection

`gemini-3.5-flash-lite` — researched, not assumed, at implementation
time. Confirmed to support function calling and structured output, and
to be Google's current generally-available (GA, shipped July 2026)
budget tier: positioned for "high-volume agentic tasks" with the lowest
cost/latency in the Gemini 3.5 family. This is the same role Haiku
plays for `AnthropicProvider` — a short conversational reply for a
personal companion is not a reasoning-heavy task, so latency and cost
matter more here than maximum capability. Configurable via
`GEMINI_MODEL` regardless, same as `AI_MODEL` for Anthropic.

### Configuration

```
AI_ENABLED=true
AI_PROVIDER=anthropic          # or: gemini

AI_MODEL=claude-haiku-4-5-20251001    # only read when AI_PROVIDER=anthropic
AI_API_KEY=                            # only read when AI_PROVIDER=anthropic

GEMINI_MODEL=gemini-3.5-flash-lite    # only read when AI_PROVIDER=gemini
GEMINI_API_KEY=                        # only read when AI_PROVIDER=gemini

AI_TEMPERATURE=0.8
AI_MAX_TOKENS=400
```

Each provider has its own independently-configured key —
`AI_PROVIDER=gemini` never requires `AI_API_KEY` (Anthropic's key) to be
set, and switching back to `AI_PROVIDER=anthropic` never requires
`GEMINI_API_KEY` to be cleared. `app/ai/factory.py`'s key-presence check
happens *inside* each provider's own branch, not once against a single
generic key the way Phase 3 originally structured it — this is the
concrete mechanism behind that independence, and it's directly tested
(`tests/test_ai_factory.py`: both-keys-present-only-selected-used,
switching-providers-without-clearing-the-other-key,
zero-config-startup-still-works).

**Getting a Gemini API key:** visit
[aistudio.google.com/apikey](https://aistudio.google.com/apikey/), which
was confirmed as the current official key-issuance page at
implementation time.

### A real bug found and fixed during this phase

`Config` (`app/config.py`) used bare `= os.environ.get(...)` default
expressions — evaluated exactly once, at class-definition time, not
per-instantiation. This is the *third* time this exact bug class has
appeared in this project (first: `app/memory/lifecycle.py`, Phase 2.5;
second: `desktop/config.py`, Phase 8) — fixed proactively this time,
before it could cause a fourth occurrence, using the same
`field(default_factory=...)` pattern established in both prior fixes.
This was necessary work, not incidental cleanup: reliably testing that
`AI_PROVIDER=gemini` doesn't require `AI_API_KEY` requires constructing
a fresh `Config` per test scenario with different environment values,
which the old bare-default pattern couldn't support correctly.

### Fallback behavior

Unchanged from Phase 3/6, and explicitly tested for Gemini specifically:
a `GeminiProviderError`-raising failure (bad key, rate limit, timeout,
malformed response) is caught by `ConversationOrchestrator` exactly the
same way an Anthropic failure is — no Gemini-specific error handling
exists in the orchestrator, because none is needed
(`test_gemini_provider_error_falls_back_exactly_like_anthropic`).

### Bilingual support

No change to the mechanism — Gemini receives the exact same
`_LANGUAGE_INSTRUCTIONS` text (`app/ai/prompt.py`, shared, unchanged)
Anthropic does, for `auto`/`tr`/`en`, plus the same English-practice-mode
block when enabled. No separate translation layer, no Gemini-specific
language handling — verified by tests confirming the language
instruction text actually appears in the request Gemini would receive
for all three modes plus English practice mode.

### Memory integration

Unchanged — Gemini receives context through the identical
`AIContextBuilder` → `build_context_block()` path Anthropic uses,
including the same `RELEVANT MEMORIES` / `ACTIVE GOALS` / `PREFERENCES`
sections. Verified directly: a memory created via `MemoryService` shows
up in the actual HTTP request body Gemini would receive, and — checked
explicitly — the words "embedding", "vector", and "cosine" never appear
anywhere in that payload. Voyage (Phase 7's embedding provider) remains
completely independent of `AI_PROVIDER`: selecting `AI_PROVIDER=gemini`
does not imply or require `EMBEDDING_PROVIDER=gemini` (which wouldn't
even be a supported value — `EMBEDDING_PROVIDER` still only supports
`voyage`, unchanged).

### Tool + permission integration

Explicitly tested for all five tools the phase's own checklist named
(`browser.open_url`, `timer.create`, `file.search`, `file.open`,
`file.rename`), using a real `GeminiProvider` instance with only the
HTTP layer mocked:

- **LOW risk** (`browser.open_url`, `timer.create`, `file.search`,
  `file.open`): execute immediately, exactly as they do for Anthropic.
- **MEDIUM risk** (`file.rename`, and by the same code path
  `file.move`): create a `PermissionRequest` instead of executing —
  same `PermissionManager`, same token model, same one-time-use and
  expiry guarantees Phase 9 built, entirely unaware of which provider
  originated the request.
- **The adversarial redirect case** was tested explicitly with a
  Gemini-originated permission request: `file.rename(report.pdf ->
  renamed.pdf)` requested by Gemini, approved, with a real file on disk
  proving the *original* target was renamed and a decoy file
  (`important.txt`) was completely untouched — the exact scenario the
  phase asked for, now proven for Gemini specifically, not just
  Anthropic.

No `GeminiToolRegistry`, `GeminiOrchestrator`, or
`GeminiPermissionManager` exists or was ever created — there is exactly
one `ToolRegistry`, one `ConversationOrchestrator`, one
`PermissionManager`, shared by every provider.

### Frontend

No UI redesign, and almost no code change at all — `settings.js`'s
`loadAiStatus()` already rendered `` `Talking with ${info.ai_provider}.`
`` generically before this phase started; it needed nothing new to
correctly show "Talking with gemini." the moment a `GeminiProvider` was
active. Verified in the real Playwright pass by confirming that exact
text appears in Settings, and that the string used as the (fake, for
testing) API key never appears anywhere in the page's rendered HTML.
The frontend has no code path that could reference `GEMINI_API_KEY` —
confirmed by grep, not just by design intent.

### Verification

**Backend: 553/553 tests passing** (503 Phase 9 baseline + 50 new: 18
`GeminiProvider` unit tests with mocked HTTP covering every documented
error category — missing key, HTTP 401/403/429, timeout, network
failure, malformed JSON, no candidates, blocked prompt, missing
content, missing parts, empty text, malformed candidate type — plus 11
factory provider-selection tests, 6 provider-agnostic orchestrator
tests, 8 tool/permission-flow tests including the adversarial
redirect, 5 bilingual tests, and 2 memory-integration tests).

**Real browser (Playwright + actual Chromium): 26/26 checks passed**,
zero console errors, zero page errors, zero failed or 5xx requests —
run against a real `GeminiProvider` instance (subclassed only at the
HTTP-transport boundary to avoid live network calls; every other code
path — prompt construction, response parsing, tool-call extraction — is
the genuine, unmodified provider code). Covers boot, Turkish and
English chat, language preference, English practice mode producing an
actual gentle correction, LOW-risk immediate tool execution, the full
MEDIUM-risk permission card flow (appearance, keyboard focus, dark
mode, light mode, Allow, Cancel), Timer UI, Memory UI, semantic-memory
confidence display, memory explanation, Reset Lumi, Forget Everything,
and responsive mobile layout.

**Two real test-harness bugs found and fixed during this verification**
(both in the browser-test harness, not the application): the harness's
naive whole-prompt keyword matching initially misfired because the
tools description embedded in every prompt contains words like "timer"
in its own tool descriptions, and — more subtly — `re.search` (first
match) was grabbing an *old* message from the embedded conversation
history instead of the current one (`re.findall`, last match, fixed
it), since prior turns are also formatted as `"Them: ..."` lines in the
prompt. Neither was an application defect; both are documented here
rather than silently fixed, matching this project's standing practice
of not treating a failure as "just a test artifact" without actually
demonstrating that it is one.

**Permission security re-verified against Phase 10's current state,
all five checks (A-E) still passing:** create-and-approve executes the
exact original request; an adversarial redirect payload against an
already-consumed token is rejected (409) and never touches the decoy
target; token reuse is rejected (409); an expired token is rejected
(410) and never executes; a denied request leaves the filesystem
completely unchanged.

**Security audit: fully clean.** No `eval`/`exec`/`os.system`/
`os.popen`/`shell=True` anywhere. `subprocess` usage unchanged from
Phase 9, confined to exactly the two tools that need it. No API key —
Gemini's or Anthropic's — is ever logged, returned by any API route,
referenced anywhere in `web/` (the frontend), or present anywhere in
this README as a real-looking value. `.env.example` contains only the
bare `GEMINI_API_KEY=` placeholder, same as every other secret in that
file.

### Live Gemini API verification status

**Live Gemini API verification was not performed in this environment
because no `GEMINI_API_KEY` was available.** This was checked directly
(the environment variable was inspected, not assumed absent) before any
claim was made either way. Everything described above as "verified" was
verified via mocked HTTP against Gemini's real, currently-documented
response shape — this proves the request is built correctly and the
response is parsed correctly for every shape Gemini's own documentation
describes, but it does not and cannot prove that a real Gemini model
produces good conversational replies, makes sensible tool-call
decisions, or handles Turkish/English switching gracefully in practice.
That remains genuinely unverified until a real key is available, exactly
as the equivalent limitation has been stated honestly for Anthropic
since Phase 3, and for Voyage since Phase 7.

### Known limitations after this phase

- **Live Gemini model quality and judgment are unverified** — see above.
- Gemini's own native function-calling / structured-output features are
  intentionally not used (see the architecture decision above) — this
  is a deliberate simplification, not a missing capability; revisiting
  it would only make sense if the shared prompted-JSON protocol ever
  proved insufficient in real use, which hasn't been observed since it
  hasn't been used with a live key yet either.
- No third provider (OpenAI, Ollama) was added — explicitly out of
  scope for this phase, and the two now-real examples (Anthropic,
  Gemini) are what make the abstraction's genericness a proven fact
  rather than a hopeful design goal.
- Gemini's `temperature`/`top_p`/`top_k` sampling parameters are noted
  in Google's own release notes as being deprecated going forward for
  newer model generations — `GeminiProvider` still sends `temperature`
  (matching `AnthropicProvider`'s pattern and `gemini-3.5-flash-lite`'s
  current documented support for it), but this is worth revisiting if
  a future Gemini model generation drops support for it entirely.

## Desktop future (Phase 11+, not yet decided)

Packaging (PyInstaller or similar, producing a real `.exe`), "Start with
Windows" integration, expanding the application allowlist, and a
genuinely destructive `file.delete` tool (behind `HIGH` risk, once the
`MEDIUM` permission flow has been proven in real use) are reasonable
next steps. None of them are started.

## Roadmap

- **Phase 1** — Core architecture ✅ (Flask-independent domain, emotion/relationship/personality systems)
- **Phase 2** — Persistence ✅ (database-backed state, memory foundation)
- **Phase 3** — AI + Memory ✅ (provider abstraction, context builder, personality/emotion/relationship/memory-aware generation, structured + validated output, LLM-backed extraction, deterministic fallback, full conversation orchestration)
- **Phase 4** — Assistant-first UI ✅ (real app shell, chat UI, memory management screen, settings, character animation additions, all verified in a real browser)
- **Phase 5** — Product direction correction ✅ (reversed a virtual-pet detour, rebuilt Home as an assistant-first experience, kept bilingual AI/memory/relationship/Reset-vs-Forget-Everything, wired up the previously-unused `emotional_expression` field, added conversation-driven character states)
- **Phase 6** — Safe tool system ✅ (`ToolRegistry` as the single execution boundary, `BrowserTool`/`TimerTool`/`FileSearchTool`, AI→tool→AI loop, full security verification)
- **Phase 7** — Semantic memory & context ✅ (`EmbeddingProvider`/`VoyageEmbeddingProvider`/`HybridRelevanceScorer`, cross-language retrieval, deduplication vs. supersession, confidence calibration, privacy guard, clearly-sectioned AI context, memory explanation, all verified in a real browser)
- **Phase 8** — Desktop companion ✅ (`pywebview`+`pystray`+`keyboard`+`plyer` desktop shell reusing the exact existing frontend, tray, global hotkey, timer-completion notifications, close-to-tray/exit-terminates lifecycle, `python run.py` unaffected, real verification of every non-rendering component in this Linux sandbox via Xvfb, honest documentation of what genuinely requires Windows)
- **Phase 9** — Computer agent + permission system ✅ (`ApplicationLauncherTool`/`FileOpenTool`/`FileMoveTool`/`FileRenameTool`, `app/permissions/` with cryptographically-random single-use expiring tokens, `PermissionManager` as a second security boundary in front of `ToolRegistry` for medium/high-risk actions, a real permission confirmation card in the UI, full security audit, all verified in a real browser including an adversarial-payload test proving the approval endpoint cannot be redirected)
- **Phase 10** — Multi-provider AI ✅ (this pass — `GeminiProvider` added alongside `AnthropicProvider` with zero orchestration changes, proven by a test that reads the orchestrator's own source for provider-name branching and finds none; shared prompted-JSON protocol, not two tool-calling mechanisms; independently-configured API keys per provider; all five existing tools and the full permission flow — including the adversarial redirect case — re-verified with Gemini specifically; real browser verification via a real `GeminiProvider` instance with only HTTP mocked)

**Future (not started, not implemented — listed as direction only):**

- **Phase 11** — Desktop packaging (a real `.exe`, "Start with Windows" integration) and real Windows hardware verification of everything Phases 8-9 could not test in this Linux sandbox
- **Phase 12** — A genuinely destructive `file.delete` tool behind `HIGH` risk, once the `MEDIUM` permission flow has more real-use track record; expanding the application allowlist
- **Phase 13** — Proactive assistant capabilities (Lumi initiating contact rather than only responding — no design work done yet); a third AI provider (OpenAI or Ollama) if a real need emerges

## Before the next phase — things worth deciding first

- **Real Windows verification is the single biggest gap.** Every item
  listed as "not tested — requires Windows" in the Phase 8 and Phase 9
  sections above needs to be checked on actual Windows hardware before
  the computer-agent capabilities can be considered production-ready —
  this is not optional polish, it's the core unverified assumption of
  both phases.
- **Two LLM calls per message when extraction is on** (one for
  `extract_memories`, one for `generate_response`) — potentially
  **three** when a tool is invoked, and now potentially a **fourth**
  (embedding generation) when a real `EMBEDDING_API_KEY` is configured
  and a new memory is created. Correct per spec, but a real cost/latency
  tradeoff worth watching once this runs against live keys regularly.
- **Cross-browser and mobile-viewport testing wasn't done this pass.**
  All Playwright verification (Phases 4 through 9) used desktop Chromium
  only — Firefox, Safari/WebKit, and real touch behavior are untested.
- **Settings are client-only (localStorage), not synced to a backend
  entity.** Fine for a single-device personal assistant today; would
  need a real settings table if multi-device sync ever matters.
- **Real Anthropic, real Gemini, AND real Voyage judgment/quality are
  all unverified** in this environment (no live API keys for any of
  the three) — see the Phase 6, Phase 7, and Phase 10 sections above
  for exactly what was and wasn't tested for each. Phase 9's four tools
  and Phase 10's `GeminiProvider` inherit the same limitation: their
  *code paths* are fully tested, but a real model's actual decision
  quality has not been observed here for any of the three external
  services this project integrates with.
- **`emotional_expression`'s vocabulary is limited to the 6 baseline
  moods** (`app/ai/response.py: ALLOWED_EMOTIONAL_EXPRESSIONS`) — no
  "surprised" or "focused" states exist server-side, so the character
  can't show them yet.
- **Supersession detection is deliberately narrow.** `RuleBasedExtractor`
  only catches a handful of explicit contradiction phrasings ("I've
  realized...", "I've changed my mind...", "my goal is now..."). A
  preference change stated more subtly (e.g. just restating the new
  preference without any explicit "changed my mind" framing) will
  correctly avoid false-positive supersession, but also won't be
  detected as a change at all — it'll just be added as a new, separate
  memory. This is the conservative tradeoff documented in
  `app/memory/lifecycle.py`; expanding pattern coverage is a reasonable
  future addition once there's real usage data on what phrasings people
  actually use.

## Notes on decisions made without asking

- **5 emotion dimensions, not 3 or 12** (Phase 2 decision, still holds).
  `social_need` and `stress` each drive a distinct mood state and
  distinct behavior; nothing without a behavioral effect was added. (A
  6th, `cleanliness`, was added and then removed within Phase 5 — see the
  Phase 5 section above for why.)
- **Actions are `POST`, not `GET`** (Phase 2 decision, still holds).
- **`app/memory` stays AI-agnostic.** `LLMExtractor`/`CombinedExtractor`
  (Phase 6) and `HybridRelevanceScorer` (Phase 7) all live under
  `app/ai/`, not `app/memory/` — `RuleBasedExtractor`,
  `KeywordRelevanceScorer`, and the rest of the memory domain have zero
  knowledge that an AI subsystem exists, which keeps memory usable by a
  future desktop client (or anything else) that doesn't want an AI
  dependency pulled in.
- **`urllib` instead of adding `anthropic`/`voyageai`/`requests`
  dependencies.** Both `AnthropicProvider` and `VoyageEmbeddingProvider`
  are a single JSON-in/JSON-out POST — not enough surface area to
  justify a new package for a personal project.
- **Response-time `memory_candidates` are real, not a placeholder
  field.** When the AI notices something worth remembering while
  composing a reply, that text is validated and persisted through the
  same `MemoryService.create_memory` path as extraction results.
- **`tool_call` (Phase 6) replaced the old `tool_intent` placeholder
  field**, which existed from Phase 3 through Phase 5 as an
  always-`None`, unconditionally-dropped seam. Phase 6 built the actual
  `ToolRegistry` that field was reserved for; a model sending the old
  field name today is simply ignored, not treated as an error (tested:
  `test_parse_ignores_unknown_legacy_tool_intent_field`).
- **Bilingual support is entirely prompt-driven for the real AI
  provider, plus a small heuristic-based phrasebook for the offline
  fallback provider** (Phase 5). No translation library, no language-
  detection dependency for chat. Semantic memory (Phase 7) follows the
  same philosophy: no translation layer, the embedding model's own
  multilingual training (when a real provider is configured) is what
  makes cross-language retrieval work.
- **A mid-phase product-direction reversal happened inside Phase 5, not
  as a separate phase.** XP/levels/daily-rewards/pet-actions were fully
  implemented, then removed before shipping, once it became clear they
  were pulling the product away from "personal AI assistant" toward
  "virtual pet game." Documented in full in the Phase 5 section rather
  than quietly dropped from the history.
- **Supersession skips deduplication entirely, not just deprioritizes
  it** (Phase 7) — a fix for a real bug found during this project's own
  testing, documented in full in the Phase 7 section, kept here as a
  reminder that "textually similar" and "the same fact" are not the
  same question when a preference can flip in meaning while barely
  changing in wording.
- **pywebview over Electron/Tauri** (Phase 8) — reuses the exact
  existing frontend with zero duplication and zero new
  runtime/toolchain, at the cost of depending on the OS's native
  webview (WebView2 on Windows) rather than bundling a known-fixed
  renderer. Documented in full in the Phase 8 section, including why
  this specific tradeoff fits a Python-centric, dependency-light
  project better than either alternative.
- **Desktop dependencies live in a separate `requirements-desktop.txt`,
  not merged into `requirements.txt`** (Phase 8) — `pip install -r
  requirements.txt` (web usage) must never require `pywebview`/
  `pystray`/`keyboard`/`plyer`/`Pillow`, all of which are irrelevant to
  running Lumi as a website.
- **`DesktopConfig` uses `field(default_factory=...)` for every
  environment-derived setting, not bare default expressions** (Phase
  8) — a fix for a real bug (bare `= os.environ.get(...)` defaults are
  evaluated once at class-definition time, not per-instantiation) found
  by a test written specifically to check env-var configurability. Kept
  here because it's the second time this exact bug class has appeared
  in this project (the first was `app/memory/lifecycle.py` in Phase
  2.5) — worth remembering as a pattern to watch for, not just a
  one-off fix.
- **`PermissionManager.approve()` has no `tool_name` or `arguments`
  parameter — by design, verified structurally** (Phase 9). The
  strongest way to guarantee "approval can't be redirected" isn't a
  runtime check that could have a gap; it's making the wrong shape
  impossible to call in the first place. `inspect.signature` is used in
  a real test to assert this stays true.
- **Filesystem safety logic was extracted, not reimplemented, for the
  three new file tools** (Phase 9) — `app/tools/filesystem_safety.py`
  pulled the allowlist/realpath/symlink-check model out of
  `FileSearchTool` (Phase 6) so `file.open`/`file.move`/`file.rename`
  share the exact same security code, not three similar-but-subtly-
  different copies of it. The refactor was verified not to change
  `file.search`'s own behavior — all of its existing tests pass
  unmodified.
- **File-tool tests must never depend on the real machine's home
  directory having Downloads/Documents folders** (Phase 9) — a real bug
  found during this phase's own verification: several tests silently
  passed only because the sandbox happened to have those folders at
  authoring time, then broke the moment routine cleanup removed them.
  Every filesystem-tool test now uses an explicit `tmp_path`-based
  sandbox via `AllowedRoot` overrides, matching the pattern
  `file.search`'s own tests already used correctly from the start.
- **`GeminiProvider` reuses Anthropic's prompted-JSON protocol instead
  of Gemini's native function-calling API** (Phase 10) — the single
  most consequential design decision of this phase, documented in full
  in the Phase 10 section above. Chosen specifically to avoid a second
  tool-call-to-`LumiAIResponse` translation path existing anywhere in
  the codebase.
- **Provider-specific API keys are checked inside each provider's own
  branch in `app/ai/factory.py`, not once against a single generic key
  up front** (Phase 10) — this is the concrete mechanism that makes
  `AI_PROVIDER=gemini` never require Anthropic's `AI_API_KEY`, and is
  directly tested, not just asserted in a comment.
- **`app/config.py`'s bare `os.environ.get(...)` defaults were finally
  fixed** (Phase 10) — the third occurrence of a bug class first found
  in `app/memory/lifecycle.py` (Phase 2.5) and fixed again in
  `desktop/config.py` (Phase 8). Fixed proactively this time, before a
  fourth occurrence, because reliably testing per-provider key
  independence required constructing fresh `Config` instances with
  different environment values across test cases.

