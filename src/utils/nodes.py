from dotenv import load_dotenv
from langchain.messages import HumanMessage, SystemMessage
from langchain_core.messages import get_buffer_string
from langgraph.types import interrupt
import re

from src.utils.models import get_llm
from src.utils.objects import Analyst, Perspectives
from src.utils.prompts import (
    analyst_instructions,
    answer_instructions,
    intro_conclusion_instructions,
    question_instructions,
    report_writer_instructions,
    section_writer_instructions,
)
from src.utils.states import GenerateAnalystsState, InterviewState, ResearchGraphState
from src.utils.tools import search_web, search_web2  # noqa: F401 - re-exported for graph imports

load_dotenv()


def _ensure_analyst(analyst: Analyst | dict) -> Analyst:
    """Coerce a serialized analyst dict back into an Analyst model."""
    if isinstance(analyst, dict):
        return Analyst.model_validate(analyst)
    return analyst


def create_analysts(state: GenerateAnalystsState):
    """Create analyst personas for the research topic."""
    topic = state["topic"]
    max_analysts = state["max_analysts"]
    human_analyst_feedback = state.get("human_analyst_feedback", "")

    structured_llm = get_llm().with_structured_output(Perspectives)
    system_message = analyst_instructions.format(
        topic=topic,
        human_analyst_feedback=human_analyst_feedback,
        max_analysts=max_analysts,
    )
    analysts = structured_llm.invoke(
        [
            SystemMessage(content=system_message),
            HumanMessage(content=f"Generate exactly {max_analysts} analyst(s)."),
        ]
    )
    return {"analysts": analysts.analysts[:max_analysts]}


def human_feedback(state: GenerateAnalystsState):
    """Interrupt graph execution to collect human approval or revision feedback."""
    feedback = interrupt({
        "question": "Are these analysts okay?",
        "analysts": [
            analyst.model_dump() if hasattr(analyst, "model_dump") else analyst
            for analyst in state.get("analysts", [])
        ],
        "instructions": "Return feedback to regenerate analysts, or return empty/perfect/continue to approve.",
    })

    if feedback is None:
        return {"human_analyst_feedback": None}

    if isinstance(feedback, str):
        feedback = feedback.strip()
        if feedback == "" or feedback.lower() in {"perfect", "continue", "approved", "yes"}:
            return {"human_analyst_feedback": None}
        return {"human_analyst_feedback": feedback}

    return {"human_analyst_feedback": None}


def dummy(state: GenerateAnalystsState):
    """No-op node used as a terminal target after human feedback."""
    pass


def generate_question(state: InterviewState):
    """Generate the next interview question from the analyst persona."""
    analyst = _ensure_analyst(state["analyst"])
    messages = state["messages"]

    system_message = question_instructions.format(goals=analyst.persona)
    question = get_llm().invoke([SystemMessage(content=system_message)] + messages)
    return {"messages": [question]}


def save_interview(state: InterviewState):
    """Serialize the interview message history into a transcript string."""
    interview = get_buffer_string(state["messages"])
    return {"interview": interview}


def write_section(state: InterviewState):
    """Write a report section based on the gathered interview context."""
    context = "\n\n".join(state["context"])
    analyst = _ensure_analyst(state["analyst"])

    system_message = section_writer_instructions.format(focus=analyst.description)
    section = get_llm().invoke(
        [
            SystemMessage(content=system_message),
            HumanMessage(content=f"Use this source to write your section: {context}"),
        ]
    )
    return {"sections": [section.content]}


def generate_answer(state: InterviewState):
    """Answer the analyst's question using retrieved web search context."""
    analyst = _ensure_analyst(state["analyst"])
    messages = state["messages"]
    context = "\n\n".join(state["context"])

    system_message = answer_instructions.format(goals=analyst.persona, context=context)
    answer = get_llm().invoke([SystemMessage(content=system_message)] + messages)
    answer.name = "expert"
    return {"messages": [answer]}


def write_report(state: ResearchGraphState):
    """Synthesize all analyst sections into the main report body."""
    sections = state["sections"]
    topic = state["topic"]
    formatted_str_sections = "\n\n".join(f"{section}" for section in sections)

    system_message = report_writer_instructions.format(topic=topic, context=formatted_str_sections)
    report = get_llm().invoke(
        [
            SystemMessage(content=system_message),
            HumanMessage(content="Write a report based upon these memos."),
        ]
    )
    return {"content": report.content}


def write_introduction(state: ResearchGraphState):
    """Write the report introduction from all analyst sections."""
    sections = state["sections"]
    topic = state["topic"]
    formatted_str_sections = "\n\n".join(f"{section}" for section in sections)

    instructions = intro_conclusion_instructions.format(
        topic=topic, formatted_str_sections=formatted_str_sections
    )
    intro = get_llm().invoke(
        [SystemMessage(content=instructions), HumanMessage(content="Write the report introduction")]
    )
    return {"introduction": intro.content}


def write_conclusion(state: ResearchGraphState):
    """Write the report conclusion from all analyst sections."""
    sections = state["sections"]
    topic = state["topic"]
    formatted_str_sections = "\n\n".join(f"{section}" for section in sections)

    instructions = intro_conclusion_instructions.format(
        topic=topic, formatted_str_sections=formatted_str_sections
    )
    conclusion = get_llm().invoke(
        [SystemMessage(content=instructions), HumanMessage(content="Write the report conclusion")]
    )
    return {"conclusion": conclusion.content}


def finalize_report(state: ResearchGraphState):
    """Combine introduction, body, conclusion, and sources into the final report."""
    content = state["content"]
    if content.startswith("## Insights"):
        content = content.removeprefix("## Insights").lstrip()

    parts = re.split(r"\n+##\s+Sources\s*\n+", content, maxsplit=1)
    if len(parts) == 2:
        content, sources = parts[0].rstrip(), parts[1].strip()
    else:
        sources = None

    final_report = state["introduction"] + "\n\n---\n\n" + content + "\n\n---\n\n" + state["conclusion"]
    if sources:
        final_report += "\n\n## Sources\n" + sources
    return {"final_report": final_report}