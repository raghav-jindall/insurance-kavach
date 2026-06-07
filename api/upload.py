from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler

from main import run_upload_by_selector


class handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0") or "0")
        body = self.rfile.read(length) if length > 0 else b"{}"

        try:
            payload = json.loads(body.decode("utf-8") or "{}")
            if not isinstance(payload, dict):
                raise ValueError("JSON body must be an object")

            for key in ["topic_index", "post_index", "post_number"]:
                if key in payload and payload[key] is not None:
                    payload[key] = int(payload[key])

            result = run_upload_by_selector(payload)
            response = json.dumps({"ok": True, "result": result}).encode("utf-8")
            self.send_response(200)
        except Exception as exc:  # noqa: BLE001
            response = json.dumps({"ok": False, "error": str(exc)}).encode("utf-8")
            self.send_response(400)

        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        self.wfile.write(response)

    def do_GET(self) -> None:  # noqa: N802
        response = json.dumps({"ok": True, "service": "facebook-auto-poster"}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        self.wfile.write(response)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A003
        return
