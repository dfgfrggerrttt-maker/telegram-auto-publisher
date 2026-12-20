"""Unit tests for formatter and publisher logic (no network calls)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from formatter import markdown_to_telegram_html, parse_post_file, render_chunks
import publisher
from publisher import build_reply_markup, redact_secret


class TestPublisher(unittest.TestCase):
    def test_successful_post_is_deleted_not_archived(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            queue_dir = root / "queue"
            queue_dir.mkdir()
            logs_dir = root / "logs"
            post_path = queue_dir / "post.txt"
            post_path.write_text("A short test post.", encoding="utf-8")

            class FakeTelegramClient:
                def __init__(self, token: str) -> None:
                    self.token = token

                def send_message(self, **kwargs: object) -> dict[str, object]:
                    return {"result": {"message_id": 321}}

            def write_test_log(entry: dict[str, object]) -> None:
                logs_dir.mkdir(parents=True, exist_ok=True)
                with (logs_dir / "publish_log.jsonl").open("a", encoding="utf-8") as log_file:
                    log_file.write(json.dumps(entry) + "\n")

            with (
                patch.multiple(
                    publisher,
                    QUEUE_DIR=queue_dir,
                    PUBLISHED_DIR=root / "published",
                    FAILED_DIR=root / "failed",
                    LOGS_DIR=logs_dir,
                    LOG_FILE=logs_dir / "publish_log.jsonl",
                ),
                patch.object(publisher, "list_queue_files", return_value=[post_path]),
                patch.object(publisher, "append_log", side_effect=write_test_log),
                patch.object(publisher, "TelegramClient", FakeTelegramClient),
                patch.object(publisher.time, "sleep", return_value=None),
                patch.dict(
                    os.environ,
                    {
                        "DRY_RUN": "false",
                        "TELEGRAM_BOT_TOKEN": "test-token",
                        "TELEGRAM_CHANNEL_ID": "@test",
                        "GITHUB_STEP_SUMMARY": "",
                    },
                ),
            ):
                result = publisher.main()

            self.assertEqual(result, 0)
            self.assertFalse(post_path.exists())
            self.assertFalse((root / "published" / "post.txt").exists())
            entries = [
                json.loads(line)
                for line in (logs_dir / "publish_log.jsonl").read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual(entries[0]["status"], "published")
            self.assertEqual(entries[0]["message_ids"], [321])
            self.assertEqual(entries[0]["archived_to"], "")


class TestFormatter(unittest.TestCase):
    def test_plain_post_without_frontmatter(self) -> None:
        raw = "مرحباً بكم في القناة!\n\nهذا منشور **مهم** عن الذكاء الاصطناعي."
        parsed = parse_post_file(raw)
        self.assertEqual(parsed.metadata.parse_mode, "markdown")
        self.assertIsNone(parsed.metadata.image)
        chunks, mode = render_chunks(parsed)
        self.assertEqual(mode, "HTML")
        self.assertEqual(len(chunks), 1)
        self.assertIn("<b>مهم</b>", chunks[0])

    def test_frontmatter_and_buttons(self) -> None:
        raw = """---
parse_mode: markdown
image: https://example.com/ai.png
disable_web_page_preview: true
disable_notification: false
pin: true
buttons:
  - جرّب الأداة | https://example.com/tool
  - قناة اليوتيوب | https://youtube.com/@example
---
# خبر عاجل

استخدم `prompt_v2` مع النموذج الجديد.
"""
        parsed = parse_post_file(raw)
        self.assertEqual(parsed.metadata.image, "https://example.com/ai.png")
        self.assertTrue(parsed.metadata.disable_web_page_preview)
        self.assertFalse(parsed.metadata.disable_notification)
        self.assertTrue(parsed.metadata.pin)
        self.assertEqual(len(parsed.metadata.buttons), 2)

        markup = build_reply_markup(parsed.metadata.buttons)
        self.assertIsNotNone(markup)
        self.assertEqual(markup["inline_keyboard"][0][0]["text"], "جرّب الأداة")

        chunks, mode = render_chunks(parsed)
        self.assertEqual(mode, "HTML")
        self.assertIn("<b>خبر عاجل</b>", chunks[0])
        self.assertIn("<code>prompt_v2</code>", chunks[0])

    def test_code_blocks_preserve_special_chars(self) -> None:
        raw = """برومبت اليوم:

```text
Act as a <senior_engineer> & write *clean* code_v1
```
"""
        html_out = markdown_to_telegram_html(raw)
        self.assertIn("&lt;senior_engineer&gt; &amp; write *clean* code_v1", html_out)
        self.assertNotIn("<i>clean</i>", html_out)

    def test_long_post_splits_cleanly(self) -> None:
        paragraph = "فقرة طويلة لاختبار تقسيم المنشورات تلقائياً. " * 60
        raw = f"{paragraph}\n\n{paragraph}\n\n{paragraph}"
        parsed = parse_post_file(raw)
        chunks, _ = render_chunks(parsed, max_chunk_chars=2500)
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertLessEqual(len(chunk), 4096)

    def test_secret_redaction(self) -> None:
        token = "123456:ABC-DEF-SECRET"
        msg = f"Failed POST https://api.telegram.org/bot{token}/sendMessage"
        safe = redact_secret(msg, token)
        self.assertNotIn(token, safe)
        self.assertIn("***REDACTED***", safe)


if __name__ == "__main__":
    unittest.main()
