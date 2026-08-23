#!/usr/bin/env python3
"""
Human Review Server — Invoice Intake Automation

Serves a web UI for reviewing and correcting invoices that the pipeline
could not register automatically (unknown vendor, low AI confidence, etc.).

Usage:
    python3 review_server.py

Then open http://localhost:8090 in your browser.

The accounting API (accounting_api.py) must also be running on port 8080.
"""

import json
import os
import urllib.request
import urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

REVIEW_DIR      = Path(__file__).resolve().parent / "results" / "review"
ACCOUNTING_API  = "http://localhost:8080"
ACCOUNTING_KEY  = "demo-key-1234"
PORT            = 8090

PARTNERS = [
    {"code": "P-1001", "name": "株式会社山田製作所"},
    {"code": "P-1002", "name": "有限会社佐藤商店"},
    {"code": "P-1003", "name": "東京フーズ株式会社"},
    {"code": "P-1004", "name": "大阪機械工業株式会社"},
    {"code": "P-1005", "name": "みらいITソリューションズ株式会社"},
]

# ── HTML / CSS / JS (inline) ──────────────────────────────────────────────────

HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Invoice Review — Accounting Automation</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600&display=swap" rel="stylesheet">
<style>
  *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }

  :root {
    --bg:        #0d1117;
    --bg2:       #161b22;
    --bg3:       #21262d;
    --border:    #30363d;
    --text:      #e6edf3;
    --muted:     #8b949e;
    --accent:    #58a6ff;
    --green:     #3fb950;
    --orange:    #d29922;
    --red:       #f85149;
    --radius:    8px;
  }

  body {
    font-family: 'Inter', system-ui, sans-serif;
    background: var(--bg);
    color: var(--text);
    display: flex;
    flex-direction: column;
    height: 100vh;
    overflow: hidden;
  }

  /* ── Header ── */
  header {
    background: var(--bg2);
    border-bottom: 1px solid var(--border);
    padding: 14px 24px;
    display: flex;
    align-items: center;
    gap: 12px;
    flex-shrink: 0;
  }
  header .logo { font-size: 18px; font-weight: 600; color: var(--text); }
  header .tag  { font-size: 11px; padding: 2px 8px; border-radius: 20px;
                  background: rgba(88,166,255,.15); color: var(--accent);
                  border: 1px solid rgba(88,166,255,.3); }
  header .queue-badge {
    margin-left: auto;
    font-size: 12px; color: var(--muted);
  }
  header .queue-badge span {
    color: var(--orange); font-weight: 600;
  }

  /* ── Layout ── */
  .layout {
    display: flex;
    flex: 1;
    overflow: hidden;
  }

  /* ── Sidebar ── */
  aside {
    width: 260px;
    background: var(--bg2);
    border-right: 1px solid var(--border);
    display: flex;
    flex-direction: column;
    flex-shrink: 0;
    overflow-y: auto;
  }
  .sidebar-title {
    padding: 14px 16px 10px;
    font-size: 11px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: .08em;
    color: var(--muted);
  }
  .invoice-item {
    padding: 12px 16px;
    border-bottom: 1px solid var(--border);
    cursor: pointer;
    transition: background .15s;
  }
  .invoice-item:hover   { background: var(--bg3); }
  .invoice-item.active  { background: rgba(88,166,255,.1);
                           border-left: 3px solid var(--accent); }
  .invoice-item .fname  { font-size: 13px; font-weight: 500; margin-bottom: 4px; }
  .invoice-item .reason { font-size: 11px; color: var(--orange); }
  .invoice-item .conf   { font-size: 11px; color: var(--muted); margin-top: 2px; }
  .empty-state {
    padding: 32px 16px;
    text-align: center;
    color: var(--muted);
    font-size: 13px;
    line-height: 1.6;
  }
  .empty-state .check { font-size: 32px; margin-bottom: 8px; color: var(--green); }

  /* ── Main panel ── */
  main {
    flex: 1;
    overflow-y: auto;
    padding: 28px 32px;
  }
  .placeholder {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    height: 100%;
    gap: 12px;
    color: var(--muted);
    font-size: 14px;
    text-align: center;
  }
  .placeholder .icon { font-size: 48px; opacity: .4; }

  /* ── Form ── */
  .form-header {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    margin-bottom: 24px;
    gap: 16px;
  }
  .form-header h2 { font-size: 16px; font-weight: 600; }
  .reason-badge {
    font-size: 11px;
    padding: 4px 10px;
    border-radius: 20px;
    background: rgba(210,153,34,.15);
    color: var(--orange);
    border: 1px solid rgba(210,153,34,.3);
    white-space: nowrap;
    flex-shrink: 0;
  }

  .action-note {
    background: rgba(88,166,255,.08);
    border: 1px solid rgba(88,166,255,.2);
    border-radius: var(--radius);
    padding: 12px 16px;
    font-size: 12px;
    color: var(--muted);
    line-height: 1.6;
    margin-bottom: 24px;
  }

  .section-label {
    font-size: 11px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: .08em;
    color: var(--muted);
    margin-bottom: 12px;
    padding-bottom: 8px;
    border-bottom: 1px solid var(--border);
  }

  .grid-2 {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 12px 20px;
    margin-bottom: 20px;
  }
  .field { display: flex; flex-direction: column; gap: 5px; }
  label  { font-size: 12px; color: var(--muted); }
  input, select {
    background: var(--bg3);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    color: var(--text);
    font-family: inherit;
    font-size: 13px;
    padding: 8px 12px;
    outline: none;
    transition: border-color .15s;
    width: 100%;
  }
  input:focus, select:focus { border-color: var(--accent); }
  select option { background: var(--bg3); }

  .conf-pill {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    font-size: 11px;
    padding: 2px 8px;
    border-radius: 20px;
    margin-top: 4px;
  }
  .conf-high   { background: rgba(63,185,80,.15);  color: var(--green); }
  .conf-medium { background: rgba(210,153,34,.15); color: var(--orange); }
  .conf-low    { background: rgba(248,81,73,.15);  color: var(--red); }

  /* ── Line items ── */
  .lines-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 12px;
    margin-bottom: 20px;
  }
  .lines-table th {
    text-align: left;
    padding: 8px 10px;
    background: var(--bg3);
    border: 1px solid var(--border);
    color: var(--muted);
    font-weight: 500;
  }
  .lines-table td {
    padding: 8px 10px;
    border: 1px solid var(--border);
    color: var(--text);
  }
  .lines-table tr:hover td { background: rgba(255,255,255,.02); }
  .tax-badge {
    display: inline-block;
    padding: 1px 6px;
    border-radius: 4px;
    font-size: 10px;
    background: rgba(88,166,255,.15);
    color: var(--accent);
  }

  /* ── Totals ── */
  .totals-grid {
    display: grid;
    grid-template-columns: 1fr 1fr 1fr;
    gap: 12px;
    margin-bottom: 24px;
  }
  .total-card {
    background: var(--bg3);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 12px 16px;
  }
  .total-card .tc-label { font-size: 11px; color: var(--muted); margin-bottom: 4px; }
  .total-card .tc-value { font-size: 16px; font-weight: 600; }

  /* ── Submit ── */
  .submit-row {
    display: flex;
    gap: 12px;
    align-items: center;
    padding-top: 8px;
    border-top: 1px solid var(--border);
  }
  button {
    font-family: inherit;
    font-size: 13px;
    font-weight: 500;
    padding: 9px 20px;
    border-radius: var(--radius);
    border: none;
    cursor: pointer;
    transition: opacity .15s, transform .1s;
  }
  button:active { transform: scale(.98); }
  .btn-primary {
    background: var(--accent);
    color: #0d1117;
  }
  .btn-primary:hover:not(:disabled) { opacity: .85; }
  .btn-primary:disabled { opacity: .4; cursor: not-allowed; }

  /* ── Toast ── */
  #toast {
    position: fixed;
    bottom: 24px;
    right: 24px;
    padding: 12px 20px;
    border-radius: var(--radius);
    font-size: 13px;
    font-weight: 500;
    transform: translateY(80px);
    opacity: 0;
    transition: all .3s cubic-bezier(.34,1.56,.64,1);
    z-index: 100;
    max-width: 360px;
  }
  #toast.show { transform: translateY(0); opacity: 1; }
  #toast.success { background: rgba(63,185,80,.9); color: #0d1117; }
  #toast.error   { background: rgba(248,81,73,.9); color: #fff; }
