# Submission

- Name: T. I. Saad
- Submission date (YYYY-MM-DD): 2026-08-24
- Hours actually spent: 8
- Repository / how to run it: https://github.com/0Sa-ad0/Saad_Venturas_AI_Agent — see README.md

## 1. Understanding the request

The client described a manual data-entry problem: accounting staff type invoices by hand every month, causing overtime and a near-miss double payment.

The surface request was "use AI to read invoices." The problem actually worth solving is different: **removing the human bottleneck from a structured, repeatable task while keeping a human in the loop for the cases that genuinely need judgment.**

That distinction shaped every decision. I did not try to automate everything — I tried to automate what is safe to automate and flag what is not.

## 2. What you would have asked the client

| What you wanted to ask | The assumption you made | Why |
|---|---|---|
| What is the expected monthly invoice volume? | 100–500 invoices/month | Determines whether sequential processing is acceptable or whether concurrency and queuing are needed |
| Do any invoices mix 10% and 8% tax lines on the same document? | Yes, possible | invoice_08 has food and non-food lines — the system handles mixed tax codes per line |
| What should happen to invoices from suppliers not in the partner master? | Flag for human review; do not silently skip | Failing silently is worse than failing loudly — the Accounts Payable (AP) team needs to know |
| Is due_date ever absent from some supplier formats? | Treat as null and flag | Some of the scanned invoices had no explicit due date printed |
| Are credit notes or supplementary invoices included? | Out of scope for this version | Not represented in the sample data; adding them would change the schema |

## 3. Scoping decisions

**What you built**

- Type detection: pdfplumber extracts text from text-layer PDFs; PyMuPDF renders scanned PDFs to PNG; JPEG images are sent directly. All three paths converge on a single LLM call.
- Extraction: gpt-5.6-luna with a structured prompt providing the Japanese field glossary and the full partner master. Returns JSON.
- Verification: independent recalculation of subtotal, tax (floor per tax code, per the API spec), and total before any POST. Mismatches are auto-corrected and logged.
- Registration: POST /invoices with full error mapping. Each invoice result is logged with its accounting ID or error code.
- Single command: `python3 main.py` — starts the pipeline end to end.
- Human review UI: `review_server.py` serves a web UI at localhost:8090 for invoices the pipeline could not register automatically (unknown vendor, low confidence, verification failure). It lists the review queue, lets a human correct the vendor/dates, and POSTs to the accounting API on confirm.
- Confidence scoring: the extraction prompt asks the model to self-rate `invoice_number`, `partner_code`, and `total_amount` (0-100). `verifier.py` treats anything under 70 as fatal and routes it to the review queue instead of auto-registering it.

**What you left out, and why**

- Folder watching / email ingestion: Not requested in the client brief for this assignment. The pipeline accepts a directory path as input, which is the correct primitive to build on.
- Fuzzy supplier name matching with a suggested match (e.g. "did you mean P-1006?") for unknown vendors: the review UI currently requires the human to pick the vendor from a dropdown with no suggestion. Straightforward to add, not done given the time budget.

**A verification pass before submitting**

Before submitting, I re-ran the pipeline end to end on a fresh, non-cached extraction and checked this document's own claims against what the code actually does — the same standard (Section 5) applies to the AI's invoice output, applied to my own draft. It caught four real issues, all now fixed: `extractor.py`'s partner master was missing `registration_no`, which the prompt referenced but never received; `verifier.py` didn't validate per-line `amount`/`quantity`/`unit_price` types or catch a due-date-before-issue-date error, both enforced by the live API; `run.py` crashed if `venv/` was copied from a different OS (it was, across my Linux and Windows machines); and an earlier draft claimed the review UI and confidence scoring were cut, when both were built. Recording this rather than quietly correcting it — the assignment is about not trusting a first pass at face value, including my own.

## 4. Design and technology choices

**Flow:**

```mermaid
flowchart LR
    A([Invoice]) --> B[Type detection\ntext PDF · scanned PDF · image]
    B --> C[Text or vision extraction\ngpt-5.6-luna → JSON]
    C --> D[verifier.py\nrecalculate all amounts]
    D --> E[POST /invoices]
    E --> F([Result logged])
```

