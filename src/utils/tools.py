from functools import lru_cache

from langchain.messages import SystemMessage
from langchain_tavily import TavilySearch

from src.utils.models import get_llm
from src.utils.prompts import search_instructions
from src.utils.states import InterviewState, SearchQuery

search_instructions_system_message = SystemMessage(content=search_instructions)


@lru_cache(maxsize=1)
def get_tavily_search() -> TavilySearch:
    """Return a lazily initialized TavilySearch tool."""
    return TavilySearch(max_results=3)


def _run_web_search(state: InterviewState) -> dict:
    """Generate a search query from interview messages and retrieve formatted docs."""
    structured_llm = get_llm().with_structured_output(SearchQuery)
    search_query = structured_llm.invoke([search_instructions_system_message] + state["messages"])
    query_text = (
        search_query.search_query.strip()
        if search_query and search_query.search_query
        else str(state["messages"][-1].content)[:200]
    )

    data = get_tavily_search().invoke({"query": query_text})
    search_docs = data.get("results", data) if isinstance(data, dict) else data
    if not isinstance(search_docs, list):
        search_docs = []

    formatted_search_docs = "\n\n---\n\n".join(
        f'<Document href="{doc.get("url", "")}"/>\n{doc.get("content", "")}\n</Document>'
        for doc in search_docs
        if isinstance(doc, dict)
    )
    return {"context": [formatted_search_docs]}


def search_web(state: InterviewState) -> dict:
    """Retrieve docs from web search."""
    return _run_web_search(state)


def search_web2(state: InterviewState) -> dict:
    """Retrieve docs from a parallel web search branch."""
    return _run_web_search(state)