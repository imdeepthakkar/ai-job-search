#!/usr/bin/env python3
"""Lightweight HTTP runner that lets the job portal dashboard trigger `agy --print "/apply <url>"`.

Zero third-party dependencies (Python stdlib only).
Uses a single-worker background queue so concurrent clicks never corrupt job_search_tracker.csv.

Environment variables (or .env at repo root):
  APPLY_RUNNER_TOKEN         Required Bearer token for POST/GET /api/* endpoints.
  APPLY_RUNNER_HOST          Bind address (default: 127.0.0.1 — put behind Cloudflare Tunnel / Tailscale).
  APPLY_RUNNER_PORT          Port to listen on (default: 8787).
  APPLY_RUNNER_CORS_ORIGIN   Allowed Origin header (default: * — set to your Vercel dashboard URL).
  AGY_BIN                    Path to agy binary (default: agy).
  AGY_MODE                   Mode flag passed to agy: auto | accept-edits | plan (default: auto).
  AGY_SKIP_PERMISSIONS       If "1", pass --dangerously-skip-permissions (only use on isolated VMs).
  AGY_TIMEOUT_SECONDS        Optional subprocess timeout (default: 900).

Run:
  APPLY_RUNNER_TOKEN="long-random-secret" python3 tools/apply_runner.py
"""

import hmac
import json
import os
import queue
import re
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parent.parent
DRIVE_URL_RE = re.compile(r"https://drive\.google\.com/file/d/[A-Za-z0-9_-]+(?:/view[^\s)\"'<>]*)?")


def load_dotenv(env_path: Path) -> None:
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def is_valid_job_url(url: str) -> bool:
    if not url or len(url) > 2048 or any(ch.isspace() for ch in url):
        return False
    parsed = urlparse(url)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


class RunnerState:
    def __init__(self, token: str, cors_origin: str, agy_bin: str, agy_mode: str, skip_perms: bool, timeout_s: int):
        self.token = token
        self.cors_origin = cors_origin
        self.agy_bin = agy_bin
        self.agy_mode = agy_mode
        self.skip_perms = skip_perms
        self.timeout_s = timeout_s
        self.lock = threading.Lock()
        self.runs: Dict[str, Dict[str, Any]] = {}
        self.q: "queue.Queue[str]" = queue.Queue()

    def enqueue(self, url: str) -> Dict[str, Any]:
        run_id = uuid.uuid4().hex[:12]
        rec: Dict[str, Any] = {
            "run_id": run_id,
            "url": url,
            "status": "queued",
            "created_at": now_iso(),
            "started_at": None,
            "finished_at": None,
            "returncode": None,
            "drive_links": [],
            "output_tail": "",
            "error": None,
        }
        with self.lock:
            self.runs[run_id] = rec
            # Keep memory bounded to last 200 runs
            if len(self.runs) > 200:
                oldest = sorted(self.runs.keys(), key=lambda k: self.runs[k]["created_at"])[0]
                if self.runs[oldest]["status"] in ("done", "failed"):
                    del self.runs[oldest]
        self.q.put(run_id)
        return dict(rec)

    def get(self, run_id: str) -> Dict[str, Any] | None:
        with self.lock:
            rec = self.runs.get(run_id)
            return dict(rec) if rec else None

    def list_recent(self) -> List[Dict[str, Any]]:
        with self.lock:
            items = sorted(self.runs.values(), key=lambda r: r["created_at"], reverse=True)[:30]
            return [
                {
                    "run_id": r["run_id"],
                    "url": r["url"],
                    "status": r["status"],
                    "created_at": r["created_at"],
                    "finished_at": r["finished_at"],
                    "drive_links": r["drive_links"],
                }
                for r in items
            ]

    def worker_loop(self) -> None:
        while True:
            run_id = self.q.get()
            try:
                self._execute(run_id)
            finally:
                self.q.task_done()

    def _execute(self, run_id: str) -> None:
        with self.lock:
            rec = self.runs.get(run_id)
            if not rec:
                return
            rec["status"] = "running"
            rec["started_at"] = now_iso()
            url = rec["url"]

        cmd = [self.agy_bin, "--print", f"/apply {url}", "--output-format", "text"]
        if self.agy_mode:
            cmd.extend(["--mode", self.agy_mode])
        if self.skip_perms:
            cmd.append("--dangerously-skip-permissions")

        try:
            proc = subprocess.run(
                cmd,
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                timeout=self.timeout_s,
                errors="replace",
            )
            combined = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
            links = list(dict.fromkeys(DRIVE_URL_RE.findall(combined)))
            with self.lock:
                rec["returncode"] = proc.returncode
                rec["drive_links"] = links
                rec["output_tail"] = combined[-3000:]
                rec["finished_at"] = now_iso()
                rec["status"] = "done" if proc.returncode == 0 else "failed"
                if proc.returncode != 0:
                    rec["error"] = f"agy exited with code {proc.returncode}"
        except subprocess.TimeoutExpired:
            with self.lock:
                rec["finished_at"] = now_iso()
                rec["status"] = "failed"
                rec["error"] = f"Timed out after {self.timeout_s}s"
        except FileNotFoundError:
            with self.lock:
                rec["finished_at"] = now_iso()
                rec["status"] = "failed"
                rec["error"] = f"agy binary not found: {self.agy_bin}"
        except Exception as exc:
            with self.lock:
                rec["finished_at"] = now_iso()
                rec["status"] = "failed"
                rec["error"] = str(exc)