**Model: gpt-5.6-luna**

I chose gpt-5.6-luna over alternatives for the following reasons:

- vs. gpt-5.6-sol: Sol is the reasoning-heavy variant. Invoice field extraction is a precision task with a fixed schema — not an open-ended reasoning problem. Luna produces equivalent extraction quality at roughly 1/25th the cost.
- vs. local models (Ollama llava, qwen-vision): Tested the available local models. Japanese OCR quality on scanned business documents was insufficient — misread kanji in amounts and dates.
- vs. dedicated OCR services (Google Document AI, Azure AI Vision): These add a separate API dependency and require a second LLM call to turn OCR output into structured JSON. The vision LLM does both in one step, which is simpler and cheaper at this volume.

**Libraries:**

- pdfplumber: better Japanese text extraction from PDFs than pypdf — handles mixed-width characters correctly.
- PyMuPDF (pymupdf): renders scanned PDFs to PNG at 2× zoom for better OCR quality; no system dependencies beyond pip.
- openai: official client.
- urllib (stdlib): used for all API calls to the accounting system — no extra dependency.

**Decided against:**

- LangChain / LlamaIndex: unnecessary abstraction for a focused, single-purpose pipeline.
- Async processing: at 12 invoices sequential is fast enough; adding async would complicate error handling without benefit.

## 5. How you used AI, and how you checked it

**What you delegated to AI**

- Reading Japanese text from scanned images (OCR)
- Converting Japanese era dates to ISO 8601 (e.g. 令和8年1月7日 → 2026-01-07)
- Matching supplier names on invoices to entries in the partner master
- Extracting line items including quantity, unit, unit price, amount, and tax code

Separately from the invoice-reading model, I used an AI coding assistant (Claude Code) to help implement `extractor.py`/`verifier.py`/`registrar.py`/`review_server.py` from my own design, and for the pre-submission verification pass described in Section 3 — checking the finished code and this document against each other and against the actual API spec. Every fix it proposed was re-tested against the live accounting API and a real LLM call before I accepted it, never on the assistant's word alone — the same verify-don't-trust-at-face-value standard applied throughout this document.

**How you verified the output**

The primary verification is mathematical, not heuristic. The accounting API spec states exactly how it recalculates amounts: subtotal = sum of line amounts; tax = floor(subtotal × rate) per tax code; total = subtotal + tax. verifier.py implements this identical logic before any POST. If the AI's numbers do not match, they are corrected and the correction is logged. This means the API will never reject a submission for AMOUNT_MISMATCH from a rounding error.

Secondary checks: required fields present, dates match YYYY-MM-DD, tax codes are T10 or T08, partner_code exists in the master.

**A case where the AI got it wrong — or rather, where trusting the printed total would have been wrong**

invoice_09 (scanned PDF from 大阪機械工業): the extracted `total_amount` was 147,497. Recalculating from the lines: subtotal = 134,088; tax = floor(134,088 × 0.10) = 13,408; total = 147,496 — a ¥1 difference. I initially assumed this was an AI transcription slip. But I re-ran extraction later on a completely independent, non-cached LLM call, and it returned the exact same ¥147,497. A random arithmetic error wouldn't reproduce identically across independent calls — this is almost certainly what's actually printed on the supplier's invoice. In other words, the supplier's own total was computed with a different rounding convention than the client's accounting system requires (which floors tax per code), and the AI read it correctly. Either way — AI error or a real supplier/system rounding mismatch — the outcome is the same: the verifier catches the ¥1 discrepancy against the API's own rule, corrects it to 147,496, and the invoice registers successfully (ACC-0008). This is exactly why verification is done by recalculating from first principles rather than trusting any single source (AI or supplier) at face value.

## 6. Integrating with the accounting system

