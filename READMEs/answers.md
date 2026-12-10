# How the agent answers, and how session history is kept

This note explains the two things that make the chat work: the loop that turns a question into a
SQL-backed answer, and the mechanism that lets follow-up questions remember the conversation.

---

## 1. The answering flow

### Entry point

The browser posts `{ question, chat_id, user }` to `POST /api/ask` (`app/server.py:16`). The server
turns the async generator `agent.answer.answer(...)` into Server-Sent Events and streams every
`Answer` snapshot to the page (`app/server.py:28`). The UI redraws on each event, so the user sees
steps, SQL, rows and the final text appear incrementally.

### The loop (`agent/answer.py:32`)

`answer()` is an async generator. It runs at most `MAX_QUERIES = 3` attempts:

1. **Ask Claude** (`_ask_claude`, `agent/answer.py:79`).
   - Calls the Claude Agent SDK `query()` with `output_format` set to the JSON schema of
     `SqlReply` (`agent/reply.py`), so every reply is parsed into three optional fields:
     `sql`, `explanation`, `reply`.
   - The SDK is configured with `tools=[]` and `permission_mode="dontAsk"` — Claude has **no**
     tools. It can only write SQL and prose; it cannot run anything itself.
   - `system_prompt` is built in `agent/prompts.py` from the warehouse docs in `docs/`
     (`schema.md`, `rules.md`, `metrics.md`) plus the instructions.
   - `setting_sources=[]` avoids loading external settings; `max_budget_usd=0.50` caps a call.

2. **Decide the reply shape.**
   - **No `sql`** → this is the final answer (a definition, a refusal, a clarifying question, or
     the answer computed from rows already fetched). `turn.text = out.reply` and the generator
     returns.
   - **`sql` present** → the app, not Claude, runs it (the `by="app"` step in `contract.py`).

3. **Validate and run the SQL** (`_run`, `agent/answer.py:103`).
   - Only a single read-only statement is allowed: it must match
     `^\s*(select|with)\b` (`READ_ONLY`, `agent/answer.py:28`). Anything else is rejected before it
     reaches the database.
   - The query runs off the event loop via `asyncio.to_thread(db.run, sql)`.
   - `agent/db.py` opens a Snowflake connection from environment variables, sets a 60-second
     statement timeout, lowercases column names, and returns at most `MAX_ROWS = 100` rows.

4. **Feed the result back.**
   - **Rows** → `turn.rows` is set, the step is finished with `"N rows"`, and Claude is prompted
     with the rows JSON (`_rows_prompt`, `agent/answer.py:112`). Claude must answer using only
     numbers from those rows.
   - **Error** → the step is marked failed and Claude is prompted with the Snowflake error to fix
     the query. The loop retries.

5. **Out of attempts.** After `MAX_QUERIES`:
   - If the last query errored, the answer is a plain failure message.
   - If it succeeded, Claude gets one last "don't write another query" prompt to produce the final
     prose answer.

### What the UI sees

Every yield is a Pydantic `Answer` (`app/contract.py`): `text`, `steps`, `sql`, `rows`, `usage`,
`chart`, `choices`, `definitions`, `trace_url`, and a raw `messages` log. All fields are optional,
so the page can draw whatever is filled in.

### Tools the app surfaces

Although Claude has no tools of its own, `app/steps.py` still converts any SDK tool-call messages
into UI steps (`record_steps`). This keeps the message panel useful if tools are ever enabled, and
hides plumbing tools such as `StructuredOutput`.

```
browser
  |  POST /api/ask {question, chat_id, user}
  v
server.py  --streams SSE-->  browser (redraw per snapshot)
  |
  v
answer()
  |-- _ask_claude()  -->  Claude Agent SDK  -->  SqlReply{sql|reply}
  |-- if sql: _run() -->  Snowflake (read-only, <=100 rows, 60s)
  |            |-- rows  --> prompt Claude again --> reply
  |            '-- error --> prompt Claude again --> corrected sql
  '-- no sql --> turn.text = reply --> done
```

---

## 2. How session history is kept

Session continuity is handled by the Claude Agent SDK. The app keeps only a small pointer in
memory and lets the SDK persist the actual transcript.

### In memory: chat id → session id

`agent/answer.py:21` defines:

```python
SESSIONS: dict[str, str] = {}
```

- The key is the `chat_id` the browser sends (a UUID created per chat/tab).
- The value is the SDK's `session_id`.
- On each call, the current id is passed as `resume=` (`agent/answer.py:90`):
  `resume=SESSIONS.get(chat_id)`.
- After each `ResultMessage`, it is updated (`agent/answer.py:95`):
  `SESSIONS[chat_id] = message.session_id`.

So a follow-up in the same chat resumes the same SDK conversation and keeps its context.

**Important:** this dict is process-local. Restarting the app clears it, so an old `chat_id` no
longer points at a session. The transcripts on disk still exist; the mapping does not.

### On disk: the actual transcript (JSONL)

The Claude Agent SDK writes each session as an append-only JSONL file under `$HOME`:

```
.home/.claude/projects/-app/<session-id>.jsonl
```

- `-app` is the encoded working directory (`/app` inside the container).
- Each line is one event: queued prompt, user message, assistant message, tool call/result,
  attachment, etc., with `sessionId`, `uuid`, `parentUuid`, timestamp, cwd and git branch.
- Current transcripts live in `.home/.claude/projects/-app/`, one file per session id.

This location is deliberate. `docker-compose.yml:45` sets:

```yaml
HOME: /app/.home
```

and the repo is mounted at `/app`, so transcripts land inside the repo and outlive a container
restart. The same line keeps Claude Code config and backups under `.home/.claude/`.

### On the client: only the pointer

The browser does **not** store the messages. It stores the current `chat_id` in `sessionStorage`
(`app/static/index.html:265`) and a stable `user` id in `localStorage`
(`app/static/index.html:273`). Starting a new chat mints a fresh `chat_id` and therefore a fresh
server-side session.

### What is *not* history

`.home/.claude.json` is Claude Code's global state/config file (machine id, user id, feature flags,
migration markers, plugin usage). It contains **no** `projects`/conversation history. The history is
the per-session JSONL files, not this JSON.

### Summary table

| Layer | Location | Persists across restart? | Purpose |
| --- | --- | --- | --- |
| App mapping | `SESSIONS` dict in `agent/answer.py` | No | Resolve `chat_id` → SDK `session_id` |
| Transcript | `.home/.claude/projects/-app/<session>.jsonl` | Yes (repo is mounted) | Full conversation events |
| Browser pointer | `sessionStorage["chat"]`, `localStorage["owner"]` | Tab / browser | Which chat and user is active |
| Global config | `.home/.claude.json` | Yes | Claude Code settings, not history |
