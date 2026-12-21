#!/usr/bin/env python3
"""Zero-dependency Telegram Channel publisher driven by GitHub Actions."""

from __future__ import annotations

import json
import mimetypes
import os
import shutil
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from formatter import ParsedPost, parse_post_file, render_chunks

REPO_ROOT = SCRIPT_DIR.parent
QUEUE_DIR = REPO_ROOT / "queue"
PUBLISHED_DIR = REPO_ROOT / "published"
FAILED_DIR = REPO_ROOT / "failed"
LOGS_DIR = REPO_ROOT / "logs"
LOG_FILE = LOGS_DIR / "publish_log.jsonl"

SUPPORTED_EXTENSIONS = {".md", ".txt"}
IGNORED_FILENAMES = {"readme.md", ".gitkeep"}


def queued_video_path(video: str) -> Path:
    relative = Path(video)
    path = (REPO_ROOT / relative).resolve()
    if relative.is_absolute() or path.suffix.lower() != ".mp4" or (QUEUE_DIR / "media") not in path.parents:
        raise ValueError("Video must be a local .mp4 file under queue/media/.")
    if not path.is_file():
        raise FileNotFoundError(f"Referenced local video not found: {video}")
    if not 0 < path.stat().st_size <= 50_000_000:
        raise ValueError("Video must be non-empty and at most 50 MB.")
    return path


def redact_secret(text: str, secret: str) -> str:
    if not secret:
        return text
    return text.replace(secret, "***REDACTED***")


def mask_channel_id(channel_id: str) -> str:
    if len(channel_id) <= 6:
        return "***"
    return f"{channel_id[:4]}...{channel_id[-2:]}"


