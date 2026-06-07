from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import requests


BASE_DIR = Path(__file__).resolve().parent
ENV_FILE = BASE_DIR / ".env"
CONTENT_DIR = BASE_DIR / "content"
ALLOWED_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png"}


def load_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values

    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        values[key.strip()] = value.strip()
    return values


def save_env_file(path: Path, values: dict[str, str]) -> None:
    lines = [f"{key}={values[key]}" for key in sorted(values.keys())]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def get_env(values: dict[str, str], key: str, default: str = "") -> str:
    return os.getenv(key, values.get(key, default)).strip()


def to_bool(value: str, default: bool = False) -> bool:
    if not value:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def list_topics(content_dir: Path) -> list[Path]:
    topics = sorted([item for item in content_dir.iterdir() if item.is_dir()], key=lambda p: p.name.lower())
    if not topics:
        raise ValueError("No topic folders found in content/")
    return topics


def list_posts(topic_dir: Path) -> list[Path]:
    posts = sorted([item for item in topic_dir.iterdir() if item.is_dir()], key=lambda p: p.name.lower())
    if not posts:
        raise ValueError(f"No post folders in topic: {topic_dir.name}")
    return posts


def get_post_assets(post_dir: Path) -> tuple[Path, Path]:
    captions = sorted(post_dir.glob("*.txt"), key=lambda p: p.name.lower())
    if len(captions) != 1:
        raise ValueError(f"{post_dir} must contain exactly one .txt file")

    images = sorted(
        [item for item in post_dir.iterdir() if item.is_file() and item.suffix.lower() in ALLOWED_IMAGE_SUFFIXES],
        key=lambda p: p.name.lower(),
    )
    if len(images) != 1:
        raise ValueError(f"{post_dir} must contain exactly one image file (.jpg/.jpeg/.png)")

    return captions[0], images[0]


def select_post(topics: list[Path], current_topic_index: int, current_round: int) -> tuple[Path, Path]:
    topic_dir = topics[current_topic_index % len(topics)]
    posts = list_posts(topic_dir)
    selected_post = posts[current_round % len(posts)]
    return get_post_assets(selected_post)


def select_by_inputs(
    topics: list[Path],
    topic_name: str | None = None,
    topic_index: int | None = None,
    post_name: str | None = None,
    post_index: int | None = None,
    post_number: int | None = None,
) -> tuple[Path, Path, str, str]:
    if topic_name is not None:
        matched = [topic for topic in topics if topic.name.lower() == topic_name.lower()]
        if not matched:
            raise ValueError(f"Topic not found: {topic_name}")
        topic_dir = matched[0]
    elif topic_index is not None:
        if topic_index < 0 or topic_index >= len(topics):
            raise ValueError(f"topic_index out of range: {topic_index}")
        topic_dir = topics[topic_index]
    else:
        raise ValueError("Provide topic_name or topic_index")

    posts = list_posts(topic_dir)

    if post_name is not None:
        matched = [post for post in posts if post.name.lower() == post_name.lower()]
        if not matched:
            raise ValueError(f"Post folder not found in {topic_dir.name}: {post_name}")
        post_dir = matched[0]
    elif post_number is not None:
        if post_number <= 0 or post_number > len(posts):
            raise ValueError(f"post_number out of range: {post_number}")
        post_dir = posts[post_number - 1]
    elif post_index is not None:
        if post_index < 0 or post_index >= len(posts):
            raise ValueError(f"post_index out of range: {post_index}")
        post_dir = posts[post_index]
    else:
        raise ValueError("Provide post_name, post_number, or post_index")

    caption_file, image_file = get_post_assets(post_dir)
    return caption_file, image_file, topic_dir.name, post_dir.name


