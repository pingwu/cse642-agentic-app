# /// script
# requires-python = ">=3.11"
# dependencies = ["httpx>=0.27", "psycopg[binary]>=3.2"]
# ///
"""Embed data/jobs and store the vectors in Postgres for the pgvector retriever (Session 10).

    OPENROUTER_API_KEY=sk-or-... uv run scripts/load_jobs.py
    uv run scripts/load_jobs.py --dry-run          # list what would be loaded; no key, no database

Uses the database from `docker compose up` (DATABASE_URL defaults to it). Safe to run again:
it replaces every row. The model and size must match backend/app/career/jobs.py.
"""

import os
import re
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
MODEL = "openai/text-embedding-3-small"
DIM = 1536
DB = os.environ.get("DATABASE_URL", "postgresql://postgres:postgres@127.0.0.1:5433/postgres")

DDL = """
create extension if not exists vector;
create table if not exists public.job_postings (
  job_id text primary key, title text not null, content text not null, embedding vector(1536) not null
);
"""


def main() -> None:
    jobs = []
    for path in sorted((ROOT / "data" / "jobs").glob("*.md")):
        text = path.read_text(encoding="utf-8")
        title = re.search(r"^Title:\s*(.+)$", text, re.M)
        jobs.append((path.stem, title.group(1) if title else path.stem, text))
    print(f"{len(jobs)} postings: {', '.join(j[0] for j in jobs)}")
    if "--dry-run" in sys.argv:
        return

    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        sys.exit("Set OPENROUTER_API_KEY for this one command, or use --dry-run.")
    r = httpx.post(
        "https://openrouter.ai/api/v1/embeddings",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": MODEL, "input": [text for _, _, text in jobs]},
        timeout=120,
    )
    r.raise_for_status()
    vectors = [d["embedding"] for d in sorted(r.json()["data"], key=lambda d: d["index"])]
    assert len(vectors) == len(jobs) and all(len(v) == DIM for v in vectors), "dimension mismatch"

    import psycopg

    with psycopg.connect(DB) as conn:
        conn.execute(DDL)
        conn.execute("delete from public.job_postings")
        for (job_id, title, text), vec in zip(jobs, vectors):
            conn.execute(
                "insert into public.job_postings (job_id, title, content, embedding) values (%s, %s, %s, %s::vector)",
                (job_id, title, text, "[" + ",".join(f"{x:.6f}" for x in vec) + "]"),
            )
    print(f"Loaded {len(jobs)} postings into public.job_postings.")


if __name__ == "__main__":
    main()
