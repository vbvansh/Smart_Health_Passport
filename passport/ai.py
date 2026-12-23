"""The only place that talks to OpenAI.

Agents ask for a filled-in form (a Pydantic model) and get one back. Keeping
this in one file means one place to count the cost, handle errors, change the
model, or swap in a fake during tests.
"""

import base64
import os
import threading
from pathlib import Path
from typing import Literal, Protocol, TypeVar

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from openai import OpenAI, OpenAIError
from pydantic import BaseModel

DEFAULT_MODEL = "gpt-6.1-terra"
TRANSCRIBE_MODEL = "gpt-4o-mini-transcribe"
# Dollars per million tokens (reading, writing). Unknown models count as the dearest.
PRICES = {"gpt-6-luna": (0.1, 0.5), "gpt-6.1-terra": (1, 5), "gpt-6.2-sol": (2, 10)}
DEAREST = (8, 40)

Form = TypeVar("Form", bound=BaseModel)
Effort = Literal["low", "medium", "high"]


class AIUnavailable(RuntimeError):
    """Raised when OpenAI cannot answer. The message is safe to show to people."""


class SpendingLimitReached(AIUnavailable):
    pass


class AI(Protocol):
    """What the agents need. Tests provide a fake with the same method."""

    def fill(
        self, form: type[Form], rules: str, text: str, image: bytes | None = None, effort: Effort = "low"
    ) -> Form: ...


class OpenAIClient:
    def __init__(self, model: str | None = None, spending_limit: float | None = None) -> None:
        load_dotenv()
        self.api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not self.api_key:
            raise AIUnavailable("The AI is not set up: OPENAI_API_KEY is missing.")
        self.model = model or os.environ.get("OPENAI_MODEL", "").strip() or DEFAULT_MODEL
        self.spending_limit = spending_limit
        self.spent = 0.0
        self._lock = threading.Lock()

    def _count(self, usage: dict | None) -> None:
        price_in, price_out = PRICES.get(self.model, DEAREST)
        if usage:
            cost = usage["input_tokens"] * price_in + usage["output_tokens"] * price_out
            with self._lock:
                self.spent += cost / 1_000_000

    def fill(
        self, form: type[Form], rules: str, text: str, image: bytes | None = None, effort: Effort = "low"
    ) -> Form:
        if self.spending_limit is not None and self.spent >= self.spending_limit:
            raise SpendingLimitReached("The AI spending limit for this run was reached.")
        content: list[dict] = [{"type": "text", "text": text}]
        if image:
            data = base64.b64encode(image).decode()
            content.append(
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{data}", "detail": "high"}}
            )
        chat = ChatOpenAI(
            model=self.model,
            api_key=self.api_key,
            reasoning_effort=effort,
            max_completion_tokens=20_000,
            timeout=150,
            max_retries=3,
        ).with_structured_output(form, method="json_schema", strict=True, include_raw=True)
        try:
            answer = chat.invoke([SystemMessage(rules), HumanMessage(content)])
        except OpenAIError as error:
            raise AIUnavailable(f"The AI service did not answer ({type(error).__name__}).") from error
        self._count(getattr(answer["raw"], "usage_metadata", None))
        if answer["parsed"] is None:
            raise AIUnavailable("The AI gave an answer that did not fit the form.")
        return answer["parsed"]

    def transcribe(self, path: Path) -> str:
        """Turn a voice note into text."""
        try:
            with path.open("rb") as sound:
                result = OpenAI(api_key=self.api_key, timeout=120).audio.transcriptions.create(
                    model=TRANSCRIBE_MODEL, file=sound
                )
        except OpenAIError as error:
            raise AIUnavailable(f"The voice note could not be read ({type(error).__name__}).") from error
        return result.text.strip()
