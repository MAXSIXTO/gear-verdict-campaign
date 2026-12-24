#!/usr/bin/env python3
"""Zero-dependency web view for the Gear Verdict daily campaign.

Standard library only. No keys, no database, no third-party packages.

Endpoints:
  GET /ok                 health check
  GET /                   HTML page with the latest queue markdown
  GET /latest.json        latest queue JSON
  GET /latest.md          latest queue markdown
  GET /dates              list of available queue dates
  GET /queue/YYYY-MM-DD.md or .json
  GET /status             last /run result
  GET or POST /run        scan live Amazon demand and build today's queue
                          (optional ?date=YYYY-MM-DD)

A failed run never deletes the last good queue. The page shows the error and
keeps serving the last good queue until a later run succeeds.
"""

from __future__ import annotations

import html
import json
import os
import re
import subprocess
import sys
import threading
from datetime import date, datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
QUEUE_DIR = HERE / "queue"
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
NAME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\.(md|json)$")

STATE_LOCK = threading.Lock()
LAST_RUN: dict | None = None


class RunError(Exception):
    def __init__(self, message: str, steps: list[dict] | None = None):
        super().__init__(message)
        self.steps = steps or []


def set_last_run(result: dict) -> None:
    global LAST_RUN
    with STATE_LOCK:
        LAST_RUN = result


def get_last_run() -> dict | None:
    with STATE_LOCK:
        return dict(LAST_RUN) if LAST_RUN else None


def queue_dates() -> list[str]:
    if not QUEUE_DIR.exists():
        return []
    dates = {p.stem for p in QUEUE_DIR.glob("*.md") if DATE_RE.match(p.stem)}
    return sorted(dates, reverse=True)


def latest_date() -> str | None:
    dates = queue_dates()
    return dates[0] if dates else None


def read_queue(name: str) -> bytes | None:
    if not NAME_RE.match(name):
        return None
    path = QUEUE_DIR / name
    if not path.is_file():
        return None
    return path.read_bytes()


def queue_winner(day: str) -> dict:
    raw = read_queue(f"{day}.json")
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeError):
        return {}
    pick = payload.get("pick", {})
    return {
        "product": pick.get("title", ""),
        "asin": pick.get("asin", ""),
        "score": pick.get("score"),
    }