def upload_to_facebook(page_id: str, token: str, caption: str, image_path: Path, tagged_ids: list[str]) -> dict:
    url = f"https://graph.facebook.com/v23.0/{page_id}/photos"
    payload_base: dict[str, str] = {
        "caption": caption,
        "access_token": token,
    }
    attempts: list[dict[str, str]] = [dict(payload_base)]
    if tagged_ids:
        with_tags = dict(payload_base)
        with_tags["tags"] = json.dumps([{"tag_uid": value} for value in tagged_ids])
        attempts = [with_tags, dict(payload_base)]

    last_error: Exception | None = None
    for payload in attempts:
        with image_path.open("rb") as image_file:
            files = {"source": (image_path.name, image_file)}
            response = requests.post(url, data=payload, files=files, timeout=60)

        try:
            data = response.json()
        except ValueError:
            data = {"raw": response.text}

        if response.status_code < 400 and not (isinstance(data, dict) and data.get("error")):
            return data

        if isinstance(data, dict) and isinstance(data.get("error"), dict):
            fb_error = data["error"]
            error_message = fb_error.get("message", "Unknown Facebook API error")
            error_code = fb_error.get("code")
            error_subcode = fb_error.get("error_subcode")
            last_error = RuntimeError(
                f"Facebook API error (status={response.status_code}, code={error_code}, subcode={error_subcode}): {error_message}"
            )
        else:
            last_error = RuntimeError(f"Facebook API error (status={response.status_code}): {data}")

        if payload.get("tags") is None:
            break

    raise last_error or RuntimeError("Facebook upload failed")


def upload_selected(caption_file: Path, image_file: Path, tagged_ids: list[str] | None = None) -> dict[str, Any]:
    env_values = load_env_file(ENV_FILE)
    page_id = get_env(env_values, "FACEBOOK_PAGE_ID")
    token = get_env(env_values, "FACEBOOK_PAGE_ACCESS_TOKEN")
    configured_tagged_ids = get_env(env_values, "TAGGED_PERSON_IDS")
    post_to_facebook = to_bool(get_env(env_values, "POST_TO_FACEBOOK", "true"), default=True)

    caption = caption_file.read_text(encoding="utf-8").strip()
    if not caption:
        raise ValueError(f"Empty caption file: {caption_file}")

    if not post_to_facebook:
        return {"posted": False, "message": "POST_TO_FACEBOOK=false"}

    if not page_id:
        raise ValueError("FACEBOOK_PAGE_ID missing in .env")
    if not token:
        raise ValueError("FACEBOOK_PAGE_ACCESS_TOKEN missing in .env")

    resolved_tags = tagged_ids
    if resolved_tags is None:
        resolved_tags = [item.strip() for item in configured_tagged_ids.split(",") if item.strip()]

    return upload_to_facebook(page_id, token, caption, image_file, resolved_tags)


def run_upload_by_selector(payload: dict[str, Any]) -> dict[str, Any]:
    if not CONTENT_DIR.exists() or not CONTENT_DIR.is_dir():
        raise FileNotFoundError("content/ folder missing")

    topics = list_topics(CONTENT_DIR)
    caption_file, image_file, topic_name, post_name = select_by_inputs(
        topics=topics,
        topic_name=payload.get("topic_name"),
        topic_index=payload.get("topic_index"),
        post_name=payload.get("post_name"),
        post_index=payload.get("post_index"),
        post_number=payload.get("post_number"),
    )

    incoming_tags = payload.get("tagged_person_ids")
    if isinstance(incoming_tags, list):
        tag_ids = [str(item).strip() for item in incoming_tags if str(item).strip()]
    elif isinstance(incoming_tags, str):
        tag_ids = [item.strip() for item in incoming_tags.split(",") if item.strip()]
    else:
        tag_ids = None

    fb_response = upload_selected(caption_file, image_file, tag_ids)
    return {
        "topic": topic_name,
        "post": post_name,
        "caption_file": str(caption_file),
        "image_file": str(image_file),
        "facebook_response": fb_response,
    }