</style>
</head>
<body>

<header>
  <div class="logo">Invoice Review</div>
  <div class="tag">Human Review Queue</div>
  <div class="queue-badge">Pending: <span id="pending-count">—</span></div>
</header>

<div class="layout">
  <aside>
    <div class="sidebar-title">Review Queue</div>
    <div id="sidebar-list"></div>
  </aside>

  <main id="main-panel">
    <div class="placeholder">
      <div class="icon">
        <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">
          <rect x="5" y="3" width="14" height="18" rx="2"/>
          <path d="M9 3v1a1 1 0 0 0 1 1h4a1 1 0 0 0 1-1V3"/>
          <path d="M8.5 11h7M8.5 14.5h7M8.5 18h4"/>
        </svg>
      </div>
      <div>Select an invoice from the queue<br>to review and confirm it.</div>
    </div>
  </main>
</div>

<div id="toast"></div>

<script>
let items = [];
let current = null;

const partners = __PARTNERS_JSON__;

async function loadItems() {
  const res = await fetch('/api/items');
  items = await res.json();
  renderSidebar();
}

function renderSidebar() {
  const el = document.getElementById('sidebar-list');
  document.getElementById('pending-count').textContent = items.length;
  if (items.length === 0) {
    const checkSvg = '<svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M8.5 12.5l2.5 2.5 5-5"/></svg>';
    const checkSvgLg = '<svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M8 12.5l2.5 2.5 5-5.5"/></svg>';
    el.innerHTML = `<div class="empty-state"><div class="check">${checkSvg}</div>All invoices are cleared.<br>Nothing needs review.</div>`;
    document.getElementById('main-panel').innerHTML = `<div class="placeholder"><div class="icon" style="color:var(--green);opacity:1">${checkSvgLg}</div><div>Review queue is empty.<br>All invoices have been processed.</div></div>`;
    return;
  }
  el.innerHTML = items.map((item, i) => {
    const conf = item.extracted_data?.confidence || {};
    const minConf = Math.min(...Object.values(conf).filter(v => typeof v === 'number'));
    const confStr = isFinite(minConf) ? `Min confidence: ${minConf}%` : '';
    return `<div class="invoice-item ${current === i ? 'active' : ''}" onclick="selectItem(${i})">
      <div class="fname">${item.file}</div>
      <div class="reason">${humanReason(item.reason)}</div>
      ${confStr ? `<div class="conf">${confStr}</div>` : ''}
    </div>`;
  }).join('');
}

