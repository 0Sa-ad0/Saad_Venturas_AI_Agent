#!/usr/bin/env python3
"""
Cross-platform bootstrap — one command to run everything.

  Mac / Linux / WSL:   python3 run.py
  Windows PowerShell:  python  run.py

What this does:
  1. Creates a virtual environment (first time only)
  2. Installs all dependencies with progress messages
  3. Starts the accounting API in the background
  4. Prompts for your OpenAI API key (input is hidden — never stored)
  5. Runs the full 12-invoice pipeline
  6. Shuts down the accounting API when done
"""

import getpass
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

# Not every terminal defaults to UTF-8 (older Windows consoles in particular),
# and this script's own status messages use em dashes — force UTF-8 output
# with a safe fallback instead of risking a crash on an unrepresentable char.
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

HERE         = Path(__file__).resolve().parent
VENV         = HERE / "venv"
REQUIREMENTS = [
    ("openai",     "openai>=1.0.0"),
    ("pdfplumber", "pdfplumber>=0.11.0"),
    ("pymupdf",    "pymupdf>=1.24.0"),
]


# ── Python executable inside the venv ────────────────────────────────────────

def _venv_python() -> Path | None:
    """
    Path to the venv's python for THIS OS, or None if no valid one is present.

    A venv is not portable across operating systems — its interpreter is a
    real platform binary (or, on POSIX, a symlink to one), not something that
    can be copied from Linux/macOS to Windows or vice versa. If this project
    folder was copied between machines, a leftover venv/bin/python from one
    OS can still "exist" as a file on another OS's filesystem while being
    completely unusable there, so we only ever trust the layout that matches
    the OS we're actually running on right now.
    """
    candidate = VENV / "Scripts" / "python.exe" if os.name == "nt" else VENV / "bin" / "python"
    return candidate if candidate.exists() else None


def _python() -> Path:
    return _venv_python() or Path(sys.executable)


def _pip(*args: str) -> None:
    subprocess.check_call([str(_python()), "-m", "pip", *args])


# ── Step 1: virtual environment ───────────────────────────────────────────────

def ensure_venv() -> None:
    if _venv_python() is not None:
        print("Virtual environment: already exists")
        return

    if VENV.exists():
        print("Virtual environment: existing venv/ is not valid for this OS "
              "(likely copied from another machine) — rebuilding ...", end=" ", flush=True)
        shutil.rmtree(VENV)
    else:
        print("Creating virtual environment ...", end=" ", flush=True)

    subprocess.check_call(
        [sys.executable, "-m", "venv", str(VENV)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    print("done")


# ── Step 2: install dependencies ──────────────────────────────────────────────

def install_requirements() -> None:
    print()
    print("Installing dependencies:")
    for pkg, spec in REQUIREMENTS:
        print(f"  {spec:<35} ...", end=" ", flush=True)
        _pip("install", spec, "-q", "--disable-pip-version-check")
        print("installed")
    print()


# ── Step 3: accounting API ────────────────────────────────────────────────────

def start_api() -> subprocess.Popen:
    print("Starting accounting API (localhost:8080) ...", end=" ", flush=True)
    proc = subprocess.Popen(
        [str(_python()), str(HERE / "accounting_api.py")],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    # Wait until it responds (up to 10 s)
    for _ in range(20):
        try:
            urllib.request.urlopen("http://localhost:8080/health", timeout=1)
            print("ready")
            return proc
        except Exception:
            time.sleep(0.5)
    print("(may not be ready — continuing anyway)")
    return proc


# ── Step 4: API key ───────────────────────────────────────────────────────────

def prompt_api_key() -> str:
    print("OpenAI API key (input hidden, never stored to disk).")
    print("Leave blank to run from the bundled extraction cache only —")
    print("invoices not already cached will be skipped instead of erroring:")
    key = getpass.getpass("  Paste key (or press Enter to skip): ").strip().lstrip("=")
    if not key:
        print("  No key provided — proceeding with cached extractions only.")
    return key


# ── Step 5: run pipeline ──────────────────────────────────────────────────────

def run_pipeline(api_key: str) -> None:
    env = {**os.environ, "OPENAI_API_KEY": api_key}
    subprocess.check_call([str(_python()), str(HERE / "main.py")], env=env)


# ── Step 6: review UI, only if something actually needs it ───────────────────

def start_review_server(review_count: int) -> subprocess.Popen:
    print(f"{review_count} invoice(s) need human review — starting the review UI ...",
          end=" ", flush=True)
    proc = subprocess.Popen(
        [str(_python()), str(HERE / "review_server.py")],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(20):
        try:
            urllib.request.urlopen("http://localhost:8090/api/items", timeout=1)
            print("ready")
            return proc
        except Exception:
            time.sleep(0.5)
    print("(may not be ready — continuing anyway)")
    return proc


def _pending_review_count() -> int:
    review_dir = HERE / "results" / "review"
    if not review_dir.exists():
        return 0
    return len(list(review_dir.glob("*_review.json")))


# ── Entry point ───────────────────────────────────────────────────────────────

def main() -> None:
    print()
    print("=" * 58)
    print("  Invoice Intake Automation")
    print("=" * 58)
    print()

    ensure_venv()
    install_requirements()

    api_proc = start_api()
    print()

    review_proc = None
    try:
        api_key = prompt_api_key()
        print()
        run_pipeline(api_key)

        pending = _pending_review_count()
        if pending:
            print()
            review_proc = start_review_server(pending)
            print()
            print("Open http://localhost:8090 in your browser to review and register them.")
            print("Press Ctrl+C here when you're done to stop both servers.")
            while True:
                time.sleep(1)
    except KeyboardInterrupt:
        print()
    finally:
        if review_proc:
            review_proc.terminate()
        api_proc.terminate()
        print()
        print("Servers stopped." if review_proc else "Accounting API stopped.")


if __name__ == "__main__":
    main()
