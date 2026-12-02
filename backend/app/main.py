"""FastAPI app: wires state, inference and storage together and streams over SSE."""
from dotenv import load_dotenv

load_dotenv()

import uuid  # noqa: E402

import httpx  # noqa: E402
from fastapi import FastAPI, HTTPException  # noqa: E402
from pydantic import BaseModel  # noqa: E402
from sse_starlette.sse import EventSourceResponse  # noqa: E402

from . import state, storage  # noqa: E402
import logging  # noqa: E402
import os  # noqa: E402

from .career.graph import compile_with_memory, postgres_checkpointer  # noqa: E402
from .career import jobs as job_store  # noqa: E402
from .career.llm import CoachContext, load_models, usage_summary, verify_api_key  # noqa: E402
from .inference import llm_mode, stream_answer  # noqa: E402

app = FastAPI(title="CSE 642 skeleton")


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "db": storage.db_ok(), "llm": llm_mode(), "checkpointer": CHECKPOINTER}


@app.get("/api/chat")
async def chat(session_id: str, prompt: str):
    state.add(session_id, "user", prompt)
    storage.save_message(session_id, "user", prompt)

    async def events():
        answer = ""
        async for piece in stream_answer(state.history(session_id)):
            answer += piece
            yield {"event": "token", "data": piece}
        state.add(session_id, "assistant", answer)
        storage.save_message(session_id, "assistant", answer)
        yield {"event": "done", "data": ""}

    return EventSourceResponse(events())


# ---------- Session 9: Career Companion intake (LangGraph) ----------

def _checkpointer():
    """Postgres when the database is there (docker compose), so threads survive restarts; memory otherwise."""
    url = os.getenv("DATABASE_URL")
    if url:
        try:
            return postgres_checkpointer(url), "postgres"
        except Exception as e:  # database not up yet: keep working, but say so
            logging.getLogger("uvicorn.error").warning("[coach] Postgres checkpointer unavailable (%s): using memory", type(e).__name__)
    return None, "memory"


_saver, CHECKPOINTER = _checkpointer()
coach_graph = compile_with_memory(_saver)


class CoachTurn(BaseModel):
    thread_id: str | None = None
    model: str = "offline"
    api_key: str = ""  # used for this request only: goes into runtime context, never into State
    resume_text: str = ""
    answer: str | None = None
    retriever: str = "lexical"  # Session 10: "lexical" (offline) or "pgvector" (needs saved JDs with embeddings)
    owner: str = "me"           # whose saved job descriptions to search


class ApiKeyCheck(BaseModel):
    api_key: str


@app.get("/api/models")
def models() -> dict:
    return load_models()


@app.post("/api/coach/test-key")
def test_coach_api_key(check: ApiKeyCheck) -> dict:
    try:
        verify_api_key(check.api_key)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    except httpx.HTTPStatusError as e:
        raise HTTPException(502, f"OpenRouter could not verify this key (HTTP {e.response.status_code}).") from None
    except httpx.RequestError:
        raise HTTPException(502, "Could not reach OpenRouter to verify this key.") from None
    return {"ok": True}


def _context(turn: "CoachTurn") -> CoachContext:
    return CoachContext(model=turn.model, openrouter_api_key=turn.api_key, retriever=turn.retriever, owner=turn.owner)


def _seen_errors(cfg: dict) -> int:
    """errors has an operator.add reducer, so it keeps every note a thread ever had. Count them
    before a run, so the reply shows only the notes from THIS run."""
    return len((coach_graph.get_state(cfg).values or {}).get("errors", []))


def _reply(thread_id: str, values: dict, ctx: CoachContext | None = None, seen: int | None = None) -> dict:
    errors = values.get("errors", [])
    return {
        "thread_id": thread_id,
        "question": values.get("pending_question", ""),
        "path": values.get("intake_path"),
        "profile": values.get("profile"),
        "errors": errors[seen:] if seen is not None else [],
        "target_roles": values.get("target_roles", []),
        "training_plan": values.get("training_plan", []),
        "approved_resumes": values.get("approved_resumes", {}),
        "usage": usage_summary(ctx) if ctx else None,
    }


def _run(fn, ctx: CoachContext):
    try:
        return fn()
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    except Exception as e:  # model or network failure: report it without echoing the request
        raise HTTPException(502, f"The model call failed: {type(e).__name__}") from None


@app.post("/api/coach")
def coach(turn: CoachTurn) -> dict:
    thread_id = turn.thread_id or str(uuid.uuid4())
    update: dict = {"intake_answers": [turn.answer] if turn.answer is not None else [], "request": "intake"}
    if turn.resume_text.strip():
        update["resume_text"] = turn.resume_text
    ctx = _context(turn)
    cfg = {"configurable": {"thread_id": thread_id}}
    seen = _seen_errors(cfg)
    out = _run(lambda: coach_graph.invoke(update, cfg, context=ctx), ctx)
    return _reply(thread_id, out, ctx, seen)


@app.get("/api/coach/state")
def coach_state(thread_id: str) -> dict:
    """What the checkpointer saved for this thread: how the page picks up where you left off."""
    snapshot = coach_graph.get_state({"configurable": {"thread_id": thread_id}})
    if not snapshot.values:
        raise HTTPException(404, "No saved session with that id.")
    return _reply(thread_id, snapshot.values)