function humanReason(reason) {
  const map = {
    'PARTNER_NOT_FOUND':   'Unknown vendor',
    'LOW_CONFIDENCE':      'Low confidence',
    'VERIFICATION_FAILED': 'Verification failed',
    'PIPELINE_ERROR':      'Processing error',
  };
  return map[reason] || reason;
}

function confClass(score) {
  if (!score && score !== 0) return '';
  if (score >= 80) return 'conf-high';
  if (score >= 60) return 'conf-medium';
  return 'conf-low';
}

function confIcon(kind) {
  const shapes = {
    check: '<circle cx="12" cy="12" r="9"/><path d="M8.5 12.5l2.5 2.5 5-5"/>',
    warn:  '<path d="M12 3.5 21 19H3z"/><path d="M12 9.5v4.5M12 17h.01"/>',
    x:     '<circle cx="12" cy="12" r="9"/><path d="M9 9l6 6M15 9l-6 6"/>',
  };
  return `<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:-1px">${shapes[kind]}</svg>`;
}

function confLabel(score) {
  if (!score && score !== 0) return 'N/A';
  if (score >= 80) return `${score}% ${confIcon('check')}`;
  if (score >= 60) return `${score}% ${confIcon('warn')}`;
  return `${score}% ${confIcon('x')}`;
}