class TelegramClient:
    """Minimal, resilient Telegram Bot API client using only Python stdlib."""

    def __init__(self, token: str, timeout: int = 30, max_retries: int = 3) -> None:
        self.token = token
        self.base_url = f"https://api.telegram.org/bot{token}"
        self.timeout = timeout
        self.max_retries = max_retries

    def _request_json(self, method: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        url = f"{self.base_url}/{method}"
        data = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        return self._execute_with_retries(url, data, headers)

    def _request_multipart(
        self,
        method: str,
        fields: Dict[str, str],
        file_field: str,
        file_path: Path,
    ) -> Dict[str, Any]:
        boundary = f"----TelegramPublisher{uuid.uuid4().hex}"
        body = bytearray()

        for key, value in fields.items():
            body.extend(f"--{boundary}\r\n".encode("utf-8"))
            body.extend(f'Content-Disposition: form-data; name="{key}"\r\n\r\n'.encode("utf-8"))
            body.extend(str(value).encode("utf-8"))
            body.extend(b"\r\n")

        mime_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
        file_bytes = file_path.read_bytes()
        body.extend(f"--{boundary}\r\n".encode("utf-8"))
        body.extend(
            f'Content-Disposition: form-data; name="{file_field}"; filename="{file_path.name}"\r\n'.encode("utf-8")
        )
        body.extend(f"Content-Type: {mime_type}\r\n\r\n".encode("utf-8"))
        body.extend(file_bytes)
        body.extend(b"\r\n")
        body.extend(f"--{boundary}--\r\n".encode("utf-8"))

        url = f"{self.base_url}/{method}"
        headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
        return self._execute_with_retries(url, bytes(body), headers)

    def _execute_with_retries(self, url: str, data: bytes, headers: Dict[str, str]) -> Dict[str, Any]:
        last_error = "Unknown error"
        for attempt in range(1, self.max_retries + 1):
            req = urllib.request.Request(url, data=data, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    raw_body = resp.read().decode("utf-8")
                    parsed = json.loads(raw_body)
                    if parsed.get("ok"):
                        return parsed
                    last_error = parsed.get("description", "Telegram API returned ok=false")
                    raise RuntimeError(last_error)
            except urllib.error.HTTPError as exc:
                err_body = exc.read().decode("utf-8", errors="replace")
                retry_after = None
                try:
                    err_json = json.loads(err_body)
                    last_error = f"HTTP {exc.code}: {err_json.get('description', err_body)}"
                    retry_after = err_json.get("parameters", {}).get("retry_after")
                except json.JSONDecodeError:
                    last_error = f"HTTP {exc.code}: {err_body}"

                if exc.code == 429 and retry_after and attempt < self.max_retries:
                    time.sleep(min(int(retry_after) + 1, 60))
                    continue
                if exc.code >= 500 and attempt < self.max_retries:
                    time.sleep(2**attempt)
                    continue
                raise RuntimeError(redact_secret(last_error, self.token)) from None
            except urllib.error.URLError as exc:
                last_error = f"Network error: {exc.reason}"
                if attempt < self.max_retries:
                    time.sleep(2**attempt)
                    continue
                raise RuntimeError(redact_secret(last_error, self.token)) from None

        raise RuntimeError(redact_secret(last_error, self.token))

    def send_message(
        self,
        chat_id: str,
        text: str,
        parse_mode: Optional[str] = None,
        disable_web_page_preview: bool = False,
        disable_notification: bool = False,
        reply_markup: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "disable_web_page_preview": disable_web_page_preview,
            "disable_notification": disable_notification,
        }
        if parse_mode:
            payload["parse_mode"] = parse_mode
        if reply_markup:
            payload["reply_markup"] = reply_markup
        return self._request_json("sendMessage", payload)

    def send_photo(
        self,
        chat_id: str,
        image: str,
        caption: Optional[str] = None,
        parse_mode: Optional[str] = None,
        disable_notification: bool = False,
        reply_markup: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if image.startswith(("http://", "https://")):
            payload: Dict[str, Any] = {
                "chat_id": chat_id,
                "photo": image,
                "disable_notification": disable_notification,
            }
            if caption:
                payload["caption"] = caption
            if parse_mode:
                payload["parse_mode"] = parse_mode
            if reply_markup:
                payload["reply_markup"] = reply_markup
            return self._request_json("sendPhoto", payload)

        local_path = (REPO_ROOT / image).resolve()
        if not local_path.exists() or not local_path.is_file():
            raise FileNotFoundError(f"Referenced local image not found: {image}")

        fields: Dict[str, str] = {
            "chat_id": chat_id,
            "disable_notification": "true" if disable_notification else "false",
        }
        if caption:
            fields["caption"] = caption
        if parse_mode:
            fields["parse_mode"] = parse_mode
        if reply_markup:
            fields["reply_markup"] = json.dumps(reply_markup)

        return self._request_multipart("sendPhoto", fields, "photo", local_path)

    def send_video(
        self,
        chat_id: str,
        video: Path,
        caption: Optional[str] = None,
        parse_mode: Optional[str] = None,
        disable_notification: bool = False,
        reply_markup: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        fields = {"chat_id": chat_id, "disable_notification": str(disable_notification).lower(), "supports_streaming": "true"}
        if caption:
            fields["caption"] = caption
        if parse_mode:
            fields["parse_mode"] = parse_mode
        if reply_markup:
            fields["reply_markup"] = json.dumps(reply_markup)
        return self._request_multipart("sendVideo", fields, "video", video)

    def pin_message(self, chat_id: str, message_id: int, disable_notification: bool = True) -> Dict[str, Any]:
        return self._request_json(
            "pinChatMessage",
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "disable_notification": disable_notification,
            },
        )


def build_reply_markup(buttons: List[Tuple[str, str]]) -> Optional[Dict[str, Any]]:
    if not buttons:
        return None
    return {
        "inline_keyboard": [[{"text": label, "url": url}] for label, url in buttons]
    }


def list_queue_files(queue_dir: Path = QUEUE_DIR) -> List[Path]:
    if not queue_dir.exists():
        return []
    files = [
        p
        for p in queue_dir.iterdir()
        if p.is_file()
        and p.suffix.lower() in SUPPORTED_EXTENSIONS
        and p.name.lower() not in IGNORED_FILENAMES
        and not p.name.startswith(("_", "."))
    ]
    return sorted(files, key=lambda p: p.name)


def safe_move(src: Path, dest_dir: Path) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / src.name
    if target.exists():
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        target = dest_dir / f"{src.stem}_{stamp}{src.suffix}"
    shutil.move(str(src), str(target))
    return target


def append_log(entry: Dict[str, Any], log_file: Path = LOG_FILE) -> None:
    log_file.parent.mkdir(parents=True, exist_ok=True)
    with log_file.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def publish_single_post(
    client: Optional[TelegramClient],
    channel_id: str,
    post: ParsedPost,
    dry_run: bool = False,
    sent_message_ids: Optional[List[int]] = None,
) -> List[int]:
    if not (post.body or post.metadata.image or post.metadata.video):
        raise ValueError("Post file is empty (no text, image, or video).")

    video = queued_video_path(post.metadata.video) if post.metadata.video else None

    chunks, parse_mode = render_chunks(post) if post.body else ([], None)
    reply_markup = build_reply_markup(post.metadata.buttons)
    message_ids = sent_message_ids if sent_message_ids is not None else []

    if dry_run:
        return [0]

    assert client is not None

    if post.metadata.image:
        if video is None and len(chunks) == 1 and len(chunks[0]) <= 1024:
            res = client.send_photo(
                chat_id=channel_id,
                image=post.metadata.image,
                caption=chunks[0],
                parse_mode=parse_mode,
                disable_notification=post.metadata.disable_notification,
                reply_markup=reply_markup,
            )
            message_ids.append(int(res["result"]["message_id"]))
            chunks = []
        else:
            res = client.send_photo(
                chat_id=channel_id,
                image=post.metadata.image,
                disable_notification=post.metadata.disable_notification,
            )
            message_ids.append(int(res["result"]["message_id"]))

    if video is not None:
        can_caption = len(chunks) == 1 and len(chunks[0]) <= 1024
        res = client.send_video(
            chat_id=channel_id, video=video,
            caption=chunks[0] if can_caption else None,
            parse_mode=parse_mode if can_caption else None,
            disable_notification=post.metadata.disable_notification,
            reply_markup=reply_markup if can_caption or not chunks else None,
        )
        message_ids.append(int(res["result"]["message_id"]))
        if can_caption:
            chunks = []

    for idx, chunk in enumerate(chunks):
        is_last = idx == len(chunks) - 1
        res = client.send_message(
            chat_id=channel_id,
            text=chunk,
            parse_mode=parse_mode,
            disable_web_page_preview=post.metadata.disable_web_page_preview,
            disable_notification=post.metadata.disable_notification,
            reply_markup=reply_markup if is_last else None,
        )
        message_ids.append(int(res["result"]["message_id"]))
        if not is_last:
            time.sleep(1.0)

    if post.metadata.pin and message_ids:
        client.pin_message(channel_id, message_ids[0], disable_notification=True)

    return message_ids


def write_step_summary(results: List[Dict[str, Any]], dry_run: bool) -> None:
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary_path:
        return

    lines = [
        f"## Telegram Queue Publisher {'(DRY RUN)' if dry_run else ''}",
        "",
        "| File | Status | Message IDs | Notes |",
        "| --- | --- | --- | --- |",
    ]
    for item in results:
        ids = ", ".join(str(m) for m in item.get("message_ids", [])) or "-"
        note = item.get("error") or item.get("archived_to") or "ok"
        lines.append(f"| `{item['file']}` | **{item['status']}** | {ids} | {note} |")

    with open(summary_path, "a", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def main() -> int:
    dry_run = os.environ.get("DRY_RUN", "false").strip().lower() == "true"
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    channel_id = os.environ.get("TELEGRAM_CHANNEL_ID", "").strip()

    queue_files = list_queue_files()
    if not queue_files:
        print("Queue is empty. Nothing to publish.")
        return 0

    if not dry_run:
        if not token:
            print("[ERROR] Missing TELEGRAM_BOT_TOKEN secret.", file=sys.stderr)
            return 1
        if not channel_id:
            print("[ERROR] Missing TELEGRAM_CHANNEL_ID secret.", file=sys.stderr)
            return 1

    client = None if dry_run else TelegramClient(token=token)
    results: List[Dict[str, Any]] = []
    had_failures = False

    for post_path in queue_files:
        timestamp = datetime.now(timezone.utc).isoformat()
        print(f"Processing: {post_path.name}")
        sent_message_ids: List[int] = []
        try:
            raw = post_path.read_text(encoding="utf-8")
            parsed = parse_post_file(raw)
            message_ids = publish_single_post(
                client, channel_id, parsed, dry_run=dry_run, sent_message_ids=sent_message_ids
            )

            archived_rel = ""
            if not dry_run:
                post_path.unlink()

                for attachment in (parsed.metadata.image, parsed.metadata.video):
                    if attachment and not attachment.startswith(("http://", "https://")):
                        media_src = (REPO_ROOT / attachment).resolve()
                        if (QUEUE_DIR / "media") in media_src.parents and media_src.is_file():
                            media_src.unlink()

            record = {
                "timestamp_utc": timestamp,
                "file": post_path.name,
                "status": "dry_run_ok" if dry_run else "published",
                "message_ids": message_ids,
                "channel": mask_channel_id(channel_id) if channel_id else "dry_run",
                "archived_to": archived_rel,
            }
            if not dry_run:
                append_log(record)
            results.append(record)
            print(f"[OK] {post_path.name} -> message_ids={message_ids}")

            if not dry_run:
                time.sleep(1.5)

        except Exception as exc:  # noqa: BLE001
            had_failures = True
            safe_err = redact_secret(str(exc), token)
            print(f"[FAILED] {post_path.name}: {safe_err}", file=sys.stderr)

            failed_rel = ""
            if not dry_run and post_path.exists():
                moved = safe_move(post_path, FAILED_DIR)
                failed_rel = str(moved.relative_to(REPO_ROOT))
                err_file = moved.with_suffix(moved.suffix + ".error.txt")
                err_file.write_text(f"Timestamp: {timestamp}\nError: {safe_err}\n", encoding="utf-8")

            record = {
                "timestamp_utc": timestamp,
                "file": post_path.name,
                "status": "failed",
                "message_ids": sent_message_ids,
                "channel": mask_channel_id(channel_id) if channel_id else "unknown",
                "archived_to": failed_rel,
                "error": safe_err,
            }
            if not dry_run:
                append_log(record)
            results.append(record)

    write_step_summary(results, dry_run=dry_run)
    return 1 if had_failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
