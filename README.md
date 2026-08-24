<h1 align="center">Invoice Intake Automation</h1>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.9%2B-3776AB?style=for-the-badge&logo=python&logoColor=white"/>
  <img src="https://img.shields.io/badge/OpenAI-gpt--5.6--luna-412991?style=for-the-badge&logo=openai&logoColor=white"/>
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-555555?style=for-the-badge"/>
  <img src="https://img.shields.io/badge/Cost-~%240.01%20%2F%2012%20invoices-2ea44f?style=for-the-badge"/>
</p>

Reads Japanese invoices (PDF and scanned images) with an LLM and registers them into the accounting system automatically.

**Results on the 12 sample invoices:**
10 registered automatically · 1 duplicate blocked · 1 flagged for human review

---

## Requirements

- Python 3.9 or newer
- An OpenAI API key (not required if using the committed cache — [see Quick start](#quick-start))
- Windows, macOS, or Linux

---

## Quick start

```bash
# macOS / Linux / WSL
python3 run.py

# Windows PowerShell
python run.py
```

[`run.py`](run.py) handles everything:

1. Creates a virtual environment (first run only)
2. Installs `openai`, `pdfplumber`, `pymupdf`
3. Starts [`accounting_api.py`](accounting_api.py) in the background
4. Prompts for your OpenAI API key (hidden input, never written to disk)
5. Runs the full pipeline against all 12 invoices in [`sample_invoices/`](sample_invoices/)
6. Prints a summary and shuts the accounting API down

> **The extraction cache is committed.**
> [`results/extraction_cache.json`](results/extraction_cache.json) is included
> in the repository, so `python3 run.py` completes without an OpenAI API key —
> all 12 invoices are served from cache and registered instantly.
>
> To perform a fresh LLM extraction (requires your own key):
>
> ```bash
> rm results/extraction_cache.json      # macOS / Linux
> del results\extraction_cache.json     # Windows PowerShell
> ```

---

## How it works

```mermaid
flowchart TD
    A([Invoice File\nPDF or image]) --> B{How to read it?}
    B -->|Text-layer PDF| C[pdfplumber\nextracts text directly]
    B -->|Scanned image| D[Read as image]
    B -->|Scanned PDF| E[PyMuPDF\nconverts page to image]
    C --> F[AI extracts fields — gpt-5.6-luna\n• Invoice number\n• Vendor / partner code\n• Total amount and dates\n• All line items]
    D --> F
    E --> F
    F --> G[(Extraction Cache\nKeyed by file hash\nRe-runs skip the AI call)]
    G --> H[Verifier\n• Recalculates totals from line items\n• Auto-corrects AI rounding errors\n• Flags low AI confidence below 70%]
    H -->|Passes verification| I[Submit to accounting system\nPOST /invoices :8080]
    H -->|Unknown vendor or low confidence| L([Review Queue\nresults/review/])
    I -->|Accepted| J([Registered — ACC-XXXX])
    I -->|Already exists| K([Blocked — duplicate invoice])
    L --> M[Human Review UI — localhost:8090\n• Select correct vendor\n• Fix dates if needed\n• Confirm to register]
    M --> I
```

**Source files:**

| File | Role |
|---|---|
| [`run.py`](run.py) | One-command entry point — sets up venv, starts API, runs pipeline |
| [`main.py`](main.py) | Pipeline orchestrator — loops over invoices, prints results |
| [`extractor.py`](extractor.py) | LLM extraction — sends invoice to GPT, returns structured JSON |
| [`verifier.py`](verifier.py) | Math verification — recalculates totals, checks confidence scores |
| [`registrar.py`](registrar.py) | API client — POSTs to accounting API, handles error codes |
| [`review_server.py`](review_server.py) | Human review UI — browser interface for flagged invoices |
| [`accounting_api.py`](accounting_api.py) | Mock accounting API (provided with assignment) |

---

## Output

| Path | Contents |
|---|---|
| [`results/results.json`](results/results.json) | Full results for all 12 invoices |
| [`results/extraction_cache.json`](results/extraction_cache.json) | Cached LLM extractions (keyed by SHA-256) |
| [`results/review/`](results/review/) | Invoices requiring human action |

---

## Reviewing flagged invoices

Invoices the pipeline cannot register automatically — unknown vendor, low AI
confidence, or verification failure — are saved to [`results/review/`](results/review/).
A browser-based review UI is included in [`review_server.py`](review_server.py):

```bash
# The accounting API must be running first
python3 accounting_api.py   # skip if already running via run.py

python3 review_server.py
```

Open `http://localhost:8090`. The interface shows AI confidence scores per field,
lets you select the correct vendor, correct any dates, and register the invoice on
confirm — removing it from the queue automatically.

---

## LLM model

**gpt-5.6-luna** — OpenAI's efficiency-optimised vision model.
Chosen over `gpt-5.6-sol` (reasoning-heavy, 25× more expensive per token)
because invoice extraction is a schema-bound, deterministic task — not a
reasoning problem.

| Scale | Cost |
|---|---|
| Per invoice (average) | ~$0.0012 |
| 1,000 invoices / month | ~$1.17 |

Measured from an actual run over all 12 sample invoices (34,916 input + 5,898 output tokens total).
Scanned images cost roughly 3× more per call than text-layer PDFs due to vision token pricing.

---

## Manual run

If you prefer to control each step individually:

```bash
# 1. Create virtual environment and install dependencies
python3 -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt

# 2. Start the accounting API (separate terminal)
python3 accounting_api.py

# 3. Run the pipeline
export OPENAI_API_KEY="sk-..."    # Windows: $env:OPENAI_API_KEY="sk-..."
python3 main.py
```

To run against a different invoices directory:

```bash
python3 main.py --invoices-dir /path/to/invoices
```

The 12 sample invoices are bundled in [`sample_invoices/`](sample_invoices/).
See [`requirements.txt`](requirements.txt) for the full dependency list.

---

## Submission document

Written responses to all 8 sections of the assignment are in
[`SUBMISSION.md`](SUBMISSION.md).

---

## Demo

<video src="https://github.com/user-attachments/assets/f14a6a65-14ae-4289-8163-7bd2cd810bdc" controls width="100%"></video>

Full run: pipeline execution across all 12 invoices, and the human review UI for the invoice that needed manual attention.
