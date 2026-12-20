"""Unit tests for formatter and publisher logic (no network calls)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from formatter import markdown_to_telegram_html, parse_post_file, render_chunks
from publisher import build_reply_markup, redact_secret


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
