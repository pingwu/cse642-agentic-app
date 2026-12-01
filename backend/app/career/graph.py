"""Session 9 graph: dual-path intake that always ends in one validated UserProfile.

    START -> route_intake --resume------> extract_from_resume -------\
                          --need answer-> ask_next_question -> END    > validate_profile -> END
                          --all answered> extract_from_conversation -/

The conversation path is a loop across invocations: each call appends one answer
(intake_answers has an operator.add reducer), the router checks how many are in, and
either asks the next question and stops, or extracts. The checkpointer, keyed by
thread_id, carries the answers between calls.
"""
from typing import Literal

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from pydantic import ValidationError

from .llm import CoachContext, complete_json
from .state import CareerState, UserProfile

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


# ---------- wiring ----------

def build_graph() -> StateGraph:
    g = StateGraph(CareerState, context_schema=CoachContext)
    g.add_node("ask_next_question", ask_next_question)
    g.add_node("extract_from_resume", extract_from_resume)
    g.add_node("extract_from_conversation", extract_from_conversation)
    g.add_node("validate_profile", validate_profile)

    g.add_conditional_edges(START, route_intake)
    g.add_edge("ask_next_question", END)
    g.add_edge("extract_from_resume", "validate_profile")
    g.add_edge("extract_from_conversation", "validate_profile")
    g.add_edge("validate_profile", END)
    return g


# LangGraph Studio (langgraph.json) loads this one; Studio brings its own checkpointer.
graph = build_graph().compile()


def compile_with_memory(checkpointer=None):
    """The app's graph: same topology, plus a checkpointer so answers survive between calls."""
    return build_graph().compile(checkpointer=checkpointer or InMemorySaver())