| Invoice | Result | How you handled it |
|---|---|---|
| invoice_01.pdf | Registered — ACC-0001 | Clean extraction, all amounts correct |
| invoice_02.pdf | Registered — ACC-0002 | 26 line items; all amounts matched |
| invoice_03.pdf | Registered — ACC-0003 | Mixed T10/T08 lines handled correctly |
| invoice_04.jpg | Registered — ACC-0004 | Scanned image, partner matched via alias |
| invoice_05.jpg | Registered — ACC-0005 | Clean |
| invoice_06.jpg | Registered — ACC-0006 | Clean |
| invoice_07.jpg | DUPLICATE_INVOICE | Same invoice number YM-2026-0107 and partner P-1001 as invoice_01. The API correctly rejected it. This is the double-payment scenario the client described. In production: log the duplicate, notify the AP team for manual review, do not re-submit. |
| invoice_08.jpg | Registered — ACC-0007 | Mixed tax rates (T10 and T08); tax calculated correctly per code |
| invoice_09.pdf | Registered — ACC-0008 | AI total off by ¥1; verifier auto-corrected before POST |
| invoice_10.jpg | Not registered — human review required | Supplier 新星ロジスティクス株式会社 is not in the partner master. The system logged the extracted data and flagged it. Resolution: AP team registers the vendor in the accounting system, then re-run for this invoice. |
| invoice_11.jpg | Registered — ACC-0009 | Clean |
| invoice_12.jpg | Registered — ACC-0010 | Clean |

## 7. Cost, limits, and risk in production

- **Cost per invoice** (gpt-5.6-luna, $0.20/1M input, $1.20/1M output) — measured from an actual run over all 12 sample invoices, not estimated:
  - Text-layer PDF: ~1,350 input + ~850 output tokens on average (varies a lot with line-item count — a 26-line invoice cost 1,700 output tokens on its own vs. ~350–500 for a 2–4 line one)
  - Scanned image (vision, `detail: high`): ~3,600 input + ~370 output tokens on average — higher than a text call because every image is billed near the max vision-token tier regardless of how little text is on the page
  - Actual total across all 12: 34,916 input + 5,898 output tokens = **$0.0141**, or **~$0.0012 per invoice** on average

- **Monthly cost at 1,000 invoices per month**: ~$1.17 (at this batch's average per-invoice cost; skews higher if the mix shifts toward scanned images, since those cost roughly 3x more per call than a typical text-layer PDF)

- **Processing time per invoice**: 3–5 seconds (text PDF), 6–10 seconds (scanned image, includes base64 encoding and higher token count)

- **Where this breaks first**: OpenAI rate limits. At high concurrency the default RPM limit for gpt-5.6-luna will throttle requests. The current pipeline is sequential which avoids this, but slows throughput at scale. At 1,000 invoices/month processed in a nightly batch, sequential is fine. At real-time ingestion across hundreds of suppliers simultaneously, a queue with rate-limited workers is needed.

- **How you would find out if something was registered incorrectly**: Monthly reconciliation — export all registered invoices from the accounting system and cross-reference totals against the original invoice scans. Any discrepancy triggers human review of that specific record. The pipeline already logs the original extracted JSON alongside the registered amounts, so diffs are traceable.

## 8. What you would do with another 8 hours

1. **Fuzzy supplier matching with human confirmation.** For invoice_10, the system knows the supplier name but cannot find a partner code. A fuzzy match against all partner names and aliases, surfacing the top candidate with a confidence score, would let the review UI prompt "Did you mean 新星ロジスティクス株式会社 → P-1006?" instead of a plain dropdown. This handles the common case of a new supplier variant or a typo in the partner master.

2. **Editable line items in the review UI, re-verified before submit.** The review screen currently lets a human correct the vendor and dates but leaves line items and totals read-only. If an invoice is in the queue for a reason unrelated to amounts, that's fine — but if it also has a math issue, the human has no way to fix it there and would hit a confusing `AMOUNT_MISMATCH` from the accounting API with no field to correct. The review submit path should re-run `verifier.py` on whatever the human edits, the same way `main.py` does.

3. **Automated tests.** There are currently no tests in the codebase. `verifier.py`'s recalculation logic (the core correctness guarantee of this whole pipeline) and the accounting API's error-code mapping in `registrar.py` are exactly the kind of pure, deterministic logic that should have unit tests before this goes anywhere near production invoice volume.
