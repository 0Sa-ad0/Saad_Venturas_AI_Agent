"""
Invoice extractor.

Strategy:
  - Text-layer PDFs (invoice_01-03): extract text with pdfplumber, send to LLM as text.
  - Scanned images (invoice_04-08, 10-12): send image bytes directly to vision LLM.
  - Scanned PDF (invoice_09): convert page to PNG via PyMuPDF, then treat as image.

Reliability features:
  - Extraction cache: each file is hashed (SHA-256); cached results are reused on
    re-runs so no LLM call is made for unchanged invoices.
  - Retry with exponential backoff: transient network errors and rate-limit responses
    are retried up to 3 times (waits: 2 s, 4 s, 8 s).

Model: gpt-5.6-luna — OpenAI's latest efficiency-optimised vision model.
Chosen over reasoning-heavy models (sol) because invoice extraction is a precision
task with a fixed schema, not an open-ended reasoning problem.
"""

import base64
import hashlib
import json
import time
from pathlib import Path

import pymupdf as fitz        # PyMuPDF (fitz alias is deprecated)
import pdfplumber
from openai import OpenAI, APIConnectionError, RateLimitError, APITimeoutError

# ---------------------------------------------------------------------------
# Partner master — mirrors GET /partners so we can match at extraction time
# ---------------------------------------------------------------------------
PARTNERS = [
    {"partner_code": "P-1001", "name": "株式会社山田製作所",             "aliases": ["ヤマダ製作所", "山田製作所"],                 "registration_no": "T1010001000101"},
    {"partner_code": "P-1002", "name": "有限会社佐藤商店",               "aliases": ["佐藤商店"],                                    "registration_no": "T2020002000202"},
    {"partner_code": "P-1003", "name": "東京フーズ株式会社",             "aliases": ["東京フーズ"],                                  "registration_no": "T3030003000303"},
    {"partner_code": "P-1004", "name": "大阪機械工業株式会社",           "aliases": ["大阪機械", "大阪機械工業"],                    "registration_no": "T4040004000404"},
    {"partner_code": "P-1005", "name": "みらいITソリューションズ株式会社", "aliases": ["みらいIT", "みらいITソリューションズ"],       "registration_no": "T5050005000505"},
]

_SYSTEM_PROMPT = """\
You are extracting structured data from a Japanese business invoice.

PARTNER MASTER (match supplier name on invoice to one of these):
{partners}

FIELD GLOSSARY:
  請求書番号 = Invoice number
  発行日     = Issue date
  お支払期日 = Due date
  品名・摘要 = Line description
  数量       = Quantity
  単位       = Unit
  単価       = Unit price
  金額       = Amount
  小計       = Subtotal
  消費税     = Tax amount
  合計 / 御請求金額 = Total
  登録番号   = Tax registration number

Return ONLY a JSON object — no markdown fences, no commentary:
{{
  "invoice_number": "string or null",
  "issue_date": "YYYY-MM-DD or null",
  "due_date": "YYYY-MM-DD or null",
  "partner_code": "P-XXXX matched from partner master, or null",
  "supplier_name_raw": "supplier name exactly as printed",
  "currency": "JPY",
  "lines": [
    {{
      "description": "string",
      "quantity": integer_or_null,
      "unit": "string",
      "unit_price": integer_or_null,
      "amount": integer,
      "tax_code": "T10 or T08"
    }}
  ],
  "subtotal": integer,
  "tax_amount": integer,
  "total_amount": integer,
  "confidence": {{
    "invoice_number": 0-100,
    "partner_code": 0-100,
    "total_amount": 0-100
  }}
}}

RULES:
- All monetary values: integers in JPY (no decimals, no commas).
- Dates: YYYY-MM-DD. Convert Japanese era dates (e.g. 令和8年1月7日 → 2026-01-07;
  令和 = 2018 + year number).
- Tax code: T10 (10% standard rate) or T08 (8% reduced rate on food/drink).
  Default to T10 if unclear.
- Partner matching: compare supplier name / registration number against the partner
  master above; set partner_code to the matching code. If no match, set null.
- quantity and unit_price may be null if not stated on the invoice.
- amount is always required for every line.
- confidence: before returning, rate your own confidence (0-100) for each of the
  three most critical fields:
    * invoice_number — how clearly is the invoice number printed and readable?
    * partner_code   — how certain are you about the supplier-to-partner match?
    * total_amount   — how clearly is the total amount readable?
  100 = certain, 80 = fairly confident, 60 = uncertain, below 60 = cannot read clearly.
"""

_RETRY_EXCEPTIONS = (APIConnectionError, RateLimitError, APITimeoutError)
_MAX_RETRIES      = 3


