"""Downloads the two public datasets into data/, which Git ignores.

EkaCare needs a free Hugging Face account that accepted the dataset's conditions,
with its read token saved as HF_TOKEN in .env.

    uv run python -m evals.download
"""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
from dotenv import load_dotenv

from evals.common import DATA

SYNTHEA = "https://synthetichealth.github.io/synthea-sample-data/downloads/latest/synthea_sample_data_csv_latest.zip"
EKACARE = "https://huggingface.co/{}datasets/ekacare/medical_records_parsing_validation_set/{}"


def fetch(url: str, target: Path, headers: dict | None = None) -> None:
    if target.exists():
        return print(f"Already here: {target.name}")
    target.parent.mkdir(parents=True, exist_ok=True)
    with httpx.stream("GET", url, headers=headers, follow_redirects=True, timeout=120) as answer:
        answer.raise_for_status()
        partial = target.with_suffix(".part")
        with partial.open("wb") as file:
            for block in answer.iter_bytes():
                file.write(block)
    partial.replace(target)
    print(f"Downloaded {target.name}")


def main() -> None:
    load_dotenv()
    fetch(SYNTHEA, DATA / "synthea" / "synthea.zip")
    token = os.environ.get("HF_TOKEN", "")
    if not token:
        return print("Skipped EkaCare: HF_TOKEN is not set in .env.")
    headers = {"Authorization": f"Bearer {token}"}
    listing = json.loads(httpx.get(EKACARE.format("api/", "tree/main"), headers=headers).raise_for_status().text)
    names = [f["path"] for f in listing if f["path"].startswith("test-")]
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(lambda n: fetch(EKACARE.format("", f"resolve/main/{n}"), DATA / "ekacare" / n, headers), names))


if __name__ == "__main__":
    main()
