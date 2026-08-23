#!/usr/bin/env python3
"""
Invoice intake automation — single entry point.

Quickest way to run:
    python3 run.py          # handles venv + deps + API + key prompt automatically

Manual run:
    python3 accounting_api.py               (terminal 1 — keep open)
    export OPENAI_API_KEY="sk-..."
    python3 main.py                         (terminal 2)
    python3 main.py --invoices-dir /path    (custom invoice folder)
"""

import argparse
import json
import os
import sys
from pathlib import Path

# Not every terminal defaults to UTF-8 (older Windows consoles in particular).
# This pipeline's whole job is printing Japanese text and special characters
# (→, ¥) to the console, so force UTF-8 output with a safe fallback instead
# of letting an unrepresentable character crash the run mid-invoice.
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from extractor import InvoiceExtractor
from verifier  import verify
from registrar import register

_HERE = Path(__file__).resolve().parent
# Prefer the copy bundled inside this folder (works no matter how the repo is
# checked out); fall back to the sibling assessment/invoices layout used in
# local development, where submission/ and assessment/ sit side by side.
_DEFAULT_INVOICES = (
    _HERE / "sample_invoices"
    if (_HERE / "sample_invoices").is_dir()
    else _HERE.parent / "assessment" / "invoices"
)
_RESULTS_DIR      = Path(__file__).resolve().parent / "results"
_CACHE_FILE       = _RESULTS_DIR / "extraction_cache.json"
_REVIEW_DIR       = _RESULTS_DIR / "review"


def main() -> None:
    args    = _parse_args()
    api_key = os.environ.get("OPENAI_API_KEY", "")

    invoices_dir = Path(args.invoices_dir)
    if not invoices_dir.is_dir():
        _die(f"Invoices directory not found: {invoices_dir}")

    _RESULTS_DIR.mkdir(exist_ok=True)
    _REVIEW_DIR.mkdir(exist_ok=True)

    invoice_files = sorted(invoices_dir.glob("invoice_*"))
    if not invoice_files:
        _die(f"No invoice files found in {invoices_dir}")

    print(f"Accounting API  : http://localhost:8080")
    print(f"LLM model       : gpt-5.6-luna")
    print(f"Invoices found  : {len(invoice_files)}")
    print(f"Cache           : results/extraction_cache.json")
    print()

    extractor = InvoiceExtractor(api_key=api_key, cache_path=_CACHE_FILE)
    results   = []

    for path in invoice_files:
        result = _process(path, extractor)
        results.append(result)
        _print_result(result)

    _save_results(results, extractor.usage_log)
    _print_summary(results, extractor)


# ---------------------------------------------------------------------------
# Core pipeline per invoice
# ---------------------------------------------------------------------------

def _process(path: Path, extractor: InvoiceExtractor) -> dict:
    result: dict = {
        "file":                path.name,
        "extracted":           None,
        "verification_issues": [],
        "registered":          False,
        "accounting_id":       None,
        "api_error":           None,
        "pipeline_error":      None,
        "review_saved":        False,
    }

    try:
        # Step 1 — Extract
        print(f"  Extracting   {path.name} ...", end=" ", flush=True)
        extracted = extractor.extract(path)
        result["extracted"] = extracted
        print("done")

        # Step 2 — Verify and auto-correct amounts
        print(f"  Verifying    {path.name} ...", end=" ", flush=True)
        is_valid, issues, corrected = verify(extracted)
        result["verification_issues"] = issues
        print("done" if is_valid else "ISSUES FOUND")

        if not is_valid:
            result["pipeline_error"] = "Verification failed — see verification_issues"
            _save_for_review(path.name, extracted, issues, _classify_verification_failure(issues))
            result["review_saved"] = True
            return result

        # Step 3 — Register
        print(f"  Registering  {path.name} ...", end=" ", flush=True)
        success, response = register(corrected)
        result["registered"] = success

        if success:
            result["accounting_id"] = response.get("data", {}).get("accounting_id")
            print(f"OK  ({result['accounting_id']})")
        else:
            error      = response.get("error", {})
            error_code = error.get("code", "UNKNOWN")
            result["api_error"] = f"{error_code}: {error.get('message')}"
            if error_code == "DUPLICATE_INVOICE":
                print("duplicate detected")
            else:
                print(f"could not register  ({error_code})")

            # Save to review queue for non-duplicate failures
            # Duplicates are expected and don't need human action
            if error_code != "DUPLICATE_INVOICE":
                _save_for_review(path.name, corrected, [], error_code)
                result["review_saved"] = True

    except Exception as exc:
        result["pipeline_error"] = str(exc)
        print(f"ERROR: {exc}")
        if result.get("extracted"):
            _save_for_review(path.name, result["extracted"], [], "PIPELINE_ERROR")
            result["review_saved"] = True

    return result


# ---------------------------------------------------------------------------
# Review queue — for invoices that need human action
# ---------------------------------------------------------------------------

