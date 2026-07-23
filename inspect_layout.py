"""inspect_layout.py — layout/coordinate analysis to re-confirm the four locked findings.

Usage:
    ./.venv/Scripts/python.exe inspect_layout.py "<path-to-pdf>" [num_pages]

For each page it reports:
  - the title line (first non-empty text line -> test-type identity)
  - whether a text layer exists (no-OCR check)
  - the dominant left-column x0 (labels) and value-column x0 (values), inferred
    from word clustering, to re-check the x~=38 / x~=97 grid claim
  - pdfplumber.find_tables() cell rows (label/value pairing check), first ~12 rows
And a per-file summary: page inventory (page -> title) so we can see the library
of reusable test-page templates.
"""
import sys
from collections import Counter
import pdfplumber


def title_of(page):
    text = page.extract_text() or ""
    for line in text.splitlines():
        if line.strip():
            return line.strip()
    return "(no text)"


def column_x0s(page):
    """Cluster word x0 positions to find the two dominant columns."""
    words = page.extract_words()
    if not words:
        return []
    # round x0 to nearest int and count
    xs = Counter(round(w["x0"]) for w in words)
    # merge counts within +/-2 px into buckets, keep the strongest bucket centers
    buckets = {}
    for x, c in sorted(xs.items()):
        placed = False
        for b in list(buckets):
            if abs(b - x) <= 3:
                buckets[b] += c
                placed = True
                break
        if not placed:
            buckets[x] = c
    top = sorted(buckets.items(), key=lambda kv: kv[1], reverse=True)[:4]
    return sorted(top, key=lambda kv: kv[0])  # by x position


def main():
    if len(sys.argv) < 2:
        print("usage: inspect_layout.py <path-to-pdf> [num_pages]")
        sys.exit(1)
    path = sys.argv[1]
    limit = int(sys.argv[2]) if len(sys.argv) > 2 else None

    inventory = []
    with pdfplumber.open(path) as pdf:
        pages = pdf.pages if limit is None else pdf.pages[:limit]
        print(f"# {path}")
        print(f"# total pages: {len(pdf.pages)}  (showing {len(pages)})\n")
        for i, page in enumerate(pages, 1):
            title = title_of(page)
            inventory.append((i, title))
            text = page.extract_text() or ""
            has_text = bool(text.strip())
            cols = column_x0s(page)
            print("=" * 90)
            print(f"PAGE {i}  |  text-layer: {'YES' if has_text else 'NO (OCR needed)'}")
            print(f"  TITLE: {title}")
            print(f"  column x0 clusters (x0 -> word_count): {cols}")
            tables = page.find_tables()
            print(f"  find_tables(): {len(tables)} table(s)")
            for t_idx, t in enumerate(tables):
                rows = t.extract()
                print(f"    -- table {t_idx} ({len(rows)} rows) first rows:")
                for r in rows[:12]:
                    cells = [ (c or "").strip() for c in r ]
                    print(f"       {cells}")
            print()

    print("\n" + "#" * 90)
    print("# PAGE INVENTORY  (page -> title == test-type template)")
    print("#" * 90)
    for i, title in inventory:
        print(f"  p{i:>3}: {title}")
    # distinct templates
    distinct = []
    seen = set()
    for _, title in inventory:
        key = title.upper()
        if key not in seen:
            seen.add(key)
            distinct.append(title)
    print(f"\n# distinct title lines: {len(distinct)}")
    for d in distinct:
        print(f"    * {d}")


if __name__ == "__main__":
    main()
