"""
Accounting system registration.

Handles POST /invoices and maps API error codes to human-readable outcomes.
Uses only the standard library (urllib) — no extra dependency.
"""

import json
import urllib.error
import urllib.request

API_BASE = "http://localhost:8080"
API_KEY  = "demo-key-1234"

_HEADERS = {
    "Content-Type": "application/json",
    "X-API-Key":    API_KEY,
}


def register(invoice_data: dict) -> tuple[bool, dict]:
    """
    POST a verified invoice to the accounting API.

    Returns
    -------
    success : bool
    response : dict  — the full API response envelope
    """
    payload = _build_payload(invoice_data)

    try:
        req = urllib.request.Request(
            f"{API_BASE}/invoices",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=_HEADERS,
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            return True, json.loads(resp.read().decode("utf-8"))

    except urllib.error.HTTPError as exc:
        body = json.loads(exc.read().decode("utf-8"))
        return False, body

    except urllib.error.URLError as exc:
        return False, {
            "success": False,
            "data":    None,
            "error":   {"code": "CONNECTION_ERROR", "message": str(exc.reason)},
        }


def _build_payload(data: dict) -> dict:
    """Shape the dict into exactly what POST /invoices expects."""
    return {
        "partner_code":   data["partner_code"],
        "invoice_number": data["invoice_number"],
        "issue_date":     data["issue_date"],
        "due_date":       data["due_date"],
        "currency":       data.get("currency", "JPY"),
        "lines": [
            {
                "description": line["description"],
                "quantity":    line.get("quantity"),
                "unit":        line.get("unit") or "lot",
                "unit_price":  line.get("unit_price"),
                "amount":      line["amount"],
                "tax_code":    line.get("tax_code", "T10"),
            }
            for line in data["lines"]
        ],
        "subtotal":     data["subtotal"],
        "tax_amount":   data["tax_amount"],
        "total_amount": data["total_amount"],
    }
