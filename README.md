# workhub-agent

A streaming text-to-SQL analyst for the Workhub request-approval database (purchase requests, purchase orders, payment requests and so on). A user asks a question in Mongolian. The agent writes read-only PostgreSQL, runs it under the user's permission scope, renders charts from the results when they help, and streams a markdown answer back over Server-Sent Events. Conversations and per-run telemetry are stored in the same database, in the `agent` schema.

Built with FastAPI, the [OpenAI Agents SDK](https://github.com/openai/openai-agents-python), asyncpg and sqlglot.

## Requirements

- Python 3.13 and [uv](https://docs.astral.sh/uv/)
- PostgreSQL 13 or newer, containing the Workhub tables listed in `config/database.yaml`
- An OpenAI API key

## Configuration

Settings are read from environment variables, or from a `.env` file in the working directory. Copy `.env.example` to `.env`. It lists every setting with its default.

| Variable | Required | Purpose |
|---|---|---|
| `OPENAI_API_KEY` | yes | Key for the model calls |
| `DATABASE_URL` | yes | `postgresql://user:password@host:port/database` |
| `JWT_SECRET` | yes | HS256 signing secret, at least 32 characters |
| `JWT_REQUIRE_EXP` | | Reject tokens without an `exp` claim (default `True`) |
| `AGENT_MODEL`, `REASONING_EFFORT`, `MAX_TURNS` | | Model, reasoning effort and turn limit per answer |
| `MAX_CHARTS_PER_ANSWER`, `MAX_CHART_POINTS` | | Chart limits |
| `HISTORY_TURNS`, `HISTORY_ANSWER_MAX_CHARS` | | How much earlier conversation is sent back to the model |
| `DB_POOL_MIN_SIZE`, `DB_POOL_MAX_SIZE`, `DB_COMMAND_TIMEOUT_S` | | Connection pool |
| `STATEMENT_TIMEOUT_MS`, `MAX_RESULTS_ROWS` | | Limits on each model-written query |
| `CONVERSATION_LIST_LIMIT`, `TURN_LIST_LIMIT` | | Page sizes of the listing endpoints |
| `SCHEMA_CONFIG_PATH` | | Path to the schema documentation (default `config/database.yaml`) |
| `PROMPT_PATH` | | Path to the system prompt template (default `config/prompt.md`) |
| `TIMEZONE` | | IANA timezone that decides what "today" means to the agent (default `Asia/Ulaanbaatar`) |

## Running locally

```sh
uv sync
cp .env.example .env                       # then fill in the secrets
uv run uvicorn workhub_agent.api.app:app --reload --port 8000
```

The app refuses to start unless `agent.conversations` and `agent.turns` exist with the columns it uses and the database role has the grants its statements use, checked per column (table-level or column-level `UPDATE` both work), that the database generates the ids and timestamps the INSERTs omit, and that the role may call `nextval` on the id sequence (USAGE or UPDATE; identity columns need no grant). It never creates them itself. On a database where your role may create tables (a local or test database), `uv run python -m workhub_agent.migrate` creates them; see [Database migrations](#database-migrations).

To mint a short-lived token for manual requests:

```sh
uv run python -m workhub_agent.auth --user 1 --company 20 --permission 1
```

## Running with Docker

```sh
docker compose up --build
```

Compose starts only the app; the tables must already exist. The optional one-shot `migrate` service sits behind the `migrate` profile and runs only when asked: `docker compose run --rm migrate` (with a `DATABASE_URL` whose role can run DDL). The app listens on port 8080 with `WEB_CONCURRENCY` uvicorn workers (default 4). Both services use host networking, which requires Linux or Docker Desktop with host networking enabled.

## API

Every endpoint except `/health` expects `Authorization: Bearer <JWT>`, signed with HS256. Its claims are `user_id`, `company_id`, `permission` and `exp`.

| Permission | Scope |
|---|---|
| `1` | Employee: own records |
| `2` | Company head: records of their company |
| `3` | Master: the whole database |

| Method | Path | Description |
|---|---|---|
| `POST` | `/conversations` | Create a conversation. Body: `{"title": "..."}` (optional) |
| `GET` | `/conversations` | The caller's conversations, most recently updated first |
| `GET` | `/conversations/{id}/turns` | Questions, answers and charts of a conversation |
| `POST` | `/conversations/{id}/ask` | Ask a question; streams the answer as SSE. Body: `{"question": "..."}` |
| `DELETE` | `/conversations/{id}` | Soft-delete a conversation |
| `GET` | `/health` | Checks the database connection |
| `GET` | `/viewer/` | Stream viewer page, only when `STREAM_VIEWER=true` (see below) |

Conversations are visible only to the user who created them. Another user's conversation returns 404.

### Streamed events

`/ask` responds with `text/event-stream`. Each event's name is its `kind`, and its data is a JSON object:

```json
{"run_id": "trace_…", "seq": 7, "kind": "token", "text": "…", "tool": null, "chart": null}
```

| Kind | Meaning |
|---|---|
| `status` | What the agent is doing now, written by the model itself as one Mongolian sentence in `text` (e.g. «2026 оны төлбөрийн хүсэлтүүдийг сар бүрээр нэгтгэж байна»); `tool` names the tool it called. Sent when a tool call starts; an identical status is not repeated. |
| `reasoning` | A chunk of the model's reasoning summary in `text`. Only when `REASONING_SUMMARY` is not `none`; the language is not guaranteed. |
| `token` | A chunk of the markdown answer in `text` |
| `chart` | A finished chart in `chart` (Chart.js-style `labels` and `datasets`). The answer text places it with a `[[chart:<id>]]` line. |
| `completed` | Final event. `text` is the full answer. |
| `failed` | Final event. `text` is a user-facing error message. |

`run_id` matches the OpenAI trace ID and the `run_id` stored in `agent.turns`.

The status text comes from the `status` argument that every tool requires, so there is no fixed list of statuses: the model describes each step in its own words. Between a question and the first tool call nothing is sent while the model plans; clients should show their own waiting indicator.

### Stream viewer

With `STREAM_VIEWER=true` in `.env`, `/viewer/` serves a small observability page (`src/workhub_agent/api/stream_viewer/`: HTML, CSS and JS, no build step). Paste a JWT (`uv run python -m workhub_agent.auth --user … --company … --permission …`), pick or create a conversation and ask: it shows the live status, every event with its timing, the answer rendered as markdown with its charts, and run metrics (time to first status and first token, totals). Stop aborts the stream, which the server records as a cancelled turn. Chart.js, marked and DOMPurify load from jsDelivr, pinned with SRI hashes. Keep it off in production.

## The system prompt

The agent's instructions are in `config/prompt.md`, a template with sections for role, communication style, answer format, working method, data correctness, charts and boundaries. Placeholders are written `{{name}}`. Limits (`{{max_turns}}`, `{{max_rows}}`, `{{max_charts}}`, `{{max_chart_points}}`) are filled from the settings, so changing one in `.env` changes both the enforcement and the prompt. `{{global_notes}}` and `{{schema}}` come from `config/database.yaml`, and the date, user, access level and row filters are filled per request. The app refuses to start if the template uses an unknown placeholder or leaves one out. Edit the file and restart to change the wording.

`uv run python src/scripts/eval_prompt.py --out answers.md` runs a fixed set of Mongolian questions through the agent against the real database and OpenAI, applies automated checks (language, register, schema names, chart and turn limits) and writes the answers to a file for review. Keep that file out of the repository: it contains real figures. Use `--prompt other.md` to compare two prompts.

## Documenting tables

The agent only knows the tables described in `config/database.yaml`:

- `global_notes`: domain context included in the prompt: status rules, data caveats and the terms employees use.
- `tables.<name>`: a `description` plus `columns` notes for the columns whose meaning isn't obvious (joins, enums, free-text quality). Column names and types are read from the live database at startup. `hidden_columns` lists columns (personal data, credentials) that are left out of the text the model receives. This keeps their names out of the prompt; it does not block a query from selecting them.
- `row_filters.<level>.<table>`: a predicate added to every query on that table for permission level 1 or 2. `{user_id}` and `{company_id}` are substituted from the token.

The app fails at startup if a documented table doesn't exist in the database. To expose a new table, add it under `tables`. If its rows belong to users or companies, also add a `row_filters` entry for each level. Keep the notes short, since they are part of every prompt: `tests/test_config.py` caps their size. Check each documented column against the live database before writing a note. The schema text is built once per process, so restart the app after editing. `uv run python src/scripts/preview_schema.py` prints the text the model receives.

## Database migrations

The DDL for the service's own tables lives in versioned SQL files in `src/workhub_agent/migrations/` (`NNNN_name.sql`). `python -m workhub_agent.migrate` applies them and records the versions in `agent.schema_migrations`; it takes an advisory lock, so running it concurrently is safe.

In production the app role has no DDL rights: the tables were created out of band and there is no `agent.schema_migrations`, so the app does not consult migration history. At startup it checks the tables directly (`ConversationStore.verify_schema`, which lists the required columns and privileges in `REQUIRED_TABLES`). To change the schema, add the next numbered file (never edit an applied one), have a privileged role run it in production, and update `REQUIRED_TABLES` to match.

## Project layout

```
src/workhub_agent/
  settings.py, auth.py   configuration and JWT claims
  runtime.py             per-process wiring: pool, store, agent
  models.py              value types shared across layers (QueryResult, ChartSpec, ...)
  migrate.py, migrations/
  api/                   FastAPI app, routes and request dependencies
  agent/                 prompt, tools, charts, run context and SSE event streaming
  data/                  database pool, SQL guard, schema text and its YAML config
  store/                 conversation and turn persistence
src/scripts/             manual tools (not packaged)
```

Imports only point down this chain: `api` → `runtime` → `agent` → `data`, `store` → `models`, `settings`, `auth`. A layer may skip levels, but nothing imports upward.

## Development

```sh
uv run pytest                                     # unit tests (no database or OpenAI needed)
uv run ruff check && uv run ruff format --check   # lint and formatting
uv run pyright                                    # type check
```

The migration and schema-check integration tests run when `TEST_DATABASE_URL` is set. They drop the `agent` schema, so they only run against a database whose name contains `test`:

```sh
docker run -d --rm --name pg-test -e POSTGRES_PASSWORD=test -e POSTGRES_DB=workhub_test -p 55432:5432 postgres:17
TEST_DATABASE_URL=postgresql://postgres:test@127.0.0.1:55432/workhub_test uv run pytest
```

Manual tools that use the real database and OpenAI live in `src/scripts/`:

| Script | Purpose |
|---|---|
| `cli.py` | Interactive terminal chat with streamed events |
| `run.py` | One question, non-streaming, printing the run items |
| `preview_schema.py` | Print the schema text injected into the prompt |
| `load_test.py` | Concurrent `/ask` requests against a running server, verified against `agent.turns` |

## License

[PolyForm Noncommercial License 1.0.0](LICENSE.md). Use, modification and distribution are allowed for noncommercial purposes. Commercial use isn't permitted under this license.