def _save_for_review(filename: str, data: dict, issues: list, reason: str) -> None:
    """
    Saves extracted invoice data to results/review/ so the AP team can
    manually process invoices that the pipeline could not register.
    """
    stem = Path(filename).stem
    out  = _REVIEW_DIR / f"{stem}_review.json"
    payload = {
        "file":             filename,
        "reason":           reason,
        "action_required":  _review_action(reason),
        "extracted_data":   data,
        "issues":           issues,
    }
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _review_action(reason: str) -> str:
    actions = {
        "PARTNER_NOT_FOUND":   "Supplier not in partner master. Register the vendor in the accounting system, then re-run.",
        "LOW_CONFIDENCE":      "The AI was not confident about a critical field (invoice number, vendor match, or total). Review the extracted data against the original invoice before registering.",
        "VERIFICATION_FAILED": "Required fields missing or dates malformed. Review extracted data and correct manually.",
        "PIPELINE_ERROR":      "Unexpected error during processing. Check the extracted data and register manually.",
    }
    return actions.get(reason, f"Registration failed with code {reason}. Review and process manually.")


def _classify_verification_failure(issues: list) -> str:
    """
    verify() reports every fatal problem it finds, but a human reviewer needs
    to know WHICH one to act on, not just that "something" failed. Pick the
    most specific, actionable reason code so the review UI shows something
    like "Unknown vendor" instead of a generic "Verification failed".
    """
    fatals = [i for i in issues if i.startswith("FATAL")]
    if any("'partner_code' is missing or null" in i for i in fatals):
        return "PARTNER_NOT_FOUND"
    if any("low confidence" in i for i in fatals):
        return "LOW_CONFIDENCE"
    return "VERIFICATION_FAILED"


# ---------------------------------------------------------------------------
# Output helpers
# ---------------------------------------------------------------------------

def _print_result(result: dict) -> None:
    extracted  = result.get("extracted") or {}
    inv_number = extracted.get("invoice_number", "unknown")
    supplier   = extracted.get("supplier_name_raw", "unknown supplier")
    api_error  = result.get("api_error") or ""
    issues     = result.get("verification_issues", [])

    if result["registered"]:
        print(f"  [REGISTERED]     {result['file']}  →  {result['accounting_id']}")
        for issue in issues:
            if "corrected" in issue:
                # e.g. "total_amount corrected: AI=147497 → 147496"
                # Rewrite as: "Auto-corrected: AI total ¥147,497 → ¥147,496 (rounding error caught)"
                parts = issue.split("AI=")
                if len(parts) == 2:
                    nums = parts[1].split(" → ")
                    if len(nums) == 2:
                        field = parts[0].replace("corrected:", "").strip().split("_")[0]
                        print(f"    Extracted total: ¥{int(nums[0]):,} — recalculated correctly as ¥{int(nums[1]):,}.")
                        print(f"    Registered with the corrected value.")
                    else:
                        print(f"    note: {issue}")
                else:
                    print(f"    note: {issue}")

    elif "DUPLICATE_INVOICE" in api_error:
        print(f"  [DUPLICATE]      {result['file']}")
        print(f"    This invoice ({inv_number} from {supplier}) was already registered in this session.")
        print(f"    It looks like the same invoice was submitted twice. Please verify before resubmitting.")

    elif result.get("review_saved"):
        print(f"  [NEEDS REVIEW]   {result['file']}  →  saved to results/review/")
        for issue in issues:
            if "partner_code" in issue:
                print(f"    Vendor '{supplier}' (invoice {inv_number}) is not registered in the accounting system.")
                print(f"    Step 1: Add this vendor to the partner master via your accounting system.")
                print(f"    Step 2: Run this pipeline again — it will pick up and register this invoice automatically.")
            else:
                print(f"    {issue}")

    else:
        print(f"  [FAILED]         {result['file']}")
        if result.get("pipeline_error"):
            print(f"    {result['pipeline_error']}")
        for issue in issues:
            print(f"    {issue}")

    print()



def _save_results(results: list[dict], usage_log: list[dict]) -> None:
    out = _RESULTS_DIR / "results.json"
    out.write_text(
        json.dumps({"results": results, "usage_log": usage_log}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Results saved       → {out}")
    if any(r.get("review_saved") for r in results):
        print(f"Review files saved  → {_REVIEW_DIR}")


def _print_summary(results: list[dict], extractor: InvoiceExtractor) -> None:
    n          = len(results)
    registered = sum(1 for r in results if r["registered"])
    review     = sum(1 for r in results if r.get("review_saved"))
    total_in   = sum(u["input_tokens"]  for u in extractor.usage_log)
    total_out  = sum(u["output_tokens"] for u in extractor.usage_log)

    print()
    print("=" * 60)
    print("PIPELINE SUMMARY")
    print("=" * 60)
    print(f"  Total invoices  : {n}")
    print(f"  Registered      : {registered}")
    print(f"  Review queue    : {review}  (see results/review/)")
    print(f"  Input tokens    : {total_in:,}")
    print(f"  Output tokens   : {total_out:,}")
    print("=" * 60)


# ---------------------------------------------------------------------------
# Utilities
# ---------------------------------------------------------------------------

def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Invoice intake automation")
    p.add_argument(
        "--invoices-dir",
        default=str(_DEFAULT_INVOICES),
        help=f"Path to the invoices folder (default: {_DEFAULT_INVOICES})",
    )
    return p.parse_args()


def _die(msg: str) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


if __name__ == "__main__":
    main()
