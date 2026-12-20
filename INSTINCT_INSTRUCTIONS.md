# Operating Guide for Instinct (AI Publishing Agent)

This repository is fully automated. Follow these rules to publish AI news and prompts to the Telegram channel reliably.

## 1. How to Publish a Post
1. Create a UTF-8 `.md` or `.txt` file inside `queue/`.
2. Recommended filename format (controls publish order):
   `YYYY-MM-DD_HHMM_short-slug.md` (e.g., `2026-12-21_0900_gemini-prompt.md`).
3. Commit and push to `main` (or `master`).
4. GitHub Actions (`.github/workflows/publish.yml`) triggers automatically, publishes to Telegram, deletes the successful post file from `queue/`, and appends a JSON line to `logs/publish_log.jsonl`.

## 2. Supported Post Formats

### Option A — Plain Markdown or Text (Simplest)
Just write normal Markdown (`# Heading`, `**bold**`, `*italic*`, `` `code` ``, triple-backtick code blocks, `> quote`, `[link](url)`). No frontmatter is required.

### Option B — Optional Frontmatter
Add a `---` block at the very top of the file if you want extra controls:

```markdown
---
parse_mode: markdown
image: queue/media/cover.png
disable_web_page_preview: true
disable_notification: false
pin: false
buttons:
  - Button Label | https://example.com
---
Your post content here...
```

- `parse_mode`: `markdown` (default, safely converted to Telegram HTML), `html`, or `plain`.
- `image`: External `https://...` URL or repo-relative path like `queue/media/photo.jpg`.
- `buttons`: Optional list of `Label | URL` inline URL buttons.

## 3. Rules & Limits
- Never hardcode or commit `TELEGRAM_BOT_TOKEN` or `TELEGRAM_CHANNEL_ID`.
- Files starting with `_` or `.` inside `queue/` are ignored (useful for drafts).
- Long posts (> 3800 chars) are automatically split on paragraph boundaries into sequential Telegram messages.
- If a post has an `image` and text longer than 1024 chars, the image is sent first, followed immediately by the formatted text.

## 4. Verification & Troubleshooting
- **Check run status:** Read the GitHub Actions run summary (`GITHUB_STEP_SUMMARY`) and `logs/publish_log.jsonl`.
- **Dry-run test:** Trigger `publish.yml` via `workflow_dispatch` with `dry_run: true` to validate parsing without sending to Telegram.
- **If a post fails:** It is moved to `failed/<filename>` alongside `failed/<filename>.error.txt` containing the exact error reason. Fix the file and move it back to `queue/`.