def run_campaign(day: str) -> dict:
    if not DATE_RE.match(day):
        raise RunError("date must be YYYY-MM-DD")
    logs: list[dict] = []
    for script in ("scan.py", "generate.py"):
        try:
            proc = subprocess.run(
                [sys.executable, str(HERE / script), "--date", day],
                cwd=str(HERE),
                capture_output=True,
                text=True,
                timeout=240,
            )
        except subprocess.TimeoutExpired:
            logs.append({"script": script, "exit_code": 124, "output": "", "error": "timed out after 240 seconds"})
            raise RunError(f"{script} timed out after 240 seconds", logs) from None
        logs.append({
            "script": script,
            "exit_code": proc.returncode,
            "output": proc.stdout[-2000:],
            "error": proc.stderr[-2000:],
        })
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip().splitlines()
            reason = detail[-1] if detail else f"exit code {proc.returncode}"
            if script == "scan.py":
                message = f"Amazon fetch failed: {reason}"
            else:
                message = f"{script} failed: {reason}"
            raise RunError(message, logs)
    winner = queue_winner(day)
    return {
        "ok": True,
        "date": day,
        "queue_json": f"/queue/{day}.json",
        "queue_md": f"/queue/{day}.md",
        "winner": winner,
        "steps": logs,
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "GearVerdictCampaign/1.0"

    def log_message(self, fmt: str, *args) -> None:  # keep Render logs short
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def send_bytes(self, body: bytes, content_type: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
        self.send_bytes(body, "application/json; charset=utf-8", status)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"

        if path == "/ok":
            self.send_json({"ok": True})
            return

        if path == "/status":
            self.send_json({"last_run": get_last_run(), "latest_queue": latest_date()})
            return

        if path in ("/", "/index.html"):
            day = latest_date()
            md = ""
            if day:
                raw = read_queue(f"{day}.md")
                md = raw.decode("utf-8", "replace") if raw else ""
            last = get_last_run()
            banner = ""
            if last and not last.get("ok"):
                failed_day = html.escape(str(last.get("date", "")))
                error = html.escape(str(last.get("error", "unknown error")))
                kept = f"Showing the last good queue for <b>{html.escape(day)}</b>." if day else "No earlier queue is available yet."
                banner = (
                    "<div style='background:#fdecea;border:1px solid #f5c2c0;color:#7a1c16;"
                    "padding:1rem;border-radius:8px;margin-bottom:1rem'>"
                    f"<b>Last run failed for {failed_day}.</b><br>{error}<br>{kept}"
                    "</div>"
                )
            elif last and last.get("ok"):
                banner = (
                    "<div style='background:#e8f5e9;border:1px solid #b7dfba;color:#1b5e20;"
                    "padding:0.75rem 1rem;border-radius:8px;margin-bottom:1rem'>"
                    f"Last run succeeded for <b>{html.escape(str(last.get('date', '')))}</b>."
                    "</div>"
                )
            page = (
                "<!doctype html><html><head><meta charset='utf-8'>"
                "<meta name='viewport' content='width=device-width,initial-scale=1'>"
                "<title>Gear Verdict Campaign</title>"
                "<style>body{font-family:system-ui,sans-serif;max-width:900px;margin:2rem auto;padding:0 1rem;line-height:1.5}"
                "pre{white-space:pre-wrap;background:#f6f6f6;padding:1rem;border-radius:8px}"
                "a{color:#0b57d0}</style></head><body>"
                "<h1>Gear Verdict Daily Campaign</h1>"
                + banner
                + (
                    f"<p>Latest queue: <b>{html.escape(day)}</b> "
                    f"<a href='/latest.md'>markdown</a> · <a href='/latest.json'>JSON</a> · "
                    f"<a href='/dates'>all dates</a> · <a href='/status'>run status</a></p>"
                    if day
                    else "<p>No queue files yet. Run <code>/run</code>.</p>"
                )
                + f"<pre>{html.escape(md)}</pre></body></html>"
            )
            self.send_bytes(page.encode("utf-8"), "text/html; charset=utf-8")
            return

        if path == "/dates":
            self.send_json({"dates": queue_dates()})
            return

        if path in ("/latest.json", "/latest.md"):
            day = latest_date()
            if not day:
                self.send_json({"error": "no queue files yet"}, 404)
                return
            ext = path.rsplit(".", 1)[1]
            raw = read_queue(f"{day}.{ext}")
            ctype = "application/json; charset=utf-8" if ext == "json" else "text/markdown; charset=utf-8"
            self.send_bytes(raw or b"", ctype)
            return

        if path.startswith("/queue/"):
            name = path[len("/queue/"):]
            raw = read_queue(name)
            if raw is None:
                self.send_json({"error": "queue file not found"}, 404)
                return
            ctype = "application/json; charset=utf-8" if name.endswith(".json") else "text/markdown; charset=utf-8"
            self.send_bytes(raw, ctype)
            return

        if path == "/run":
            self.handle_run(parse_qs(parsed.query))
            return

        self.send_json({"error": "not found"}, 404)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(min(length, 65536))
        if path == "/run":
            self.handle_run(parse_qs(parsed.query))
            return
        self.send_json({"error": "not found"}, 404)

    def handle_run(self, query: dict) -> None:
        day = (query.get("date") or [date.today().isoformat()])[0]
        finished_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            result = run_campaign(day)
            result["finished_at"] = finished_at
            set_last_run(result)
            self.send_json(result)
        except Exception as exc:
            steps = getattr(exc, "steps", [])
            failure = {
                "ok": False,
                "date": day,
                "error": str(exc),
                "finished_at": finished_at,
                "kept_queue_date": latest_date(),
                "steps": steps,
            }
            set_last_run(failure)
            self.send_json(failure, 500)


def main() -> None:
    port = int(os.environ.get("PORT", "10000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"Gear Verdict Campaign server on 0.0.0.0:{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