function selectItem(i) {
  current = i;
  renderSidebar();
  renderForm(items[i]);
}

function renderForm(item) {
  const d = item.extracted_data || {};
  const conf = d.confidence || {};
  const lines = d.lines || [];

  const partnerOptions = partners.map(p =>
    `<option value="${p.code}" ${d.partner_code === p.code ? 'selected' : ''}>${p.code} — ${p.name}</option>`
  ).join('');

  const linesRows = lines.map(l => `
    <tr>
      <td>${l.description || ''}</td>
      <td>${l.quantity ?? '—'}</td>
      <td>${l.unit || ''}</td>
      <td>${l.unit_price != null ? '¥' + l.unit_price.toLocaleString() : '—'}</td>
      <td>¥${(l.amount || 0).toLocaleString()}</td>
      <td><span class="tax-badge">${l.tax_code || 'T10'}</span></td>
    </tr>`).join('');

  document.getElementById('main-panel').innerHTML = `
    <div class="form-header">
      <div>
        <h2>${item.file}</h2>
        <div style="font-size:12px;color:var(--muted);margin-top:4px;">${item.action_required || ''}</div>
      </div>
      <div class="reason-badge">${humanReason(item.reason)}</div>
    </div>

    <div class="action-note">
      Review the extracted data below. Correct any fields that look wrong, then click
      <strong>Confirm &amp; Register</strong> to submit to the accounting system.
    </div>

    <div class="section-label">Invoice Details</div>
    <div class="grid-2">
      <div class="field">
        <label>Invoice Number</label>
        <input id="f-invoice_number" value="${d.invoice_number || ''}">
        ${conf.invoice_number != null ? `<span class="conf-pill ${confClass(conf.invoice_number)}">AI confidence: ${confLabel(conf.invoice_number)}</span>` : ''}
      </div>
      <div class="field">
        <label>Partner (Vendor)</label>
        <select id="f-partner_code">
          <option value="">— select vendor —</option>
          ${partnerOptions}
        </select>
        ${conf.partner_code != null ? `<span class="conf-pill ${confClass(conf.partner_code)}">AI confidence: ${confLabel(conf.partner_code)}</span>` : ''}
      </div>
      <div class="field">
        <label>Issue Date</label>
        <input id="f-issue_date" type="date" value="${d.issue_date || ''}">
      </div>
      <div class="field">
        <label>Due Date</label>
        <input id="f-due_date" type="date" value="${d.due_date || ''}">
      </div>
    </div>

    <div class="section-label">Line Items <span style="font-weight:400;color:var(--muted);text-transform:none;font-size:11px;">(read-only — edit source invoice if needed)</span></div>
    <table class="lines-table">
      <thead>
        <tr>
          <th>Description</th><th>Qty</th><th>Unit</th><th>Unit Price</th><th>Amount</th><th>Tax</th>
        </tr>
      </thead>
      <tbody>${linesRows}</tbody>
    </table>

    <div class="section-label">Totals</div>
    <div class="totals-grid">
      <div class="total-card">
        <div class="tc-label">Subtotal</div>
        <div class="tc-value">¥${(d.subtotal || 0).toLocaleString()}</div>
      </div>
      <div class="total-card">
        <div class="tc-label">Tax</div>
        <div class="tc-value">¥${(d.tax_amount || 0).toLocaleString()}</div>
      </div>
      <div class="total-card">
        <div class="tc-label">Total</div>
        <div class="tc-value" style="color:var(--accent)">¥${(d.total_amount || 0).toLocaleString()}
        ${conf.total_amount != null ? `<span class="conf-pill ${confClass(conf.total_amount)}" style="font-size:10px;">${confLabel(conf.total_amount)}</span>` : ''}</div>
      </div>
    </div>

    <div class="submit-row">
      <button class="btn-primary" onclick="registerInvoice('${item.file}')">
        Confirm &amp; Register →
      </button>
      <span style="font-size:12px;color:var(--muted)">
        This will POST to the accounting system and remove from the review queue.
      </span>
    </div>`;
}

