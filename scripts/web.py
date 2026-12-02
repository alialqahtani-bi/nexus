r"""NEXUS local web interface.

    .\nexus.ps1 web            # opens http://127.0.0.1:8765

Standard library only (no web framework to install). Listens on 127.0.0.1, so it
is reachable from this computer only. Read-only: every query passes the SQL guard
and runs with the nexus_reader role.
"""
import json
import os
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import psycopg  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

from nexus.agents.graph import ask  # noqa: E402
from nexus.llm import LLM  # noqa: E402
from nexus.sql_guard import validate  # noqa: E402
from nexus.web import api  # noqa: E402

load_dotenv(ROOT / ".env")
PAGE = ROOT / "src" / "nexus" / "web" / "static" / "index.html"
HOST, PORT = "127.0.0.1", int(os.environ.get("NEXUS_WEB_PORT", "8765"))
MAX_BODY = 10_000


def run_select(sql):
    with psycopg.connect(
        host=os.environ["NEXUS_DB_HOST"], port=os.environ["NEXUS_DB_PORT"],
        dbname=os.environ["NEXUS_DB_NAME"], user=os.environ["NEXUS_READER_USER"],
        password=os.environ["NEXUS_READER_PASSWORD"], connect_timeout=10,
    ) as conn, conn.cursor() as cur:
        cur.execute(sql)
        return [d.name for d in cur.description], cur.fetchall()


def make_llm():
    return LLM.from_env(budget_s=float(os.environ.get("NEXUS_ASK_BUDGET_S", "90")))


class Handler(BaseHTTPRequestHandler):
    server_version = "NEXUS"

    def _send(self, status, body: bytes, ctype="application/json; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status, message):
        self._send(status, api.dumps({"ok": False, "error": message}))

    def do_GET(self):  # noqa: N802 - http.server API
        if self.path in ("/", "/index.html"):
            return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        if self.path == "/api/overview":
            try:
                return self._send(200, api.dumps(api.overview(run_select, validate)))
            except Exception as exc:  # noqa: BLE001
                return self._error(500, str(exc).splitlines()[0] if str(exc) else type(exc).__name__)
        return self._error(404, "not found")

    def do_POST(self):  # noqa: N802
        if self.path != "/api/ask":
            return self._error(404, "not found")
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_BODY:
            return self._error(400, "bad request size")
        try:
            question = json.loads(self.rfile.read(length)).get("question", "")
        except (ValueError, AttributeError):
            return self._error(400, "bad JSON")
        try:
            result = api.answer(question, ask, make_llm, validate, run_select)
        except Exception as exc:  # noqa: BLE001
            return self._error(500, str(exc).splitlines()[0] if str(exc) else type(exc).__name__)
        self._send(200, api.dumps(result))

    def log_message(self, fmt, *args):
        sys.stderr.write(f"[web] {self.address_string()} {fmt % args}\n")


def main():
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    url = f"http://{HOST}:{PORT}"
    print(f"NEXUS web is running at {url}  (this computer only; press Ctrl+C to stop)")
    if "--no-browser" not in sys.argv:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