class InvoiceExtractor:
    """Extracts structured invoice data using LLM vision with caching and retry."""

    def __init__(self, api_key: str = "", model: str = "gpt-5.6-luna", cache_path: Path | None = None):
        self._api_key    = api_key
        self._client     = None          # created lazily — only when cache misses
        self.model       = model
        self.usage_log: list[dict] = []
        self._cache_path = cache_path
        self._cache: dict = self._load_cache()

    @property
    def client(self) -> OpenAI:
        """Instantiate the OpenAI client only when an actual LLM call is needed."""
        if self._client is None:
            if not self._api_key:
                raise RuntimeError(
                    "OPENAI_API_KEY is required for new invoice extraction (cache miss).\n"
                    "Set it with: export OPENAI_API_KEY='sk-...'"
                )
            self._client = OpenAI(api_key=self._api_key)
        return self._client

    # ------------------------------------------------------------------
    # Public
    # ------------------------------------------------------------------

    def extract(self, path: Path) -> dict:
        """Dispatch to the right extraction strategy, checking cache first."""
        file_hash = _sha256(path)

        if file_hash in self._cache:
            print("(cached)", end=" ", flush=True)
            return self._cache[file_hash]

        result = self._extract_uncached(path)
        self._cache[file_hash] = result
        self._save_cache()
        return result

    # ------------------------------------------------------------------
    # PDF / image dispatch
    # ------------------------------------------------------------------

    def _extract_uncached(self, path: Path) -> dict:
        suffix = path.suffix.lower()
        if suffix == ".pdf":
            return self._handle_pdf(path)
        if suffix in (".jpg", ".jpeg", ".png", ".webp"):
            return self._handle_image(path)
        raise ValueError(f"Unsupported file type: {suffix}")

    def _handle_pdf(self, path: Path) -> dict:
        text = _pdf_text(path)
        if text and len(text.strip()) > 80:
            return self._call_text(text, path.name)
        png_bytes = _pdf_to_png(path)
        return self._call_vision(png_bytes, "image/png", path.name)

    def _handle_image(self, path: Path) -> dict:
        mime  = "image/jpeg" if path.suffix.lower() in (".jpg", ".jpeg") else "image/png"
        return self._call_vision(path.read_bytes(), mime, path.name)

    # ------------------------------------------------------------------
    # LLM calls (with retry)
    # ------------------------------------------------------------------

    def _system_prompt(self) -> str:
        return _SYSTEM_PROMPT.format(partners=json.dumps(PARTNERS, ensure_ascii=False, indent=2))

    def _call_text(self, text: str, filename: str) -> dict:
        def _call():
            return self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": self._system_prompt()},
                    {"role": "user",   "content": f"File: {filename}\n\n{text}"},
                ],
                response_format={"type": "json_object"},
            )
        response = self._with_retry(_call, filename)
        self._record_usage(filename, response.usage)
        return json.loads(response.choices[0].message.content)

    def _call_vision(self, image_bytes: bytes, mime: str, filename: str) -> dict:
        b64 = base64.b64encode(image_bytes).decode()

        def _call():
            return self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": self._system_prompt()},
                    {
                        "role": "user",
                        "content": [
                            {"type": "text",      "text": f"File: {filename}"},
                            {"type": "image_url", "image_url": {
                                "url":    f"data:{mime};base64,{b64}",
                                "detail": "high",
                            }},
                        ],
                    },
                ],
                response_format={"type": "json_object"},
            )
        response = self._with_retry(_call, filename)
        self._record_usage(filename, response.usage)
        return json.loads(response.choices[0].message.content)

    # ------------------------------------------------------------------
    # Retry
    # ------------------------------------------------------------------

    def _with_retry(self, call_func, filename: str):
        for attempt in range(_MAX_RETRIES):
            try:
                return call_func()
            except _RETRY_EXCEPTIONS as exc:
                if attempt == _MAX_RETRIES - 1:
                    raise
                wait = 2 ** (attempt + 1)   # 2 s, 4 s, 8 s
                print(f"\n    [{filename}] transient error ({exc.__class__.__name__}) "
                      f"— retrying in {wait}s (attempt {attempt + 1}/{_MAX_RETRIES - 1}) ...",
                      flush=True)
                time.sleep(wait)

    # ------------------------------------------------------------------
    # Cache
    # ------------------------------------------------------------------

    def _load_cache(self) -> dict:
        if self._cache_path and self._cache_path.exists():
            try:
                return json.loads(self._cache_path.read_text(encoding="utf-8"))
            except Exception:
                return {}
        return {}

    def _save_cache(self) -> None:
        if self._cache_path:
            self._cache_path.parent.mkdir(parents=True, exist_ok=True)
            self._cache_path.write_text(
                json.dumps(self._cache, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

    def _record_usage(self, filename: str, usage) -> None:
        self.usage_log.append({
            "file":          filename,
            "input_tokens":  usage.prompt_tokens,
            "output_tokens": usage.completion_tokens,
        })


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _pdf_text(path: Path) -> str:
    try:
        with pdfplumber.open(path) as pdf:
            return "\n".join(page.extract_text() or "" for page in pdf.pages)
    except Exception:
        return ""


def _pdf_to_png(path: Path) -> bytes:
    """Render first PDF page to PNG at 2× zoom for better OCR quality."""
    doc  = fitz.open(str(path))
    page = doc[0]
    pix  = page.get_pixmap(matrix=fitz.Matrix(2.0, 2.0))
    return pix.tobytes("png")
