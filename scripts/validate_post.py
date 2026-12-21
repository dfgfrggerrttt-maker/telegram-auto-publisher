#!/usr/bin/env python3
"""Validate one or more queued post files locally or in CI before publishing."""

from __future__ import annotations

import sys
from pathlib import Path

from formatter import parse_post_file, render_chunks
from publisher import queued_video_path


def validate_file(path: Path) -> bool:
    if not path.exists() or not path.is_file():
        print(f"[ERROR] File not found: {path}")
        return False

    raw = path.read_text(encoding="utf-8")
    parsed = parse_post_file(raw)

    if not (parsed.body or parsed.metadata.image or parsed.metadata.video):
        print(f"[ERROR] Empty post (no text, image, or video): {path}")
        return False

    if parsed.metadata.video:
        try:
            queued_video_path(parsed.metadata.video)
        except (OSError, ValueError) as exc:
            print(f"[ERROR] Invalid video in {path}: {exc}")
            return False

    chunks, parse_mode = render_chunks(parsed)
    for idx, chunk in enumerate(chunks, start=1):
        if len(chunk) > 4096:
            print(f"[ERROR] Chunk {idx} in {path} exceeds 4096 chars ({len(chunk)}).")
            return False

    print(
        f"[OK] {path.name} | mode={parsed.metadata.parse_mode} "
        f"(api={parse_mode or 'plain'}) | chunks={len(chunks)} | "
        f"image={parsed.metadata.image or 'none'} | buttons={len(parsed.metadata.buttons)}"
    )
    return True


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        queue_dir = Path("queue")
        targets = sorted(
            p
            for p in queue_dir.iterdir()
            if p.is_file() and p.suffix.lower() in {".md", ".txt"} and not p.name.startswith(("_", "."))
        )
    else:
        targets = [Path(arg) for arg in argv[1:]]

    if not targets:
        print("No post files to validate.")
        return 0

    all_ok = all(validate_file(target) for target in targets)
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