def make_handler(state: RunnerState):
    class Handler(BaseHTTPRequestHandler):
        def _send_cors(self) -> None:
            self.send_header("Access-Control-Allow-Origin", state.cors_origin)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")

        def _json(self, code: int, payload: Dict[str, Any]) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self._send_cors()
            self.end_headers()
            self.wfile.write(body)

        def _authorized(self) -> bool:
            auth = self.headers.get("Authorization", "")
            prefix = "Bearer "
            if not auth.startswith(prefix):
                return False
            supplied = auth[len(prefix):].strip()
            return hmac.compare_digest(supplied, state.token)

        def do_OPTIONS(self) -> None:
            self.send_response(204)
            self._send_cors()
            self.end_headers()

        def do_GET(self) -> None:
            path = urlparse(self.path).path.rstrip("/")
            if path == "/api/health":
                self._json(200, {"ok": True, "queue_size": state.q.qsize()})
                return
            if not self._authorized():
                self._json(401, {"error": "Unauthorized"})
                return
            if path == "/api/runs":
                self._json(200, {"runs": state.list_recent()})
                return
            if path.startswith("/api/runs/"):
                run_id = path.split("/api/runs/", 1)[1]
                rec = state.get(run_id)
                if not rec:
                    self._json(404, {"error": "Run not found"})
                    return
                self._json(200, rec)
                return
            self._json(404, {"error": "Not found"})

        def do_POST(self) -> None:
            path = urlparse(self.path).path.rstrip("/")
            if path != "/api/apply":
                self._json(404, {"error": "Not found"})
                return
            if not self._authorized():
                self._json(401, {"error": "Unauthorized"})
                return
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0 or length > 16384:
                self._json(400, {"error": "Invalid request body"})
                return
            try:
                data = json.loads(self.rfile.read(length).decode("utf-8"))
            except json.JSONDecodeError:
                self._json(400, {"error": "Body must be valid JSON"})
                return
            url = str(data.get("url", "")).strip()
            if not is_valid_job_url(url):
                self._json(400, {"error": "url must be a valid http(s) URL without whitespace"})
                return
            rec = state.enqueue(url)
            self._json(202, {"run_id": rec["run_id"], "status": rec["status"], "url": rec["url"], "queue_size": state.q.qsize()})

        def log_message(self, fmt: str, *args: Any) -> None:
            print(f"[{now_iso()}] {self.address_string()} {fmt % args}", flush=True)

    return Handler


def main() -> int:
    load_dotenv(REPO_ROOT / ".env")
    token = os.environ.get("APPLY_RUNNER_TOKEN", "").strip()
    if not token:
        print("Error: APPLY_RUNNER_TOKEN must be set in environment or .env.", flush=True)
        return 1

    host = os.environ.get("APPLY_RUNNER_HOST", "127.0.0.1").strip()
    port = int(os.environ.get("APPLY_RUNNER_PORT", "8787").strip())
    cors_origin = os.environ.get("APPLY_RUNNER_CORS_ORIGIN", "*").strip()
    agy_bin = os.environ.get("AGY_BIN", "agy").strip()
    agy_mode = os.environ.get("AGY_MODE", "auto").strip()
    skip_perms = os.environ.get("AGY_SKIP_PERMISSIONS", "0").strip() == "1"
    timeout_s = int(os.environ.get("AGY_TIMEOUT_SECONDS", "900").strip())

    state = RunnerState(token, cors_origin, agy_bin, agy_mode, skip_perms, timeout_s)
    worker = threading.Thread(target=state.worker_loop, daemon=True)
    worker.start()

    server = ThreadingHTTPServer((host, port), make_handler(state))
    print(f"apply_runner listening on http://{host}:{port} (CORS: {cors_origin}, mode: {agy_mode}, skip_perms: {skip_perms})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
        server.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