@app.post("/api/coach/roles")
def coach_roles(turn: CoachTurn) -> dict:
    """Match again after saving more JDs, without reading the resume again.
    update_state(..., as_node="validate_profile") makes the graph continue as if the profile had
    just been validated: route_after_profile, retrieve_roles, the fan-out, and on to the end."""
    if not turn.thread_id:
        raise HTTPException(400, "Build your profile first.")
    cfg = {"configurable": {"thread_id": turn.thread_id}}
    if not (coach_graph.get_state(cfg).values or {}).get("profile"):
        raise HTTPException(400, "Build your profile first.")
    ctx = _context(turn)
    seen = _seen_errors(cfg)

    def rerun():
        coach_graph.update_state(cfg, {}, as_node="validate_profile")
        return coach_graph.invoke(None, cfg, context=ctx)

    out = _run(rerun, ctx)
    return _reply(turn.thread_id, out, ctx, seen)


# ---------- Session 10: the job descriptions you paste ----------


class JobPaste(BaseModel):
    text: str
    owner: str = "me"
    model: str = "offline"  # reads the title, company and skills; offline uses a skills list
    api_key: str = ""       # embeds the JD for Meaning match; used for this request only, never stored


@app.post("/api/jobs")
def save_job(paste: JobPaste) -> dict:
    ctx = CoachContext(model=paste.model, openrouter_api_key=paste.api_key, owner=paste.owner)
    try:
        return job_store.save_job(paste.text, ctx) | {"usage": usage_summary(ctx)}
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    except Exception as e:  # model, embedding or database failure: no request details in the message
        raise HTTPException(502, f"Could not save the job description: {type(e).__name__}") from None


@app.get("/api/jobs")
def list_jobs(owner: str = "me") -> dict:
    saved = job_store.store().list(owner)
    return {"jobs": [{k: v for k, v in j.items() if k != "text"} for j in saved]}


@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: str, owner: str = "me") -> dict:
    if not job_store.store().delete(owner, job_id):
        raise HTTPException(404, "No saved job description with that id.")
    return {"deleted": job_id}


# ---------- Session 11: tailor a resume to one saved JD, then wait for the person ----------

from langgraph.types import Command  # noqa: E402


class ResumeStart(BaseModel):
    thread_id: str
    job_id: str
    model: str = "offline"
    api_key: str = ""
    owner: str = "me"


class ResumeDecision(BaseModel):
    thread_id: str
    action: str             # "approve", "edit" or "reject"
    text: str | None = None  # the edited resume, for "edit"
    approve: bool = False    # with "edit": approve the edit in the same step
    model: str = "offline"
    api_key: str = ""
    owner: str = "me"


def _find_job(job_id: str, owner: str) -> dict:
    for job in [*job_store.store().list(owner), *job_store.load_jobs()]:
        if job["job_id"] == job_id:
            return {k: job.get(k) for k in ("job_id", "title", "company", "skills")}
    raise HTTPException(404, "No saved job description with that id.")


def _resume_reply(thread_id: str, cfg: dict, ctx: CoachContext | None = None, seen: int | None = None) -> dict:
    snapshot = coach_graph.get_state(cfg)
    values = snapshot.values or {}
    waiting = [i.value for i in snapshot.interrupts] if snapshot.interrupts else []
    errors = values.get("errors", [])
    return {
        "thread_id": thread_id,
        "review": waiting[0] if waiting else None,   # what the person must decide, while paused
        "status": "waiting" if waiting else values.get("resume_status"),
        "job": values.get("resume_job"),
        "approved_resumes": values.get("approved_resumes", {}),
        "errors": errors[seen:] if seen is not None else [],
        "usage": usage_summary(ctx) if ctx else None,
    }


@app.post("/api/resume/start")
def resume_start(req: ResumeStart) -> dict:
    cfg = {"configurable": {"thread_id": req.thread_id}}
    if not (coach_graph.get_state(cfg).values or {}).get("profile"):
        raise HTTPException(400, "Build your profile first.")
    job = _find_job(req.job_id, req.owner)
    ctx = CoachContext(model=req.model, openrouter_api_key=req.api_key, owner=req.owner)
    seen = _seen_errors(cfg)
    _run(lambda: coach_graph.invoke({"request": "resume", "resume_job": job}, cfg, context=ctx), ctx)
    return _resume_reply(req.thread_id, cfg, ctx, seen)


@app.post("/api/resume/decide")
def resume_decide(d: ResumeDecision) -> dict:
    cfg = {"configurable": {"thread_id": d.thread_id}}
    if not coach_graph.get_state(cfg).interrupts:
        raise HTTPException(409, "There is no resume waiting for your decision.")
    if d.action not in ("approve", "edit", "reject"):
        raise HTTPException(400, "action must be approve, edit or reject.")
    ctx = CoachContext(model=d.model, openrouter_api_key=d.api_key, owner=d.owner)
    seen = _seen_errors(cfg)
    decision = {"action": d.action, "text": d.text, "approve": d.approve}
    _run(lambda: coach_graph.invoke(Command(resume=decision), cfg, context=ctx), ctx)
    return _resume_reply(d.thread_id, cfg, ctx, seen)


@app.get("/api/resume")
def resume_state(thread_id: str) -> dict:
    """Pick a paused review back up, or read the approved resumes."""
    return _resume_reply(thread_id, {"configurable": {"thread_id": thread_id}})
