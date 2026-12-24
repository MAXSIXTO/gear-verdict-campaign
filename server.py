#!/usr/bin/env python3
"""Zero-dependency web view for the Gear Verdict daily campaign."""

from __future__ import annotations

import html
import json
import os
import re
import subprocess
import sys
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
QUEUE_DIR = HERE / "queue"
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
NAME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\.(md|json)$")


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


def run_campaign(day: str) -> dict:
    if not DATE_RE.match(day):
        raise ValueError("date must be YYYY-MM-DD")
    logs = []
    for script in ("scan.py", "generate.py"):
        proc = subprocess.run(
            [sys.executable, str(HERE / script), "--date", day],
            cwd=str(HERE),
            capture_output=True,
            text=True,
            timeout=240,
        )
        logs.append({"script": script, "exit_code": proc.returncode, "output": proc.stdout[-2000:], "error": proc.stderr[-2000:]})
        if proc.returncode != 0:
            raise RuntimeError(f"{script} failed with exit code {proc.returncode}")
    return {"ok": True, "date": day, "queue_json": f"/queue/{day}.json", "queue_md": f"/queue/{day}.md", "steps": logs}


class Handler(BaseHTTPRequestHandler):
    server_version = "GearVerdictCampaign/1.0"

    def log_message(self, fmt: str, *args) -> None:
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
        if path in ("/", "/index.html"):
            day = latest_date()
            md = ""
            if day:
                raw = read_queue(f"{day}.md")
                md = raw.decode("utf-8", "replace") if raw else ""
            page = (
                "<!doctype html><html><head><meta charset='utf-8'>"
                "<meta name='viewport' content='width=device-width,initial-scale=1'>"
                "<title>Gear Verdict Campaign</title>"
                "<style>body{font-family:system-ui,sans-serif;max-width:900px;margin:2rem auto;padding:0 1rem;line-height:1.5}"
                "pre{white-space:pre-wrap;background:#f6f6f6;padding:1rem;border-radius:8px}"
                "a{color:#0b57d0}</style></head><body>"
                "<h1>Gear Verdict Daily Campaign</h1>"
                + (
                    f"<p>Latest queue: <b>{html.escape(day)}</b> <a href='/latest.md'>markdown</a> · <a href='/latest.json'>JSON</a> · <a href='/dates'>all dates</a></p>"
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
        try:
            self.send_json(run_campaign(day))
        except Exception as exc:
            self.send_json({"ok": False, "date": day, "error": str(exc)}, 500)


def main() -> None:
    port = int(os.environ.get("PORT", "10000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"Gear Verdict Campaign server on 0.0.0.0:{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
