-- Session 10: job postings for the Career Companion's pgvector retriever.
-- One row per file in data/jobs. The vector size must match the pinned embedding model
-- (openai/text-embedding-3-small, 1536). Filled by scripts/load_jobs.py.
create extension if not exists vector;

create table if not exists public.job_postings (
  job_id text primary key,
  title text not null,
  content text not null,
  embedding vector(1536) not null
);
