"""Module 7.3 (Corrective RAG) + Module 8 (Agentic RAG) with LangGraph.

Corrective RAG graph:

    START -> retrieve -> grade --(relevant docs)----------------> generate -> END
                           \\--(none relevant, tries left)--> rewrite -> retrieve
                            \\-(none relevant, no tries left)-> generate ("I don't know")
"""
from __future__ import annotations

from typing import TypedDict

from langchain_core.documents import Document
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.retrievers import BaseRetriever
from langgraph.graph import END, START, StateGraph

from rag.generation import format_docs, generate
from rag.providers import to_text

GRADE_PROMPT = """You are grading whether a passage is relevant to a question.
Question: {question}

Passage:
{passage}

Does the passage contain information that helps answer the question? Answer yes or no."""

REWRITE_PROMPT = """The search for this question found nothing relevant.
Rewrite it as a better search query: use other words and add likely keywords.
Reply with the new query only.

Question: {question}"""


class CragState(TypedDict, total=False):
    question: str          # original question (used for the final answer)
    query: str             # current search query (may be rewritten)
    documents: list[Document]
    attempts: int
    answer: str
    sources: list[dict]


def build_crag_graph(retriever: BaseRetriever, llm: BaseChatModel, max_rewrites: int = 2):
    def retrieve(state: CragState) -> CragState:
        query = state.get("query") or state["question"]
        return {"query": query, "documents": retriever.invoke(query)}

    def grade(state: CragState) -> CragState:
        kept = []
        for doc in state["documents"]:
            reply = to_text(llm.invoke(GRADE_PROMPT.format(question=state["question"], passage=doc.page_content[:1500])))
            if reply.lower().startswith("yes"):
                kept.append(doc)
        return {"documents": kept}

    def rewrite(state: CragState) -> CragState:
        new_query = to_text(llm.invoke(REWRITE_PROMPT.format(question=state["query"])))
        return {"query": new_query, "attempts": state.get("attempts", 0) + 1}

    def answer(state: CragState) -> CragState:
        return generate(state["question"], state["documents"], llm)

    def route_after_grade(state: CragState) -> str:
        if state["documents"]:
            return "generate"
        if state.get("attempts", 0) < max_rewrites:
            return "rewrite"
        # Exercise: add a web-search node here as the fallback (the "C" in CRAG).
        return "generate"

    graph = StateGraph(CragState)
    graph.add_node("retrieve", retrieve)
    graph.add_node("grade", grade)
    graph.add_node("rewrite", rewrite)
    graph.add_node("generate", answer)
    graph.add_edge(START, "retrieve")
    graph.add_edge("retrieve", "grade")
    graph.add_conditional_edges("grade", route_after_grade, {"generate": "generate", "rewrite": "rewrite"})
    graph.add_edge("rewrite", "retrieve")
    graph.add_edge("generate", END)
    return graph.compile()


def build_tool_agent(retriever: BaseRetriever, llm: BaseChatModel):
    """8.2 RAG as a tool: the agent decides when (and how often) to search.
    Needs a model with tool calling (Claude, GPT, many Ollama models)."""
    from langchain.agents import create_agent
    from langchain_core.tools import tool

    @tool
    def search_company_docs(query: str) -> str:
        """Search the company's internal documents (HR, IT, expense policies, products, FAQ).
        Use this for any question about the company. Returns numbered passages with sources."""
        return format_docs(retriever.invoke(query))

    return create_agent(
        llm,
        tools=[search_company_docs],
        system_prompt=("You help employees with questions about the company. Search the documents before "
                       "answering company questions; you may search several times with different queries. "
                       "Cite sources by file name. If the documents don't have the answer, say so."),
    )
