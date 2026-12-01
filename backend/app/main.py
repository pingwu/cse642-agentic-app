"""FastAPI app: wires state, inference and storage together and streams over SSE."""
from dotenv import load_dotenv

load_dotenv()

import uuid  # noqa: E402

import httpx  # noqa: E402
from fastapi import FastAPI, HTTPException  # noqa: E402
from pydantic import BaseModel  # noqa: E402
from sse_starlette.sse import EventSourceResponse  # noqa: E402

from . import state, storage  # noqa: E402
from .career.graph import compile_with_memory  # noqa: E402
from .career import jobs as job_store  # noqa: E402
from .career.llm import CoachContext, load_models, verify_api_key  # noqa: E402
from .inference import llm_mode, stream_answer  # noqa: E402

app = FastAPI(title="CSE 642 skeleton")


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "db": storage.db_ok(), "llm": llm_mode()}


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

coach_graph = compile_with_memory()  # in-memory checkpointer: restarts forget threads (Session 12 makes it durable)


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


@app.post("/api/coach")
def coach(turn: CoachTurn) -> dict:
    thread_id = turn.thread_id or str(uuid.uuid4())
    update: dict = {"intake_answers": [turn.answer] if turn.answer is not None else []}
    if turn.resume_text.strip():
        update["resume_text"] = turn.resume_text
    try:
        out = coach_graph.invoke(
            update,
            {"configurable": {"thread_id": thread_id}},
            context=CoachContext(model=turn.model, openrouter_api_key=turn.api_key, retriever=turn.retriever, owner=turn.owner),
        )
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    except Exception as e:  # model or network failure: report it without echoing the request
        raise HTTPException(502, f"The model call failed: {type(e).__name__}") from None
    return {
        "thread_id": thread_id,
        "question": out.get("pending_question", ""),
        "path": out.get("intake_path"),
        "profile": out.get("profile"),
        "errors": out.get("errors", []),
        "target_roles": out.get("target_roles", []),
        "training_plan": out.get("training_plan", []),
    }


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
        return job_store.save_job(paste.text, ctx)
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
