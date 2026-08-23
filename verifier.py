"""
Verification layer.

The accounting API recalculates all amounts from line items and rejects anything
that does not match. This module runs the same recalculation before we POST,
so that mismatches are caught and corrected (or flagged for human review) locally
rather than discovered only from an API error.

Primary verification: maths.
Secondary checks: required fields present, dates well-formed.
"""

import math
import re
from datetime import date
from typing import Any

TAX_RATES: dict[str, float] = {"T10": 0.10, "T08": 0.08}
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def verify(extracted: dict) -> tuple[bool, list[str], dict]:
    """
    Verify and auto-correct extracted invoice data.

    Returns
    -------
    is_valid : bool
        True if the invoice can be POSTed (no fatal errors remain).
    issues : list[str]
        All issues found, including auto-corrected ones.
    corrected : dict
        The data with amount fields corrected where the AI was wrong.
    """
    data = dict(extracted)          # shallow copy
    issues: list[str] = []

    lines = data.get("lines") or []

    # ------------------------------------------------------------------ #
    # 1. Amount maths (auto-corrected — same logic as the API)           #
    # ------------------------------------------------------------------ #
    if lines:
        calc_subtotal = sum(_int(line.get("amount", 0)) for line in lines)
        if _int(data.get("subtotal")) != calc_subtotal:
            issues.append(
                f"subtotal corrected: AI={data.get('subtotal')} → {calc_subtotal}"
            )
            data["subtotal"] = calc_subtotal

        subtotal_by_code: dict[str, int] = {}
        for line in lines:
            code = line.get("tax_code", "T10")
            subtotal_by_code[code] = subtotal_by_code.get(code, 0) + _int(line.get("amount", 0))

        calc_tax = sum(
            math.floor(sub * TAX_RATES.get(code, 0.10))
            for code, sub in subtotal_by_code.items()
        )
        if _int(data.get("tax_amount")) != calc_tax:
            issues.append(
                f"tax_amount corrected: AI={data.get('tax_amount')} → {calc_tax}"
            )
            data["tax_amount"] = calc_tax

        calc_total = calc_subtotal + calc_tax
        if _int(data.get("total_amount")) != calc_total:
            issues.append(
                f"total_amount corrected: AI={data.get('total_amount')} → {calc_total}"
            )
            data["total_amount"] = calc_total
    else:
        issues.append("FATAL: no line items extracted")

    # ------------------------------------------------------------------ #
    # 2. Required fields (fatal if missing)                              #
    # ------------------------------------------------------------------ #
    for field in ("partner_code", "invoice_number", "issue_date", "due_date"):
        if not data.get(field):
            issues.append(f"FATAL: '{field}' is missing or null")

    # ------------------------------------------------------------------ #
    # 2b. Per-line required fields (fatal if missing)                    #
    #     Mirrors what the accounting API itself requires per line, so   #
    #     a missing amount is caught here instead of silently becoming   #
    #     ¥0 in the recalculated subtotal above. Also checks type, since  #
    #     the API rejects a float/string amount even if it's numerically #
    #     correct — VALIDATION_ERROR expects a real int, not "1250.0".   #
    # ------------------------------------------------------------------ #
    for i, line in enumerate(lines):
        if not isinstance(line.get("description"), str) or not line["description"].strip():
            issues.append(f"FATAL: line {i} is missing 'description'")
        if line.get("amount") is None:
            issues.append(f"FATAL: line {i} is missing 'amount'")
        elif not _is_int(line.get("amount")):
            issues.append(f"FATAL: line {i} 'amount' must be an integer, got {line.get('amount')!r}")
        for optional in ("quantity", "unit_price"):
            val = line.get(optional)
            if val is not None and not _is_int(val):
                issues.append(f"FATAL: line {i} '{optional}' must be an integer or null, got {val!r}")

    # ------------------------------------------------------------------ #
    # 3. Date format and order (fatal if malformed or due < issue)       #
    # ------------------------------------------------------------------ #
    for field in ("issue_date", "due_date"):
        val = data.get(field)
        if val and not _valid_date(val):
            issues.append(f"FATAL: '{field}' has invalid format: {val!r}")

    issue_date, due_date = data.get("issue_date"), data.get("due_date")
    if issue_date and due_date and _valid_date(issue_date) and _valid_date(due_date):
        if date.fromisoformat(due_date) < date.fromisoformat(issue_date):
            issues.append(
                f"FATAL: due_date ({due_date}) is before issue_date ({issue_date})"
            )

    # ------------------------------------------------------------------ #
    # 4. Tax code validity                                               #
    # ------------------------------------------------------------------ #
    unknown_codes = {
        line.get("tax_code")
        for line in lines
        if line.get("tax_code") not in TAX_RATES
    }
    if unknown_codes:
        issues.append(f"FATAL: unknown tax codes in lines: {unknown_codes}")

    # ------------------------------------------------------------------ #
    # 5. Confidence check — flag low-confidence extractions for review    #
    # ------------------------------------------------------------------ #
    _LOW_CONFIDENCE = 70
    confidence = data.get("confidence") or {}
    key_fields  = ("invoice_number", "partner_code", "total_amount")
    for field in key_fields:
        score = confidence.get(field)
        if isinstance(score, (int, float)) and score < _LOW_CONFIDENCE:
            issues.append(
                f"FATAL: low confidence on '{field}' ({int(score)}%) "
                f"— the AI is uncertain about this value. Human review required."
            )

    fatal = any(i.startswith("FATAL") for i in issues)
    return not fatal, issues, data


# ------------------------------------------------------------------ #
# Helpers                                                            #
# ------------------------------------------------------------------ #

def _int(val: Any) -> int:
    """Safely coerce to int for maths; floats are truncated. Used only for
    the subtotal/tax/total recalculation above — NOT for validating that a
    field is actually the right type, which is what _is_int is for."""
    try:
        return int(val)
    except (TypeError, ValueError):
        return 0


def _is_int(val: Any) -> bool:
    """True int, not a float/str/bool — mirrors accounting_api.py's _is_int
    exactly, since that's the exact rule the live API enforces."""
    return isinstance(val, int) and not isinstance(val, bool)


def _valid_date(val: str) -> bool:
    if not _DATE_RE.match(val):
        return False
    try:
        date.fromisoformat(val)
        return True
    except ValueError:
        return False
