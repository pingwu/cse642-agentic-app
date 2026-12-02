"""Career Companion graph. Session 9: dual-path intake that ends in one validated UserProfile.
Session 10: the profile fans out to parallel gap scoring (Send), and a reducer collects the results.

    START -> route_intake --resume------> extract_from_resume -------\
                          --need answer-> ask_next_question -> END    > validate_profile -> END
                          --all answered> extract_from_conversation -/

Session 10 continues from validate_profile:

    validate_profile --profile ok--> retrieve_roles --Send x k--> score_gap (parallel) --> rank_roles
                     --no profile--> END                                                     |
                                                                       build_training_plan <-+ -> END

The conversation path is a loop across invocations: each call appends one answer
(intake_answers has an operator.add reducer), the router checks how many are in, and
either asks the next question and stops, or extracts. The checkpointer, keyed by
thread_id, carries the answers between calls.
"""
from typing import Literal

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Send
from pydantic import ValidationError

from typing_extensions import TypedDict

from .jobs import search
from .llm import CoachContext, complete_json
from .resume import review_resume, route_after_score, save_resume, score_resume, start_resume, write_resume
from .state import CareerState, TargetRole, TrainingStep, UserProfile

QUESTIONS = [
    ("name", "What's your name?"),
    ("current role", "What is your current role (or most recent one)?"),
    ("years of experience", "How many years of work experience do you have?"),
    ("skills", "List your main skills, separated by commas."),
    ("interests", "What kinds of work interest you? Separate them with commas."),
    ("target role", "What role would be your dream job?"),
]

EXTRACT_SYSTEM = (
    "You extract a career profile. Reply with ONE JSON object with keys: name (string), "
    "current_role (string), years_experience (integer), skills (list of {name, level} where level "
    "is beginner|intermediate|advanced), interests (list of strings), target_role (string). "
    "Use only facts in the text. Use empty values for anything missing."
)


# ---------- router (a conditional edge: returns the NAME of the next node) ----------

def route_intake(state: CareerState) -> Literal["extract_from_resume", "ask_next_question", "extract_from_conversation"]:
    if state.get("resume_text", "").strip():
        return "extract_from_resume"
    if len(state.get("intake_answers", [])) < len(QUESTIONS):
        return "ask_next_question"
    return "extract_from_conversation"


def route_request(state: CareerState) -> str:
    """Session 11: the entry router. A resume request goes to the resume loop; anything else is intake."""
    if state.get("request") == "resume":
        return "start_resume"
    return route_intake(state)


# ---------- nodes (each returns ONLY the keys it changes) ----------

def ask_next_question(state: CareerState) -> dict:
    _, question = QUESTIONS[len(state.get("intake_answers", []))]
    return {"pending_question": question, "intake_path": "conversation"}


def extract_from_resume(state: CareerState, runtime: Runtime[CoachContext]) -> dict:
    data = complete_json(EXTRACT_SYSTEM, state["resume_text"], runtime.context)
    return {"profile": data, "intake_path": "resume", "pending_question": ""}


def extract_from_conversation(state: CareerState, runtime: Runtime[CoachContext]) -> dict:
    # Turn the answers into the same labeled text a resume would give, so both paths
    # meet the same extractor. One extractor = one place to fix bugs.
    transcript = "\n".join(f"{label}: {answer}" for (label, _), answer in zip(QUESTIONS, state["intake_answers"]))
    data = complete_json(EXTRACT_SYSTEM, transcript, runtime.context)
    return {"profile": data, "pending_question": ""}


def validate_profile(state: CareerState) -> dict:
    try:
        profile = UserProfile.model_validate(state.get("profile") or {}).normalized()
    except ValidationError as e:
        return {"profile": {}, "errors": [f"profile failed validation: {e.error_count()} error(s)"]}
    return {"profile": profile.model_dump()}


# ---------- Session 10: retrieve, fan out, reduce ----------

TOP_ROLES = 3


def route_after_profile(state: CareerState) -> Literal["retrieve_roles", "__end__"]:
    profile = state.get("profile") or {}
    return "retrieve_roles" if profile.get("skills") or profile.get("target_role") else END


def retrieve_roles(state: CareerState, runtime: Runtime[CoachContext]) -> dict:
    """Retrieval is just a node: profile in, candidate postings out. The context picks the backend
    and whose saved job descriptions to search."""
    jobs, notes = search(state["profile"], runtime.context)
    # Only plain fields go into State: never the vectors, and never the full JD text twice.
    keep = ("job_id", "title", "company", "skills", "interests", "similarity", "source")
    update: dict = {"role_candidates": [{k: j.get(k) for k in keep} for j in jobs]}
    if notes:
        update["errors"] = notes
    return update


class GapTask(TypedDict):
    """What ONE parallel score_gap branch sees. A Send carries its own input, not the whole State."""

    profile: dict
    job: dict


def fan_out_gaps(state: CareerState) -> list[Send] | Literal["rank_roles"]:
    """The map step: one Send per candidate posting, all run in the same superstep."""
    jobs = state.get("role_candidates", [])
    if not jobs:
        return "rank_roles"
    return [Send("score_gap", {"profile": state["profile"], "job": job}) for job in jobs]


