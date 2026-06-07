from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler

from main import CONTENT_DIR, list_posts, list_topics


class handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        try:
            if not CONTENT_DIR.exists() or not CONTENT_DIR.is_dir():
                raise FileNotFoundError("content/ folder missing")

            topics = list_topics(CONTENT_DIR)
            data = []
            for topic_index, topic_dir in enumerate(topics):
                posts = list_posts(topic_dir)
                data.append(
                    {
                        "topic_index": topic_index,
                        "topic_name": topic_dir.name,
                        "posts": [
                            {
                                "post_index": post_index,
                                "post_number": post_index + 1,
                                "post_name": post_dir.name,
                            }
                            for post_index, post_dir in enumerate(posts)
                        ],
                    }
                )

            response = json.dumps({"ok": True, "topics": data}).encode("utf-8")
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