def run_scheduled_upload(slot: int, now_utc: datetime | None = None) -> dict[str, Any]:
    if slot not in {0, 1, 2}:
        raise ValueError("slot must be 0 (morning), 1 (afternoon), or 2 (evening)")

    if not CONTENT_DIR.exists() or not CONTENT_DIR.is_dir():
        raise FileNotFoundError("content/ folder missing")

    current_time = now_utc or datetime.now(timezone.utc)
    epoch_date = datetime(2026, 1, 1, tzinfo=timezone.utc).date()
    day_index = (current_time.date() - epoch_date).days
    if day_index < 0:
        day_index = 0

    topics = list_topics(CONTENT_DIR)
    sequence_index = (day_index * 3) + slot
    topic_index = sequence_index % len(topics)
    round_index = sequence_index // len(topics)

    topic_dir = topics[topic_index]
    posts = list_posts(topic_dir)
    post_dir = posts[round_index % len(posts)]
    caption_file, image_file = get_post_assets(post_dir)
    fb_response = upload_selected(caption_file, image_file)

    return {
        "slot": slot,
        "sequence_index": sequence_index,
        "topic": topic_dir.name,
        "post": post_dir.name,
        "caption_file": str(caption_file),
        "image_file": str(image_file),
        "facebook_response": fb_response,
    }


def start_api_server(host: str, port: int) -> None:
    class ApiHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/upload":
                self.send_response(404)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"error": "Not found"}).encode("utf-8"))
                return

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
            if self.path == "/health":
                response = json.dumps({"ok": True, "service": "facebook-auto-poster"}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(response)))
                self.end_headers()
                self.wfile.write(response)
                return

            self.send_response(404)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": "Not found"}).encode("utf-8"))

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
            return

    server = ThreadingHTTPServer((host, port), ApiHandler)
    print(f"API server running at http://{host}:{port}")
    print("POST /upload with JSON body")
    print("Examples: {\"topic_name\":\"health\",\"post_number\":2} or {\"topic_index\":0,\"post_index\":1}")
    server.serve_forever()


def main() -> None:
    if not CONTENT_DIR.exists() or not CONTENT_DIR.is_dir():
        raise FileNotFoundError("content/ folder missing")

    env_values = load_env_file(ENV_FILE)

    tagged_person_ids = get_env(env_values, "TAGGED_PERSON_IDS")
    post_to_facebook = to_bool(get_env(env_values, "POST_TO_FACEBOOK", "true"), default=True)

    current_topic_index = int(get_env(env_values, "CURRENT_TOPIC_INDEX", "0") or "0")
    current_round = int(get_env(env_values, "CURRENT_ROUND", "0") or "0")

    topics = list_topics(CONTENT_DIR)
    topic_name = topics[current_topic_index % len(topics)].name
    caption_file, image_file = select_post(topics, current_topic_index, current_round)
    post_name = caption_file.parent.name
    print(f"Selected topic: {topic_name}")
    print(f"Selected post: {post_name}")
    print(f"Caption file: {caption_file}")
    print(f"Image file: {image_file}")

    tagged_ids = [item.strip() for item in tagged_person_ids.split(",") if item.strip()] if tagged_person_ids else None
    response = upload_selected(caption_file, image_file, tagged_ids)
    if not post_to_facebook:
        print("POST_TO_FACEBOOK=false, skipping upload")
        return

    print(f"Upload success: {response}")

    next_topic_index = current_topic_index + 1
    next_round = current_round
    if next_topic_index == len(topics):
        next_topic_index = 0
        next_round += 1

    env_values["CURRENT_TOPIC_INDEX"] = str(next_topic_index)
    env_values["CURRENT_ROUND"] = str(next_round)
    save_env_file(ENV_FILE, env_values)
    print(f"State updated: CURRENT_TOPIC_INDEX={next_topic_index}, CURRENT_ROUND={next_round}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--serve", action="store_true", help="Run HTTP API server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    if args.serve:
        start_api_server(args.host, args.port)
    else:
        main()
