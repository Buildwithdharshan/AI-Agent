"""Safe Telegram message splitting and response formatting helpers.

Respects Telegram's 4096-character limit per message and keeps fenced Markdown
code blocks balanced when splitting long responses across multiple messages.
"""

from __future__ import annotations

from typing import Any

TELEGRAM_MAX_CHUNK = 3900  # Safety margin under Telegram's 4096 hard limit


def format_sources_footer(sources: list[dict[str, Any]] | None, max_sources: int = 3) -> str:
    """Build a concise, clean citation footer for RAG responses."""
    if not sources:
        return ""
    lines: list[str] = ["", "Sources:"]
    seen: set[tuple[str, int | None, int]] = set()
    added = 0
    for src in sources:
        filename = str(src.get("filename") or "Document").strip()
        page = src.get("page_number")
        ver = int(src.get("version_number") or 1)
        key = (filename, page, ver)
        if key in seen:
            continue
        seen.add(key)
        page_label = f", p.{page}" if page is not None else ""
        lines.append(f"• {filename} (V{ver}{page_label})")
        added += 1
        if added >= max_sources:
            break
    return "\n".join(lines) if added else ""


def split_telegram_message(text: str, max_len: int = TELEGRAM_MAX_CHUNK) -> list[str]:
    """Split text cleanly into chunks <= max_len while keeping fenced code blocks intact."""
    content = (text or "").strip()
    if not content:
        return []
    if len(content) <= max_len:
        return [content]

    chunks: list[str] = []
    current_lines: list[str] = []
    current_len = 0
    in_fence = False
    fence_lang = ""

    def _flush() -> None:
        nonlocal current_lines, current_len
        if not current_lines:
            return
        body = "\n".join(current_lines).rstrip()
        if in_fence:
            body = f"{body}\n```"
        if body:
            chunks.append(body)
        current_lines = [f"```{fence_lang}"] if in_fence else []
        current_len = len(current_lines[0]) + 1 if current_lines else 0

    for line in content.split("\n"):
        # Hard-wrap an abnormally long single line
        remaining = line
        while len(remaining) > max_len - 20:
            slice_at = remaining.rfind(" ", 0, max_len - 20)
            if slice_at <= 0:
                slice_at = max_len - 20
            part = remaining[:slice_at]
            if current_len + len(part) + 1 > max_len and current_lines:
                _flush()
            current_lines.append(part)
            current_len += len(part) + 1
            remaining = remaining[slice_at:].lstrip()

        projected = current_len + len(remaining) + 1 + (4 if in_fence else 0)
        if projected > max_len and current_lines:
            _flush()

        current_lines.append(remaining)
        current_len += len(remaining) + 1

        stripped = remaining.lstrip()
        if stripped.startswith("```"):
            if not in_fence:
                in_fence = True
                fence_lang = stripped[3:].strip().split()[0] if len(stripped) > 3 else ""
            else:
                in_fence = False
                fence_lang = ""

    if current_lines:
        final_body = "\n".join(current_lines).strip()
        if final_body and final_body != f"```{fence_lang}":
            if in_fence and not final_body.endswith("```"):
                final_body = f"{final_body}\n```"
            chunks.append(final_body)

    return chunks
