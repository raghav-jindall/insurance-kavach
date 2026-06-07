from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler

from main import run_scheduled_upload


class handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        try:
            result = run_scheduled_upload(slot=1)
            response = json.dumps({"ok": True, "result": result}).encode("utf-8")
            self.send_response(200)
        except Exception as exc:  # noqa: BLE001
            response = json.dumps({"ok": False, "error": str(exc)}).encode("utf-8")
            self.send_response(400)

        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        self.wfile.write(response)

    def do_POST(self) -> None:  # noqa: N802
        self.do_GET()

    def log_message(self, format: str, *args: object) -> None:  # noqa: A003
        return
