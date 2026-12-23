# Smart Health Passport

Medical history is usually a plastic folder of papers carried from desk to desk, or the same long form filled in at every clinic. Smart Health Passport turns those papers into one record where **every fact links back to the paper it came from**.

Add prescription photos, lab report PDFs, medicine labels, notes or voice notes, and you get:

- one passport with medicines, allergies, conditions, results and trends
- a list of things to check, such as two different doses or a medicine from an allergy family
- an explanation in plain words, in seven languages
- a one-page Doctor Brief to print or share with a code that expires
- clinic forms filled in for you, never signed or sent

> This is a demo, not medical advice, and not a certified medical product. Please do not upload papers you want to keep private: they are sent to OpenAI to be read.

**[Open the live demo](https://smart-health-passport.onrender.com)** (the free server sleeps, so the first visit can take a minute). Every design decision is explained in simple words in [docs/decisions.html](docs/decisions.html).

## How it works

```
papers -> READER -> check -> (look again) -> ORGANIZER -> passport -> TRANSLATOR   -> brief, plain words
          one page   plain     at most once    plain code     |        FORM-FILLER  -> clinic forms
          at a time  code                      no AI          +-- your answers to open questions
```

| Agent | Job | Uses AI? |
|---|---|---|
| **Reader** | Copies facts from each page into a strict form, with a word-for-word quote | Yes, checked by code |
| **Organizer** | Merges papers, finds conflicts, duplicates, allergy risks and trends | No. The same papers always give the same warnings |
| **Translator and Form-Filler** | Writes explanations and a summary; fills clinic forms | AI writes the sentences, and code rejects any number or medicine that is not in the passport. Form answers are always copied by code |

[LangGraph](https://langchain-ai.github.io/langgraph/) connects the steps and the second-look loop. [LangChain](https://python.langchain.com/) talks to OpenAI.

## How well it works

| Test | Result |
|---|---|
| Reading 288 real, anonymised Indian papers ([EkaCare](https://huggingface.co/datasets/ekacare/medical_records_parsing_validation_set)), 12,252 checks | **92.4%** average per paper. Medicine names 98.1%, lab values 98.1%, how often to take 94.7%, dose 90.0% |
| Reading 118 drawn papers of [Synthea](https://synthea.mitre.org) patients | 408 of 408 medicine names, 540 of 540 lab results, 1 strength missed |
| 1,534 problems planted in 118 patient histories | **All caught**, no false alarms, 472 of 472 harmless cases left alone |
| 236 clinic forms filled in a real browser, 5,192 boxes checked | No wrong box, no form submitted |
| Doctor Brief for 118 patients | All fit on one printed page |
| 60 explanations and summaries for 20 patients, in English and Hindi | 59 without an unsupported claim, judged by a second AI |

How to read these numbers:

- EkaCare is the realistic score. The Synthea papers are clean, so they are easier than real life.
- We wrote both the planted problems and the rules that find them. That shows the rules work as intended, not that they cover every danger.
- For EkaCare, an AI marks the answers with checklists written from doctors' labels. We skip 4,976 checks: blank form rows, sample types the labels only inferred, and details a passport does not keep. At least one label in the set is wrong.
- 36 of the 288 images were used to improve the Reader's instructions.
- The medicine lists cover common brands and families only. They are not a full drug database, and drug interactions are not checked.

The full results are in [evals/results](evals/results).

## Run it yourself

You need [uv](https://docs.astral.sh/uv/) and an OpenAI API key. The sample patients work without a key.

```
uv sync
cp .env.example .env          # then paste your key into .env
uv run uvicorn passport.web:app --reload
```

Open http://127.0.0.1:8000.

```
uv run playwright install chromium
uv run python -m unittest discover -s tests -t .      # tests, free
uv run python -m passport.autofill --sample daniel    # watch the robot fill a clinic form

uv run python -m evals.download                       # get the datasets
uv run python -m evals.organizer                      # free
uv run python -m evals.website                        # free
uv run python -m evals.reading_synthea                # about $1
uv run python -m evals.translator                     # about $0.60
uv run python -m evals.ekacare --all                  # about $4.50
```

## Where things are

| Path | What it does |
|---|---|
| `passport/reader.py` | The Reader's form, rules and checks |
| `passport/organizer.py`, `medicines.py`, `labs.py`, `courses.py` | Merging and warnings |
| `passport/translator.py`, `forms.py`, `autofill.py` | Explanations, the brief and clinic forms |
| `passport/workflow.py` | The LangGraph workflow |
| `passport/store.py`, `service.py`, `web.py`, `static/` | Storage and the website |
| `samples/` | Two made-up patients |
| `evals/`, `tests/` | Quality measurements and tests |

## Privacy choices

- Each browser gets its own passport, and everything is deleted within 24 hours.
- Names, phone numbers and addresses are left out when the AI writes explanations. The Reader has to see the whole page.
- A shared link shows only the Doctor Brief. It expires after 24 hours and can be switched off.
- Uploads, databases, datasets and keys are never stored in Git.
- The database is not encrypted. That is acceptable for a demo that deletes its data, but not for a real product.

## Credits

Test data: EkaCare medical records parsing set (MIT) and Synthea by The MITRE Corporation. Fonts: Anek and Red Hat Mono (SIL Open Font License).
