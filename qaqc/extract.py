"""Extract field values from a page, driven by a TestPageDef's FieldDefs.

Primary method is `table_label` (pdfplumber find_tables cells), which already
pairs the fixed label column (x0~=38) with the value column.  `line_label` and
`coord_anchor` are fallbacks for values that don't land cleanly in a table cell.
"""
from __future__ import annotations

import re
from typing import Optional

from .models import ExtractMethod, FieldDef, FieldValue


def _rows_for_page(page) -> list[list[str]]:
    """Flatten every find_tables() table into a list of cleaned cell-rows."""
    rows: list[list[str]] = []
    for table in page.find_tables():
        for r in table.extract():
            rows.append([(c or "").strip() for c in r])
    return rows


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().rstrip(":")).upper()


def parse_number(raw: Optional[str]) -> Optional[float]:
    """Pull the first numeric token out of a raw cell value."""
    if not raw:
        return None
    m = re.search(r"-?\d+(?:\.\d+)?", raw.replace(",", ""))
    return float(m.group()) if m else None


def _from_table(rows: list[list[str]], label: str, occurrence: int) -> Optional[str]:
    """Find a cell == label and return the neighbour cell (Nth occurrence)."""
    want = _norm(label)
    hit = 0
    for row in rows:
        for i, cell in enumerate(row):
            if _norm(cell) == want:
                if hit == occurrence:
                    # value is the immediately following cell (may be blank)
                    if i + 1 < len(row):
                        return row[i + 1]
                    return ""
                hit += 1
    return None


def _from_line(page, label: str, occurrence: int) -> Optional[str]:
    """Fallback: locate the label token, read upright words to its right on the line."""
    words = page.extract_words(extra_attrs=["upright"])
    want = _norm(label)
    # try to match the label as a contiguous run of words
    label_tokens = want.split(" ")
    n = len(label_tokens)
    hit = 0
    for idx in range(len(words) - n + 1):
        seq = words[idx: idx + n]
        if _norm(" ".join(w["text"] for w in seq)) == want:
            if hit != occurrence:
                hit += 1
                continue
            anchor = seq[-1]
            top, x1 = anchor["top"], anchor["x1"]
            same_line = [
                w for w in words
                if abs(w["top"] - top) <= 3 and w["x0"] > x1 + 1 and w.get("upright", True)
            ]
            same_line.sort(key=lambda w: w["x0"])
            # stop at a large x-gap (next label/column)
            out: list[str] = []
            prev_x1 = x1
            for w in same_line:
                if w["x0"] - prev_x1 > 60 and out:
                    break
                out.append(w["text"])
                prev_x1 = w["x1"]
            return " ".join(out).strip()
    return None


def _from_bbox(page, bbox: list[float]) -> Optional[str]:
    try:
        crop = page.crop(bbox)
        return (crop.extract_text() or "").strip()
    except Exception:
        return None


def _from_regex(page, pattern: str) -> Optional[str]:
    text = page.extract_text() or ""
    m = re.search(pattern, text)
    if not m:
        return None
    return (m.group(1) if m.groups() else m.group(0)).strip()


def _reduce(values: list[float], how: str) -> Optional[float]:
    if not values:
        return None
    if how == "max":
        return max(values)
    if how == "min":
        return min(values)
    if how == "mean":
        return sum(values) / len(values)
    if how == "spread_pct_of_min":
        # (max - min) / min * 100  -> "readings within X% of the lowest"
        lo = min(values)
        if len(values) < 2 or lo == 0:
            return None
        return (max(values) - lo) / abs(lo) * 100.0
    return values[0]  # "first"


