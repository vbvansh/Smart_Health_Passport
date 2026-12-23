"""Connects the agents with LangGraph.

Reading one page is a small loop: read, check, and look again if the check
found something suspicious. Many pages run through that loop at the same time.
When every page is done, the Organizer builds the passport.

    each page:  look -> check -> (look again, at most once) -> done
    all pages:  split -> [each page] -> organize
"""

import operator
from collections.abc import Callable
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from passport.ai import AI, AIUnavailable
from passport.documents import Page, UnreadableFile
from passport.organizer import Decision, PageResult, organize
from passport.reader import PageReading, facts_with_labels, find_problems, quote_is_on_page, read_page
from passport.schema import HealthPassport, PatientProfile

MAX_LOOKS = 2


class PageJob(TypedDict):
    """One page to read. `open_page` loads the picture only when it is needed."""

    upload_id: str
    file_name: str
    number: int
    count: int
    open_page: Callable[[], Page]


class PageState(TypedDict, total=False):
    job: PageJob
    page: Page
    reading: PageReading
    problems: list[str]
    looks: int
    error: str
    results: list[PageResult]


class PassportState(TypedDict, total=False):
    patient_id: str
    jobs: list[PageJob]
    earlier: list[PageResult]
    decisions: dict[str, Decision]
    edits: PatientProfile
    results: Annotated[list[PageResult], operator.add]
    passport: HealthPassport


def build_page_loop(ai: AI):
    def look(state: PageState) -> PageState:
        looks = state.get("looks", 0) + 1
        try:
            page = state.get("page") or state["job"]["open_page"]()
            reading = read_page(ai, page, state.get("problems"))
        except (UnreadableFile, AIUnavailable) as error:
            # If only the second look failed, the first reading is still good to use.
            return {"looks": looks, "problems": [], "error": "" if state.get("reading") else str(error)}
        return {"page": page, "reading": reading, "looks": looks}

    def check(state: PageState) -> PageState:
        if state.get("error") or not state.get("page"):
            return {"problems": []}
        return {"problems": find_problems(state["reading"], state["page"])}

    def look_again(state: PageState) -> str:
        return "look" if state["problems"] and state["looks"] < MAX_LOOKS else "finish"

    def finish(state: PageState) -> PageState:
        job, page, reading = state["job"], state.get("page"), state.get("reading")
        text = page.text if page else None
        missing = [
            fact.raw_quote
            for _, fact in (facts_with_labels(reading) if reading else [])
            if text and not quote_is_on_page(fact.raw_quote, text)
        ]
        result = PageResult(
            upload_id=job["upload_id"], file_name=job["file_name"], page_number=job["number"],
            page_count=job["count"], reading=reading, has_text=bool(text), missing_quotes=missing,
            looks=state["looks"], error=state.get("error") or None,
        )  # fmt: skip
        return {"results": [result]}

    graph = StateGraph(PageState)
    graph.add_node("look", look)
    graph.add_node("check", check)
    graph.add_node("finish", finish)
    graph.add_edge(START, "look")
    graph.add_edge("look", "check")
    graph.add_conditional_edges("check", look_again, ["look", "finish"])
    graph.add_edge("finish", END)
    return graph.compile()


def build_workflow(ai: AI):
    page_loop = build_page_loop(ai)

    def read(state: PageState) -> PassportState:
        return {"results": page_loop.invoke({"job": state["job"]})["results"]}

    def split(state: PassportState) -> list[Send] | str:
        return [Send("read", {"job": job}) for job in state.get("jobs", [])] or "organize"

    def organize_node(state: PassportState) -> PassportState:
        pages = state.get("earlier", []) + state.get("results", [])
        pages.sort(key=lambda p: (p.upload_id, p.page_number))
        return {
            "passport": organize(state["patient_id"], pages, state.get("decisions"), state.get("edits")),
        }

    graph = StateGraph(PassportState)
    graph.add_node("read", read)
    graph.add_node("organize", organize_node)
    graph.add_conditional_edges(START, split, ["read", "organize"])
    graph.add_edge("read", "organize")
    graph.add_edge("organize", END)
    return graph.compile()