async function registerInvoice(filename) {
  const item = items.find(i => i.file === filename);
  if (!item) return;

  const d = item.extracted_data || {};
  const payload = {
    ...d,
    partner_code:   document.getElementById('f-partner_code').value,
    invoice_number: document.getElementById('f-invoice_number').value,
    issue_date:     document.getElementById('f-issue_date').value,
    due_date:       document.getElementById('f-due_date').value,
  };

  if (!payload.partner_code) {
    showToast('Please select a vendor before registering.', 'error'); return;
  }

  const btn = document.querySelector('.btn-primary');
  btn.disabled = true;
  btn.textContent = 'Registering…';

  try {
    const res  = await fetch('/api/register', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({file: filename, payload}),
    });
    const data = await res.json();

    if (data.success) {
      showToast(`Registered as ${data.accounting_id}`, 'success');
      await loadItems();
      if (items.length > 0) selectItem(0);
    } else {
      showToast(`Failed: ${data.error}`, 'error');
      btn.disabled = false;
      btn.textContent = 'Confirm & Register →';
    }
  } catch(e) {
    showToast('Network error — is the accounting API running?', 'error');
    btn.disabled = false;
    btn.textContent = 'Confirm & Register →';
  }
}

function showToast(msg, type) {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.className   = `show ${type}`;
  setTimeout(() => el.className = '', 3500);
}

loadItems();
</script>
</body>
</html>"""

# ── HTTP handler ──────────────────────────────────────────────────────────────

class Handler(BaseHTTPRequestHandler):

    def log_message(self, fmt, *args):
        pass  # silence request logs

    def _json(self, status: int, body):
        data = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", len(data))
        self.end_headers()
        self.wfile.write(data)

    def _html(self, content: str):
        data = content.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", len(data))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/api/items":
            items = _load_review_items()
            self._json(200, items)
        elif self.path in ("/", "/index.html"):
            partners_json = json.dumps(PARTNERS, ensure_ascii=False)
            page = HTML.replace("__PARTNERS_JSON__", partners_json)
            self._html(page)
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/api/register":
            self._json(404, {"error": "not found"})
            return

        length  = int(self.headers.get("Content-Length", 0))
        body    = json.loads(self.rfile.read(length))
        filename = body.get("file", "")
        payload  = body.get("payload", {})

        # Forward to accounting API
        result, error = _post_to_accounting(payload)
        if result:
            # Delete review file on success
            review_file = REVIEW_DIR / f"{Path(filename).stem}_review.json"
            review_file.unlink(missing_ok=True)
            self._json(200, {"success": True,
                             "accounting_id": result.get("accounting_id")})
        else:
            self._json(200, {"success": False, "error": error})


# ── Helpers ───────────────────────────────────────────────────────────────────

def _load_review_items() -> list:
    if not REVIEW_DIR.exists():
        return []
    items = []
    for f in sorted(REVIEW_DIR.glob("*_review.json")):
        try:
            items.append(json.loads(f.read_text(encoding="utf-8")))
        except Exception:
            pass
    return items


def _post_to_accounting(payload: dict):
    """POST payload to the accounting API. Returns (record, None) or (None, error_message)."""
    data = json.dumps(payload, ensure_ascii=False).encode()
    req  = urllib.request.Request(
        f"{ACCOUNTING_API}/invoices",
        data=data,
        headers={
            "Content-Type": "application/json",
            "X-API-Key":    ACCOUNTING_KEY,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            body = json.loads(resp.read())
        if body.get("success"):
            return body["data"], None
        return None, body.get("error", {}).get("message", "Unknown error")
    except urllib.error.HTTPError as e:
        body = json.loads(e.read())
        return None, body.get("error", {}).get("message", str(e))
    except Exception as e:
        return None, str(e)


# ── Entry point ───────────────────────────────────────────────────────────────

def main():
    REVIEW_DIR.mkdir(parents=True, exist_ok=True)
    server = HTTPServer(("localhost", PORT), Handler)
    print(f"Invoice Review Server running at http://localhost:{PORT}")
    print(f"Review queue : {REVIEW_DIR}")
    print(f"Accounting   : {ACCOUNTING_API}")
    print(f"Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
