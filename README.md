# CSE 642 starter app

The starter app for **CSE 642, Agentic AI and Applications** at CSTU. You run it in class, then
grow it across the course into an Agentic RAG app for your own career or service offering.

```
React + Vite (browser)  --SSE-->  FastAPI  --->  model (OpenRouter)
                                     |
                                     +--->  local Supabase (Postgres)
```

The backend keeps three jobs in three files, so you can swap any one without touching the others:

| Layer | File | Owns |
|---|---|---|
| State | `backend/app/state.py` | what this conversation remembers |
| Inference | `backend/app/inference.py` | the only code that talks to a model |
| Storage | `backend/app/storage.py` | saving messages to Postgres |

## Job matching with parallel fan-out (tag `S10`, Session 10)

Session 10 continues the graph after your profile: it finds the job postings closest to you, scores
every one **in parallel**, and ranks them. The page at http://localhost:5173/coach now shows the roles
that fit you, the skills you have and the ones to learn, and three first steps.

```bash
git clone --branch S10 https://github.com/pingwu/cse642-agentic-app.git
```

| Where | What |
|---|---|
| `backend/app/career/graph.py` | `retrieve_roles`, then `fan_out_gaps` sends one `score_gap` per posting (`Send`), then `rank_roles` |
| `backend/app/career/state.py` | `gap_results` has an `operator.add` reducer: parallel branches append, none overwrites |
| `backend/app/career/jobs.py` | the two retrievers: word match (offline) and pgvector (embeddings) |
| `data/jobs/` | eight fictional postings; add your own in the same shape |
| `backend/tests/test_job_match.py` | branches run in one superstep, the reducer keeps all of them, the ranking is stable |

**Meaning match (pgvector).** Start the app with `docker compose up`, then embed the postings once:

```bash
OPENROUTER_API_KEY=sk-or-... uv run scripts/load_jobs.py
```

and choose "Meaning match" in the page. Without a key, "Word match" works offline.

## Career Companion with LangGraph (tag `S09`, Session 9)

Session 9 adds a LangGraph app at http://localhost:5173/coach. Paste a resume **or** answer six
questions; both paths end in the same validated `UserProfile`.

```bash
git clone --branch S09 https://github.com/pingwu/cse642-agentic-app.git
cd cse642-agentic-app
git switch -c my-app
docker compose up --build
```

Pick a model and type your OpenRouter key in the page. No key? Pick **Offline demo**: it reads
`Label: value` lines (try `backend/tests/fixtures/resume.md`) and costs nothing.

| Where | What |
|---|---|
| `backend/app/career/state.py` | the State contract every later session builds on |
| `backend/app/career/graph.py` | nodes, the router, and the wiring |
| `backend/app/career/llm.py` | the only model call; reads model and key from the runtime context |
| `backend/config/models.yaml` | **change models here** (free, cheap default, mid, high end) |
| `backend/tests/test_intake.py` | both paths match; the key never reaches a checkpoint |

Run the tests (no key, no Docker): `cd backend && uv run pytest`.
Open the graph in LangGraph Studio: `uvx --from "langgraph-cli[inmem]" langgraph dev` from the repo root
(uses `langgraph.json`).

Your key is sent with each request and used only inside that request. It goes in the graph's
runtime context, never in State and never in `config["configurable"]`, because LangGraph saves
`configurable` into its checkpoints. A test proves both halves of that sentence.

Improve it and open a pull request (see `AGENTS.md`): merged changes ship in the next session's tag.

## Run it with Docker (Build Checkpoint 2 starting point)

Needs Docker Desktop (running) and Git. Nothing else to install: Python 3.12, Node 22 and Postgres with pgvector run in containers.

```bash
git clone --branch CP2-start https://github.com/pingwu/cse642-agentic-app.git
cd cse642-agentic-app
git switch -c my-app          # your edits live on your own branch
docker compose up --build     # the first start takes a few minutes
```

Open http://localhost:5173 for your landing page (edit `frontend/src/content.js` and it updates as you save). The chat is at http://localhost:5173/ask: press **Ask**. The status line under the answer shows whether the backend is connected, whether the message was saved to the database, and whether the reply is from the model or a sample (no key). Without a key the app streams a sample reply, so the pipeline still works.

To use a real model, copy `backend/.env.example` to `backend/.env`, paste your OpenRouter key after `OPENROUTER_API_KEY=`, and run `docker compose up` again. Never commit your key (`.env` is git-ignored) and set a spending limit on your OpenRouter account.

Look at the saved messages:

```bash
docker compose exec db psql -U postgres -c "select role, left(content, 60) from public.messages order by id;"
```

| Need | Command |
|---|---|
| Stop (keep your data) | `docker compose down` |
| Start fresh (deletes the database data) | `docker compose down -v` |
| Port already in use | `FRONTEND_PORT=15173 BACKEND_PORT=18000 docker compose up` (PowerShell: `$env:FRONTEND_PORT=15173; $env:BACKEND_PORT=18000; docker compose up`) |

The database starts empty the first time: it enables pgvector and applies `supabase/migrations`. A new migration file only runs on a new database, so after adding one run `docker compose down -v`. Every port listens on this computer only (127.0.0.1).

## Run it without Docker (tag `S03`, Session 3)

Session 3 uses the frozen `S03` tag and runs on your computer directly. It needs Docker, Node 22, [uv](https://docs.astral.sh/uv/), and the [Supabase CLI](https://supabase.com/docs/guides/local-development/cli/getting-started).

```bash
git clone https://github.com/pingwu/cse642-agentic-app.git
cd cse642-agentic-app
git checkout S03
```

```bash
supabase start          # prints the local API, DB and Studio addresses
```

```bash
cd backend
cp .env.example .env    # then paste your OpenRouter key after OPENROUTER_API_KEY=
uv venv --python 3.12 && uv pip install -r pyproject.toml
.venv/bin/uvicorn app.main:app --port 8000
```

```bash
cd frontend             # in a second terminal
npm install && npm run dev
```

Open http://127.0.0.1:5173 and press **Ask**. The answer should appear a few words at a time (Server-Sent Events). Each message is saved to the `messages` table; look at it in Studio at http://127.0.0.1:54323.

## Two ways to build what this course teaches

1. **With an LLM coding agent** (Claude Code, Codex, GitHub Copilot, the Antigravity app). You can
   ask one of these to produce the same career or service-offering result for yourself, alone.
   Fast, and fine for a personal tool.
2. **With agent frameworks** (LangChain for RAG, CrewAI for agents and flows). Choose this way when
   you want to **productize** your solution: something other people use, with evaluation, tracing
   and a structure you can maintain. The course teaches this way, session by session.

## Not covered here: build a platform on your own

A real platform needs **paywalls, authentication and entitlements** (who may see what, and who has paid).
Each is a subject of its own and does not fit in a 7-week course, so this app has none of them.
If you want to turn your solution into a platform application, plan to study these yourself.
Start with your auth provider's docs, a payments provider's test mode, and a rule for how an
account maps to what it is allowed to use.

## License

MIT. See `LICENSE`.
