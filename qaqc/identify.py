"""Identify which test-page definition a PDF page corresponds to.

The naive "first non-empty line == title" heuristic is fragile: rotated chart
axis labels ("smhogeM" == Megohms bottom-to-top), section banners ("BI-ANNUAL"),
and a leaked PowerDB UI status line all masquerade as the first line.  So we:

  1. Reconstruct text from UPRIGHT words only (drops rotated axis labels).
  2. Match a definition when any of its `title_contains` phrases appears in that
     upright text (case-insensitive) -- a whitelist, not position-based.
  3. Also compute the largest-font top-of-page line for human-readable reporting.
"""
from __future__ import annotations

from typing import Optional

from .models import TestPageDef


def upright_text(page) -> str:
    """Page text using only upright words (excludes rotated chart labels)."""
    words = page.extract_words(extra_attrs=["upright"])
    kept = [w["text"] for w in words if w.get("upright", True)]
    return " ".join(kept)


def dominant_title_line(page) -> Optional[str]:
    """Best-guess human title: the largest-font text line in the top third."""
    chars = [c for c in page.chars if c.get("upright", True)]
    if not chars:
        text = page.extract_text() or ""
        return text.splitlines()[0].strip() if text.strip() else None
    top_limit = page.height / 3.0
    # group chars into lines by rounded 'top', keep those in the top third
    lines: dict[int, list[dict]] = {}
    for c in chars:
        if c["top"] > top_limit:
            continue
        lines.setdefault(round(c["top"]), []).append(c)
    if not lines:
        return None
    # score each line by its max font size; pick the biggest, tie-break topmost
    def line_size(cs: list[dict]) -> float:
        return max(c.get("size", 0) for c in cs)

    best_top = max(lines, key=lambda t: (line_size(lines[t]), -t))
    cs = sorted(lines[best_top], key=lambda c: c["x0"])
    return "".join(c["text"] for c in cs).strip() or None


def title_present(page, definition: TestPageDef) -> bool:
    """True if the page carries the definition's title (ignoring header anchors).

    Used to attach a header-less continuation/chart page to the test that
    precedes it: the chart pages repeat the test title but drop the header.
    """
    hay = upright_text(page).upper()
    return any(phrase.upper() in hay for phrase in definition.title_contains)


def identify_page(page, definitions: list[TestPageDef]) -> tuple[Optional[TestPageDef], Optional[str]]:
    """Return (matched definition or None, dominant title line for reporting)."""
    hay = upright_text(page).upper()
    title = dominant_title_line(page)
    for d in definitions:
        title_hit = any(phrase.upper() in hay for phrase in d.title_contains)
        if not title_hit:
            continue
        # structural anchor gate: every requires_all phrase must be present too,
        # so chart/continuation pages that only repeat the title are excluded.
        if all(a.upper() in hay for a in d.requires_all):
            return d, title
    return None, title
