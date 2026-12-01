"""Session 10: job postings and the two retrievers behind the retrieve_roles node.

The graph never knows which retriever it uses: retrieve_roles calls search(), and the
runtime context picks the backend.

- "lexical" (default): word overlap with no network, no key and no database. The tests use it.
- "pgvector": the Session 5 approach. Postings are embedded with the pinned embedding model
  and stored in Postgres (table job_postings, vector(1536)); the profile is embedded the same
  way and the closest postings come back by cosine distance. Load them with scripts/load_jobs.py.
"""
import math
import os
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

import httpx

from .llm import CoachContext

# In Docker, docker-compose.yml mounts ./data at /data and sets JOBS_DIR.
JOBS_DIR = Path(os.getenv("JOBS_DIR") or Path(__file__).resolve().parents[3] / "data" / "jobs")
EMBEDDINGS_URL = "https://openrouter.ai/api/v1/embeddings"
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "openai/text-embedding-3-small")  # must match the stored vectors

WORD = re.compile(r"[a-z][a-z+#.]*")
STOP = {"and", "the", "a", "an", "to", "of", "in", "for", "with", "on", "you", "will", "is", "are", "that", "what", "who", "do", "not"}


def split_list(value: str) -> list[str]:
    return [v.strip().lower() for v in value.split(",") if v.strip()]


@lru_cache
def load_jobs(jobs_dir: Path = JOBS_DIR) -> tuple[dict, ...]:
    """Every posting in data/jobs as a plain dict (State only holds plain data)."""
    jobs = []
    for path in sorted(jobs_dir.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        fields = dict(re.findall(r"^(Title|Skills|Interests):\s*(.+)$", text, re.M))
        heading = text.splitlines()[0].lstrip("# ")
        company = heading.split(",", 1)[1].replace("(fictional)", "").strip() if "," in heading else ""
        jobs.append(
            {
                "job_id": path.stem,
                "title": fields.get("Title", path.stem),
                "company": company,
                "skills": split_list(fields.get("Skills", "")),
                "interests": split_list(fields.get("Interests", "")),
                "text": text,
            }
        )
    return tuple(jobs)


def profile_query(profile: dict) -> str:
    """The text we search with: what the person wants, then what they have."""
    skills = ", ".join(s["name"] for s in profile.get("skills", []))
    interests = ", ".join(profile.get("interests", []))
    return f"{profile.get('target_role', '')}. Interests: {interests}. Skills: {skills}."


# ---------- lexical: offline, deterministic ----------

def _vector(text: str) -> Counter:
    return Counter(w for w in WORD.findall(text.lower()) if w not in STOP)


def _cosine(a: Counter, b: Counter) -> float:
    dot = sum(a[w] * b[w] for w in a.keys() & b.keys())
    norm = math.sqrt(sum(v * v for v in a.values())) * math.sqrt(sum(v * v for v in b.values()))
    return dot / norm if norm else 0.0


def lexical_search(query: str, k: int) -> list[dict]:
    q = _vector(query)
    scored = [{**job, "similarity": round(_cosine(q, _vector(job["text"])), 4)} for job in load_jobs()]
    scored.sort(key=lambda j: (-j["similarity"], j["job_id"]))  # ties break by id: same input, same order
    return scored[:k]


# ---------- pgvector: the Session 5 way ----------

def embed(texts: list[str], api_key: str) -> list[list[float]]:
    r = httpx.post(
        EMBEDDINGS_URL,
        headers={"Authorization": f"Bearer {api_key}"},
        json={"model": EMBEDDING_MODEL, "input": texts},
        timeout=60,
    )
    r.raise_for_status()
    return [d["embedding"] for d in sorted(r.json()["data"], key=lambda d: d["index"])]


def pgvector_search(query: str, k: int, api_key: str) -> list[dict]:
    import psycopg  # only this retriever needs a database

    if not api_key:
        raise ValueError("The pgvector retriever needs an OpenRouter key to embed your profile.")
    [vec] = embed([query], api_key)
    literal = "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
    by_id = {j["job_id"]: j for j in load_jobs()}
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        rows = conn.execute(
            "select job_id, 1 - (embedding <=> %s::vector) as similarity "
            "from public.job_postings order by embedding <=> %s::vector limit %s",
            (literal, literal, k),
        ).fetchall()
    return [{**by_id[job_id], "similarity": round(float(sim), 4)} for job_id, sim in rows if job_id in by_id]


def search(profile: dict, ctx: CoachContext | None) -> list[dict]:
    ctx = ctx or CoachContext()
    query = profile_query(profile)
    if ctx.retriever == "pgvector":
        return pgvector_search(query, ctx.top_k, ctx.openrouter_api_key)
    return lexical_search(query, ctx.top_k)
