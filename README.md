# workhub-agent

Workhub (худалдан авалтын хүсэлт, purchase order, төлбөрийн хүсэлт гэх мэт хүсэлт/батлалтын систем)-ийн PostgreSQL өгөгдлийн сан дээр ажилладаг **text-to-SQL analyst agent**. Хэрэглэгч монголоор асуулт асуухад agent:

1. Асуултад тохирох **read-only SQL** бичнэ,
2. Тухайн хэрэглэгчийн эрхийн хүрээнд (permission scope) query-г ажиллуулна,
3. Шаардлагатай бол үр дүнгээс **chart** (Chart.js) зурна,
4. Markdown хариултыг **Server-Sent Events (SSE)**-ээр stream хийж буцаана.

Conversation болон run бүрийн telemetry (token usage, ашигласан tool, chart, outcome) нь мөн тэр өгөгдлийн сангийн `agent` schema-д хадгалагдана.

Stack: FastAPI, [OpenAI Agents SDK](https://github.com/openai/openai-agents-python), asyncpg, sqlglot.

### Аюулгүй байдлын давхаргууд (товч)

- `sqlglot`-оор SQL-ийг parse хийж зөвхөн нэг `SELECT` төрлийн statement зөвшөөрнө (INSERT/UPDATE/DDL татгалзана), `public`-ээс өөр schema руу хандахыг хориглоно.
- Хэрэглэгчийн permission-оос хамаарч `row_filters` (`config/database.yaml`)-ийг query-д автоматаар оруулна.
- Query бүр `readonly` transaction дотор, `statement_timeout`-той, мөрийн тооны хязгаартай ажиллана.

| Permission | Хамрах хүрээ |
|---|---|
| `1` | Ажилтан: зөвхөн өөрийн бичлэгүүд |
| `2` | Компанийн удирдлага: өөрийн компанийн бичлэгүүд |
| `3` | Master: бүх өгөгдлийн сан |

## Шаардлага

- Python 3.13 болон [uv](https://docs.astral.sh/uv/)
- PostgreSQL 13+, `config/database.yaml`-д заасан Workhub table-уудтай
- OpenAI API key

## Setup

```sh
uv sync                     # dependency суулгах (dev group: pytest, ruff, pyright, httpx)
cp .env.example .env        # дараа нь secret-уудаа бөглөнө
```

Бүх тохиргоо environment variable эсвэл working directory дахь `.env` файлаас уншигдана, тиймээс командуудыг **repo root**-оос ажиллуулна. `.env.example`-д бүх setting default утгатайгаа бий.

| Variable | Заавал | Тайлбар |
|---|---|---|
| `OPENAI_API_KEY` | тийм | Model дуудах key |
| `DATABASE_URL` | тийм | `postgresql://user:password@host:port/database` |
| `JWT_SECRET` | тийм | HS256 signing secret, хамгийн багадаа 32 тэмдэгт |
| `JWT_REQUIRE_EXP` | | `exp` claim-гүй token-ыг татгалзах (default `True`) |
| `AGENT_MODEL`, `REASONING_EFFORT`, `REASONING_SUMMARY`, `MAX_TURNS` | | Model, reasoning түвшин, нэг хариултад ногдох turn-ийн хязгаар |
| `MAX_CHARTS_PER_ANSWER`, `MAX_CHART_POINTS` | | Chart-ийн хязгаар |
| `HISTORY_TURNS`, `HISTORY_ANSWER_MAX_CHARS` | | Өмнөх яриаг model руу хэр их буцааж өгөх |
| `DB_POOL_MIN_SIZE`, `DB_POOL_MAX_SIZE`, `DB_COMMAND_TIMEOUT_S` | | Connection pool |
| `STATEMENT_TIMEOUT_MS`, `MAX_RESULTS_ROWS` | | Model-ийн бичсэн query бүрийн хязгаар |
| `CONVERSATION_LIST_LIMIT`, `TURN_LIST_LIMIT` | | Listing endpoint-уудын page size |
| `SCHEMA_CONFIG_PATH`, `PROMPT_PATH` | | Schema тайлбар ба system prompt template-ийн зам |
| `TIMEZONE` | | "Өнөөдөр" гэдгийг тодорхойлох IANA timezone (default `Asia/Ulaanbaatar`) |
| `STREAM_VIEWER` | | `/viewer/` debug хуудсыг асаах (production-д `False`) |
| `WEB_CONCURRENCY` | | uvicorn worker-ийн тоо (Settings биш, uvicorn уншина; Docker default 4) |

> `REASONING_SUMMARY`-г `none`-оос өөр болгох бол OpenAI organization чинь reasoning summary-д verified байх ёстой, үгүй бол run бүр fail болно.

### Agent table-ууд (`agent.conversations`, `agent.turns`)

App эхлэхдээ эдгээр table байгаа эсэх, шаардлагатай column-ууд болон DB role-ийн privilege-ийг шалгадаг бөгөөд **өөрөө table үүсгэдэггүй**. DDL эрхтэй role-оор (local эсвэл test DB дээр) migration-ийг ажиллуулна:

```sh
uv run python -m workhub_agent.migrate           # pending migration-уудыг apply хийх
uv run python -m workhub_agent.migrate --check   # pending байвал exit 1
```

Production-д table-ууд гаднаас үүсгэгдсэн, app role (`workhub_user`) зөвхөн мөр унших/бичих эрхтэй. Schema өөрчлөх бол `src/workhub_agent/migrations/`-д дараагийн дугаартай файл нэмж (apply хийгдсэн файлыг хэзээ ч бүү засаарай), privileged role-оор ажиллуулаад `store/conversations.REQUIRED_TABLES`-ийг шинэчилнэ.

## Local-д ажиллуулах

```sh
uv run uvicorn workhub_agent.api.app:app --reload --port 8000
```

Гараар request илгээхэд зориулж богино хугацааны (2 цаг) JWT үүсгэх:

```sh
uv run python -m workhub_agent.auth --user 1 --company 20 --permission 1
# Signed: eyJhbGciOi...   <- энэ token-ыг ашиглана
```

## Docker-оор ажиллуулах

```sh
docker compose up --build -d      # image build хийгээд agent service-ийг асаана
docker compose logs -f agent      # log харах
docker compose down               # зогсоох
```

- Compose зөвхөн app-ийг асаана; `agent` table-ууд **урьдчилан үүссэн байх ёстой**.
- Migration хэрэгтэй бол (DDL эрхтэй `DATABASE_URL`-тэй): `docker compose run --rm migrate`
- App container дотор uvicorn **port 8000** дээр, `WEB_CONCURRENCY` (default 4) worker-тэй ажиллана.
- `network_mode: host` ашигладаг тул `ports:` mapping хэрэггүй, app host-ын 8000 port дээр шууд сонсоно. Linux эсвэл host networking асаасан Docker Desktop шаардлагатай.
- Бүх тохиргоо зөвхөн `env_file: .env`-ээр орно.

### Deploy хийсний дараа юуг шалгах вэ

1. **Container healthy эсэх**: `docker compose ps` → `STATUS` нь `healthy` байх ёстой (Dockerfile-ийн `HEALTHCHECK` 30 секунд тутам `/health`-ийг шалгана).
2. **Health endpoint**: `curl http://127.0.0.1:8000/health` → `{"status":"ok"}` (DB connection ажиллаж байна гэсэн үг).
3. **Startup log**: `docker compose logs agent`-д `Application startup complete` гарсан эсэх. App эхлэхгүй байвал дараах шалтгаануудыг шалга:
   - `agent.conversations` / `agent.turns` байхгүй, column дутуу, эсвэл role-д privilege (INSERT/UPDATE/`nextval` г.м.) дутуу;
   - `config/database.yaml`-д бичигдсэн table live DB-д байхгүй;
   - `config/prompt.md`-д үл мэдэгдэх эсвэл дутуу placeholder байна;
   - `JWT_SECRET` 32 тэмдэгтээс богино, эсвэл заавал бөглөх secret хоосон.
4. **End-to-end**: доорх API жишээгээр token үүсгэж, conversation нээгээд `/ask` дээр SSE stream `completed` event-ээр дуусч байгааг шалга.
5. **Production тохиргоо**: `STREAM_VIEWER=False` байх; `POST /token` endpoint (authentication-гүйгээр дурын JWT үүсгэдэг, "to be deleted" гэж тэмдэглэсэн) production-д **гарах ёсгүй**.

## API

`/health`-ээс бусад бүх endpoint `Authorization: Bearer <JWT>` header шаардана (HS256, claim-ууд: `user_id`, `company_id`, `permission`, `exp`). Token буруу бол `401`. Conversation-ийг зөвхөн үүсгэсэн хэрэглэгч нь харна, өөр хэрэглэгчийнх бол `404`.

| Method | Path | Тайлбар |
|---|---|---|
| `GET` | `/health` | DB connection шалгах |
| `POST` | `/conversations` | Шинэ conversation үүсгэх. Body: `{"title": "..."}` (optional) |
| `GET` | `/conversations` | Хэрэглэгчийн conversation-ууд, сүүлд шинэчлэгдсэн нь эхэндээ |
| `GET` | `/conversations/{id}/turns` | Conversation-ийн асуулт, хариулт, chart-ууд |
| `POST` | `/conversations/{id}/ask` | Асуулт асуух; хариултыг SSE-ээр stream хийнэ. Body: `{"question": "..."}` |
| `DELETE` | `/conversations/{id}` | Conversation-ийг soft-delete хийх (`204`) |
| `GET` | `/viewer/` | Stream viewer хуудас, зөвхөн `STREAM_VIEWER=true` үед |
| `GET` | `/docs` | FastAPI-ийн Swagger UI (endpoint-уудыг browser-оос туршиж болно) |

### curl-ээр probe хийх жишээ

```sh
BASE=http://127.0.0.1:8000

# 1. Health
curl -s $BASE/health

# 2. Token авах
TOKEN=$(uv run python -m workhub_agent.auth --user 1 --company 20 --permission 1 | sed -n 's/^Signed: //p')

# 3. Conversation үүсгэх -> хариунаас "id"-г ав
curl -s -X POST $BASE/conversations \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"title": "test"}'
CONV=<дээрх id>

# 4. Асуулт асуух (SSE stream; -N нь buffering-ийг унтраана)
curl -N -X POST $BASE/conversations/$CONV/ask \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"question": "Энэ сард хэдэн худалдан авалтын хүсэлт үүссэн бэ?"}'

# 5. Түүх харах, жагсаах, устгах
curl -s $BASE/conversations/$CONV/turns -H "Authorization: Bearer $TOKEN"
curl -s $BASE/conversations -H "Authorization: Bearer $TOKEN"
curl -s -X DELETE $BASE/conversations/$CONV -H "Authorization: Bearer $TOKEN"
```

> Windows PowerShell 5.1 дээр `curl` нь `Invoke-WebRequest`-ийн alias тул `curl.exe` гэж бичих эсвэл Git Bash ашиглаарай.

### Stream event-ууд

`/ask` нь `text/event-stream` буцаана. Event бүрийн нэр нь түүний `kind`, data нь JSON:

```json
{"run_id": "trace_…", "seq": 7, "kind": "token", "text": "…", "tool": null, "chart": null}
```

| Kind | Утга |
|---|---|
| `status` | Agent одоо юу хийж байгааг model өөрөө нэг монгол өгүүлбэрээр `text`-д бичнэ (жишээ нь «2026 оны төлбөрийн хүсэлтүүдийг сар бүрээр нэгтгэж байна»); `tool` нь дуудсан tool-ийн нэр. Ижил status давтагдахгүй. |
| `reasoning` | Model-ийн reasoning summary-ийн хэсэг. Зөвхөн `REASONING_SUMMARY` нь `none` биш үед; хэл нь баталгаагүй. |
| `token` | Markdown хариултын хэсэг (`text`) |
| `chart` | Бэлэн chart (`chart` дотор Chart.js маягийн `labels`, `datasets`). Хариултын текстэд `[[chart:<id>]]` мөрөөр байрлана. |
| `completed` | Сүүлийн event. `text` нь бүтэн хариулт. |
| `failed` | Сүүлийн event. `text` нь хэрэглэгчид харуулах алдааны мессеж. |

`run_id` нь OpenAI trace ID болон `agent.turns`-д хадгалагдсан `run_id`-тай таарна. Асуулт ирснээс эхний tool call хүртэл model төлөвлөж байх хооронд юу ч илгээгдэхгүй тул client тал өөрийн loading indicator харуулах хэрэгтэй. Client stream-ийг тасалбал turn `cancelled` гэж хадгалагдана.

### Stream viewer

`.env`-д `STREAM_VIEWER=true` болговол `http://127.0.0.1:8000/viewer/` дээр жижиг observability хуудас нээгдэнэ: JWT paste хийж, conversation сонгоод асуулт асуухад live status, event бүрийн timing, markdown хариулт chart-тайгаа, run metrics (эхний status/token хүртэлх хугацаа гэх мэт) харагдана. Production-д унтраалттай байлга.

## Agent-ийн мэдлэгийг тохируулах

- **`config/prompt.md`**: system prompt template. `{{max_turns}}`, `{{max_rows}}` зэрэг хязгаарууд settings-ээс, `{{global_notes}}`, `{{schema}}` нь `database.yaml`-аас, огноо/хэрэглэгч/эрх/row filter нь request бүрт бөглөгдөнө. Засаад app-аа restart хийнэ.
- **`config/database.yaml`**: agent зөвхөн энд тайлбарласан table-уудыг мэднэ.
  - `global_notes`: domain context (status-ийн дүрэм, ажилчдын хэрэглэдэг нэр томьёо).
  - `tables.<name>`: `description` ба утга нь ойлгомжгүй column-уудын тайлбар. Column нэр, type-ийг live DB-ээс уншина. `hidden_columns` нь column-ийг зөвхөн prompt-оос нуудаг, query-г хориглодоггүй.
  - `row_filters.<level>.<table>`: permission 1, 2-т тухайн table-ийн query бүрт нэмэгдэх predicate (`{user_id}`, `{company_id}` token-оос орлуулагдана).
- Schema текст process бүрт нэг удаа build хийгддэг тул YAML засаад restart хий. Model-д очих текстийг харах: `uv run python src/scripts/preview_schema.py`.

## Development

```sh
uv run pytest                                     # unit test (DB, OpenAI хэрэггүй)
uv run pytest tests/test_sql_guard.py -k cte      # нэг файл / test
uv run ruff check && uv run ruff format --check   # lint, format
uv run pyright                                    # type check
```

Migration болон schema-check integration test-үүд `TEST_DATABASE_URL` тохируулсан үед ажиллана. Эдгээр нь `agent` schema-г DROP хийдэг тул DB-ийн нэр `test` агуулсан байх ёстой:

```sh
docker run -d --rm --name pg-test -e POSTGRES_PASSWORD=test -e POSTGRES_DB=workhub_test -p 55432:5432 postgres:17
TEST_DATABASE_URL=postgresql://postgres:test@127.0.0.1:55432/workhub_test uv run pytest
```

`src/scripts/` дахь гар tool-ууд (жинхэнэ DB болон OpenAI ашиглана, package-д ордоггүй):

| Script | Зориулалт | Жишээ |
|---|---|---|
| `cli.py` | Terminal дээр интерактив chat, stream event-тэй | `uv run python src/scripts/cli.py --user 18625 --company 20 --permission 3` |
| `run.py` | Нэг асуулт, non-streaming | `uv run python src/scripts/run.py -p 1 -q "..."` |
| `preview_schema.py` | Prompt-д орох schema текст (+ token тооцоо) | `uv run python src/scripts/preview_schema.py` |
| `eval_prompt.py` | Монгол golden асуултуудаар prompt-ийг шалгах | `uv run python src/scripts/eval_prompt.py --out answers.md` |
| `load_test.py` | Ажиллаж буй server руу зэрэг `/ask` илгээж `agent.turns`-ээр шалгах | `uv run python src/scripts/load_test.py --requests 50 --url http://127.0.0.1:8000` |

> `eval_prompt.py`-ийн output файлд бодит тоо баримт байдаг тул repo-д бүү commit хий.

## Project бүтэц

```
src/workhub_agent/
  settings.py, auth.py   тохиргоо, JWT claim
  runtime.py             process бүрийн wiring: pool, store, agent
  models.py              layer хооронд хуваалцах type-ууд (QueryResult, ChartSpec, ...)
  migrate.py, migrations/
  api/                   FastAPI app, route, request dependency
  agent/                 prompt, tool, chart, run context, SSE event streaming
  data/                  DB pool, SQL guard, schema текст ба YAML config
  store/                 conversation, turn хадгалалт
src/scripts/             гар tool-ууд (package-д ордоггүй)
```

Import зөвхөн доош чиглэнэ: `api` → `runtime` → `agent` → `data`, `store` → `models`, `settings`, `auth`.

## License

[PolyForm Noncommercial License 1.0.0](LICENSE.md). Арилжааны бус зорилгоор ашиглах, өөрчлөх, түгээхийг зөвшөөрнө. Арилжааны зорилгоор ашиглахыг энэ license зөвшөөрөхгүй.
