"""Shared helpers for all evals: one spending limit, and results saved as JSON."""

import json
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from passport.ai import OpenAIClient

ROOT = Path(__file__).parent.parent
DATA = ROOT / "data"
RESULTS = ROOT / "evals" / "results"
LEDGER = DATA / "spending.json"
TOTAL_BUDGET = 10.0  # Dollars, for every eval run on this computer added together.


def spent_so_far() -> float:
    return sum(e["dollars"] for e in json.loads(LEDGER.read_text())) if LEDGER.exists() else 0.0


@contextmanager
def paid_client(purpose: str, model: str | None = None):
    """An AI client that refuses to go over the total budget and writes down what it spent."""
    client = OpenAIClient(model=model, spending_limit=TOTAL_BUDGET - spent_so_far())
    try:
        yield client
    finally:
        entries = json.loads(LEDGER.read_text()) if LEDGER.exists() else []
        entries.append(
            {"when": datetime.now(UTC).isoformat(timespec="seconds"), "purpose": purpose,
             "model": client.model, "dollars": round(client.spent, 5)}
        )  # fmt: skip
        LEDGER.parent.mkdir(exist_ok=True)
        LEDGER.write_text(json.dumps(entries, indent=1))
        print(f"This run cost ${client.spent:.3f}. Total so far ${spent_so_far():.2f} of ${TOTAL_BUDGET:.0f}.")


def save_result(name: str, result: dict) -> None:
    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / f"{name}.json"
    path.write_text(json.dumps({"date": datetime.now(UTC).date().isoformat()} | result, indent=2) + "\n", "utf-8", newline="\n")
    print(f"Saved {path.relative_to(ROOT)}")