def _from_table_column(page, anchor: str, column_header: str, how: str) -> Optional[str]:
    """Select the table containing `anchor`, find column(s) whose header matches
    `column_header`, collect numeric cells beneath them, and reduce (max/min/..).
    Handles measurement grids like the per-tap TTR '% Error' columns.
    """
    want_anchor = _norm(anchor)
    want_col = _norm(column_header)
    for table in page.find_tables():
        rows = [[(c or "").strip() for c in r] for r in table.extract()]
        flat = _norm(" ".join(c for r in rows for c in r))
        if want_anchor not in flat:
            continue
        # find the header row: first row with a cell matching the column header
        header_idx = None
        col_idxs: list[int] = []
        for ri, row in enumerate(rows):
            hits = [ci for ci, cell in enumerate(row) if want_col in _norm(cell)]
            if hits:
                header_idx, col_idxs = ri, hits
                break
        if header_idx is None:
            continue
        values: list[float] = []
        for row in rows[header_idx + 1:]:
            for ci in col_idxs:
                if ci < len(row):
                    v = parse_number(row[ci])
                    if v is not None:
                        values.append(v)
        reduced = _reduce(values, how)
        return None if reduced is None else str(reduced)
    return None


def _from_table_row(page, anchor: str, row_label: str, how: str) -> Optional[str]:
    """In the table containing `anchor`, find the row whose first cell matches
    `row_label`, collect the numeric cells in that row, and reduce them.
    Used for per-measurement-row checks (pole balance, row minimum, ...).
    """
    want_anchor = _norm(anchor)
    want_row = _norm(row_label)
    for table in page.find_tables():
        rows = [[(c or "").strip() for c in r] for r in table.extract()]
        flat = _norm(" ".join(c for r in rows for c in r))
        if want_anchor not in flat:
            continue
        for row in rows:
            if not row:
                continue
            if want_row in _norm(row[0]):
                values = [v for cell in row[1:]
                          if (v := parse_number(cell)) is not None]
                reduced = _reduce(values, how)
                return None if reduced is None else str(reduced)
    return None


def _extract_one(fd: FieldDef, page, rows: list[list[str]]) -> Optional[str]:
    if fd.method == ExtractMethod.TABLE_LABEL and fd.label:
        raw = _from_table(rows, fd.label, fd.occurrence)
        if raw in (None, ""):                        # graceful fallback to line scan
            line_raw = _from_line(page, fd.label, fd.occurrence)
            raw = line_raw if line_raw else raw
        return raw
    if fd.method == ExtractMethod.LINE_LABEL and fd.label:
        return _from_line(page, fd.label, fd.occurrence)
    if fd.method == ExtractMethod.COORD_ANCHOR and fd.bbox:
        return _from_bbox(page, fd.bbox)
    if fd.method == ExtractMethod.REGEX and fd.regex:
        return _from_regex(page, fd.regex)
    if fd.method == ExtractMethod.TABLE_COLUMN and fd.table_anchor and fd.column_header:
        return _from_table_column(page, fd.table_anchor, fd.column_header, fd.reduce)
    if fd.method == ExtractMethod.TABLE_ROW and fd.table_anchor and fd.row_label:
        return _from_table_row(page, fd.table_anchor, fd.row_label, fd.reduce)
    return None


def extract_fields(pages, field_defs: list[FieldDef]) -> dict[str, FieldValue]:
    """Extract each field across a group of pages (primary + continuations).

    For every field, the first non-empty hit across the group wins -- so a value
    that lives on a continuation page (e.g. the TTR grid on page 2) is found even
    though the header identifies the test on page 1.
    """
    if not isinstance(pages, (list, tuple)):
        pages = [pages]
    rows_cache: dict[int, list[list[str]]] = {}

    def rows_for(idx: int, page) -> list[list[str]]:
        if idx not in rows_cache:
            rows_cache[idx] = _rows_for_page(page)
        return rows_cache[idx]

    out: dict[str, FieldValue] = {}
    for fd in field_defs:
        chosen: Optional[str] = None
        # coord_anchor is a position on a SPECIFIC page -> only the primary page;
        # the same bbox on a continuation/chart page grabs unrelated text.
        search_pages = pages[:1] if fd.method == ExtractMethod.COORD_ANCHOR else pages
        for idx, page in enumerate(search_pages):
            raw = _extract_one(fd, page, rows_for(idx, page))
            if raw not in (None, ""):
                chosen = raw
                break
            if chosen is None and raw is not None:
                chosen = raw                         # remember a blank ('') over None
        raw_clean = (chosen or "").strip()
        out[fd.name] = FieldValue(
            name=fd.name,
            raw=raw_clean or None,
            value=parse_number(raw_clean),
            present=bool(raw_clean),
        )
    return out
