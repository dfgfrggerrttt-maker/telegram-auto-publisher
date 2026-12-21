"""Convert Markdown posts and optional frontmatter into Telegram-safe HTML."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from typing import List, Optional, Tuple


@dataclass
class PostMetadata:
    parse_mode: str = "markdown"  # markdown | html | plain
    image: Optional[str] = None
    video: Optional[str] = None
    disable_web_page_preview: bool = False
    disable_notification: bool = False
    pin: bool = False
    buttons: List[Tuple[str, str]] = field(default_factory=list)


@dataclass
class ParsedPost:
    metadata: PostMetadata
    body: str


def _parse_bool(value: str, default: bool = False) -> bool:
    cleaned = value.strip().lower()
    if cleaned in {"true", "yes", "1", "on"}:
        return True
    if cleaned in {"false", "no", "0", "off"}:
        return False
    return default


def parse_post_file(raw_text: str) -> ParsedPost:
    """Parse optional YAML-style frontmatter and body from a .md or .txt file."""
    text = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    metadata = PostMetadata()

    if not text.startswith("---\n"):
        return ParsedPost(metadata=metadata, body=text.strip())

    lines = text.split("\n")
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break

    if end_idx is None:
        return ParsedPost(metadata=metadata, body=text.strip())

    fm_lines = lines[1:end_idx]
    body = "\n".join(lines[end_idx + 1 :]).strip()

    in_buttons = False
    for line in fm_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        if in_buttons and stripped.startswith("- "):
            item = stripped[2:].strip()
            if "|" in item:
                label, url = item.split("|", 1)
                label = label.strip().strip('"').strip("'")
                url = url.strip().strip('"').strip("'")
                if label and url:
                    metadata.buttons.append((label, url))
            continue

        in_buttons = False
        if ":" not in stripped:
            continue

        key, raw_val = stripped.split(":", 1)
        key = key.strip().lower()
        val = raw_val.strip().strip('"').strip("'")

        if key == "buttons":
            in_buttons = True
        elif key == "parse_mode" and val.lower() in {"markdown", "html", "plain"}:
            metadata.parse_mode = val.lower()
        elif key == "image" and val:
            metadata.image = val
        elif key == "video" and val:
            metadata.video = val
        elif key == "disable_web_page_preview":
            metadata.disable_web_page_preview = _parse_bool(val, False)
        elif key == "disable_notification":
            metadata.disable_notification = _parse_bool(val, False)
        elif key == "pin":
            metadata.pin = _parse_bool(val, False)

    return ParsedPost(metadata=metadata, body=body)


def markdown_to_telegram_html(md_text: str) -> str:
    """Convert standard Markdown into Telegram-compatible HTML safely.

    Code blocks and inline code are extracted first so prompt text, symbols,
    and underscores inside code are never altered.
    """
    tokens: List[str] = []

    def stash(html_fragment: str) -> str:
        placeholder = f"\x00TGTOKEN{len(tokens)}\x00"
        tokens.append(html_fragment)
        return placeholder

    # 1. Fenced code blocks: ```lang ... ```
    def repl_code_block(match: re.Match[str]) -> str:
        lang = (match.group(1) or "").strip()
        code = match.group(2)
        escaped_code = html.escape(code.strip("\n"))
        if lang:
            safe_lang = html.escape(lang, quote=True)
            return stash(f'<pre><code class="language-{safe_lang}">{escaped_code}</code></pre>')
        return stash(f"<pre>{escaped_code}</pre>")

    text = re.sub(r"```([a-zA-Z0-9_+-]*)\n(.*?)```", repl_code_block, md_text, flags=re.DOTALL)

    # 2. Inline code: `code`
    def repl_inline_code(match: re.Match[str]) -> str:
        return stash(f"<code>{html.escape(match.group(1))}</code>")

    text = re.sub(r"`([^`\n]+)`", repl_inline_code, text)

    # 3. Markdown links: [label](url)
    def repl_link(match: re.Match[str]) -> str:
        label = html.escape(match.group(1))
        url = html.escape(match.group(2).strip(), quote=True)
        return stash(f'<a href="{url}">{label}</a>')

    text = re.sub(r"\[([^\]\n]+)\]\((https?://[^\s)]+)\)", repl_link, text)

    # 4. Escape remaining HTML characters
    text = html.escape(text)

    # 5. Headings (# Title -> <b>Title</b>)
    text = re.sub(r"^(#{1,6})\s+(.+)$", r"<b>\2</b>", text, flags=re.MULTILINE)

    # 6. Blockquotes (> line) - merge consecutive quote lines
    lines = text.split("\n")
    merged_lines: List[str] = []
    quote_buffer: List[str] = []

    def flush_quote() -> None:
        if quote_buffer:
            merged_lines.append("<blockquote>" + "\n".join(quote_buffer) + "</blockquote>")
            quote_buffer.clear()

    for line in lines:
        if line.startswith("&gt; "):
            quote_buffer.append(line[5:])
        elif line == "&gt;":
            quote_buffer.append("")
        else:
            flush_quote()
            merged_lines.append(line)
    flush_quote()
    text = "\n".join(merged_lines)

    # 7. Inline styles: bold, italic, strikethrough, spoiler
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text, flags=re.DOTALL)
    text = re.sub(r"__(.+?)__", r"<b>\1</b>", text, flags=re.DOTALL)
    text = re.sub(r"~~(.+?)~~", r"<s>\1</s>", text, flags=re.DOTALL)
    text = re.sub(r"\|\|(.+?)\|\|", r"<tg-spoiler>\1</tg-spoiler>", text, flags=re.DOTALL)
    text = re.sub(r"(?<!\w)\*([^\*\n]+)\*(?!\w)", r"<i>\1</i>", text)

    # 8. Restore stashed HTML fragments
    for idx, fragment in enumerate(tokens):
        text = text.replace(f"\x00TGTOKEN{idx}\x00", fragment)

    return text.strip()


def split_raw_text(text: str, max_length: int = 3800) -> List[str]:
    """Split long raw text into chunks on paragraph/line boundaries before formatting."""
    if len(text) <= max_length:
        return [text]

    paragraphs = text.split("\n\n")
    chunks: List[str] = []
    current = ""

    for para in paragraphs:
        candidate = f"{current}\n\n{para}".strip() if current else para
        if len(candidate) <= max_length:
            current = candidate
            continue

        if current:
            chunks.append(current)
            current = ""

        if len(para) <= max_length:
            current = para
        else:
            for line in para.split("\n"):
                line_candidate = f"{current}\n{line}".strip() if current else line
                if len(line_candidate) <= max_length:
                    current = line_candidate
                else:
                    if current:
                        chunks.append(current)
                        current = ""
                    while len(line) > max_length:
                        chunks.append(line[:max_length])
                        line = line[max_length:]
                    current = line

    if current:
        chunks.append(current)

    return chunks


def render_chunks(post: ParsedPost, max_chunk_chars: int = 3800) -> Tuple[List[str], Optional[str]]:
    """Return (formatted_chunks, telegram_parse_mode)."""
    mode = post.metadata.parse_mode
    if mode == "plain":
        return split_raw_text(post.body, max_length=4000), None

    if mode == "html":
        return split_raw_text(post.body, max_length=4000), "HTML"

    raw_chunks = split_raw_text(post.body, max_length=max_chunk_chars)
    formatted = [markdown_to_telegram_html(chunk) for chunk in raw_chunks]
    return formatted, "HTML"