def score_gap(task: GapTask) -> dict:
    """One posting against one profile. Returns a ONE-item list: the reducer appends it."""
    have = {s["name"] for s in task["profile"].get("skills", [])}
    need = task["job"]["skills"]
    matched = [s for s in need if s in have]
    coverage = len(matched) / len(need) if need else 0.0
    interest = 1.0 if set(task["profile"].get("interests", [])) & set(task["job"]["interests"]) else 0.0
    target = task["profile"].get("target_role", "").lower().strip()
    is_target = 1.0 if target and target in task["job"]["title"].lower() else 0.0
    # Weights are a product decision, not a law: change them and watch the ranking move.
    score = round(0.5 * coverage + 0.2 * task["job"]["similarity"] + 0.1 * interest + 0.2 * is_target, 3)
    role = TargetRole(
        title=task["job"]["title"],
        company=task["job"]["company"],
        job_id=task["job"]["job_id"],
        match_score=min(score, 1.0),
        matched_skills=matched,
        missing_skills=[s for s in need if s not in have],
        similarity=min(task["job"]["similarity"], 1.0),
    )
    return {"gap_results": [role.model_dump()]}


def rank_roles(state: CareerState) -> dict:
    """The reduce step. gap_results keeps growing on a thread (operator.add never forgets), so rank
    only this run's candidates, and keep the latest score for each."""
    current = {j["job_id"] for j in state.get("role_candidates", [])}
    best: dict[str, dict] = {}
    for r in state.get("gap_results", []):
        if r["job_id"] in current:
            best[r["job_id"]] = r  # the latest run wins
    ranked = sorted(best.values(), key=lambda r: (-r["match_score"], r["job_id"]))
    return {"target_roles": ranked[:TOP_ROLES]}


FIRST_STEPS = {
    "machine learning": "Finish one end-to-end model on a public dataset and write up what failed.",
    "pytorch": "Rebuild a small classifier from a PyTorch tutorial, then change one layer and compare.",
    "mlops": "Wrap a model in an API, add a test, and run it in Docker.",
    "docker": "Put one of your projects in a container and run it with docker compose.",
    "statistics": "Redo one analysis with a confidence interval and explain it in plain words.",
    "experimentation": "Design an A/B test for a feature you use daily: metric, sample size, stop rule.",
    "dbt": "Model three raw tables into one clean table with dbt tests.",
    "langgraph": "Rebuild this Career Companion's intake graph from the State contract.",
}


def build_training_plan(state: CareerState) -> dict:
    """Stretch: the missing skills of the top role become a short, ordered plan."""
    roles = state.get("target_roles", [])
    if not roles:
        return {"training_plan": []}
    top = roles[0]
    steps = [
        TrainingStep(
            skill=skill,
            why=f"{top['title']}{' at ' + top['company'] if top['company'] else ''} asks for it, "
            "and your profile does not show it yet.",
            first_step=FIRST_STEPS.get(skill, f"Find one free course on {skill} and build something small with it."),
        ).model_dump()
        for skill in top["missing_skills"][:3]
    ]
    return {"training_plan": steps}


# ---------- wiring ----------

def build_graph() -> StateGraph:
    g = StateGraph(CareerState, context_schema=CoachContext)
    g.add_node("ask_next_question", ask_next_question)
    g.add_node("extract_from_resume", extract_from_resume)
    g.add_node("extract_from_conversation", extract_from_conversation)
    g.add_node("validate_profile", validate_profile)
    g.add_node("retrieve_roles", retrieve_roles)
    g.add_node("score_gap", score_gap)
    g.add_node("rank_roles", rank_roles)
    g.add_node("build_training_plan", build_training_plan)
    # Session 11: the resume loop
    g.add_node("start_resume", start_resume)
    g.add_node("write_resume", write_resume)
    g.add_node("score_resume", score_resume)
    g.add_node("review_resume", review_resume, destinations=("review_resume", "save_resume", END))
    g.add_node("save_resume", save_resume)

    g.add_conditional_edges(
        START, route_request, ["extract_from_resume", "ask_next_question", "extract_from_conversation", "start_resume"]
    )
    g.add_edge("ask_next_question", END)
    g.add_edge("extract_from_resume", "validate_profile")
    g.add_edge("extract_from_conversation", "validate_profile")
    g.add_conditional_edges("validate_profile", route_after_profile)
    g.add_conditional_edges("retrieve_roles", fan_out_gaps, ["score_gap", "rank_roles"])
    g.add_edge("score_gap", "rank_roles")  # rank_roles waits for EVERY score_gap branch
    g.add_edge("rank_roles", "build_training_plan")
    g.add_edge("build_training_plan", END)
    g.add_edge("start_resume", "write_resume")
    g.add_edge("write_resume", "score_resume")
    g.add_conditional_edges("score_resume", route_after_score, ["write_resume", "review_resume"])
    g.add_edge("save_resume", END)
    return g


# LangGraph Studio (langgraph.json) loads this one; Studio brings its own checkpointer.
graph = build_graph().compile()


def postgres_checkpointer(url: str):
    """A checkpointer that keeps every thread in Postgres, so a profile survives restarts.
    setup() creates LangGraph's checkpoint tables the first time; it is safe to call again."""
    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool

    pool = ConnectionPool(url, open=True, kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row})
    saver = PostgresSaver(pool)
    saver.setup()
    return saver


def compile_with_memory(checkpointer=None):
    """The app's graph: same topology, plus a checkpointer so answers survive between calls."""
    return build_graph().compile(checkpointer=checkpointer or InMemorySaver())
