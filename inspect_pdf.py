"""inspect_pdf.py — dump the text layer of a PDF, page by page.

Usage:
    ./.venv/Scripts/python.exe inspect_pdf.py "<path-to-pdf>" [num_pages]

Prints, for each page: the raw extracted text. If a page yields no text,
that page has no text layer (would need OCR) — flagged explicitly.
"""
import sys
import pdfplumber


def main():
    if len(sys.argv) < 2:
        print("usage: inspect_pdf.py <path-to-pdf> [num_pages]")
        sys.exit(1)
    path = sys.argv[1]
    limit = int(sys.argv[2]) if len(sys.argv) > 2 else None

    with pdfplumber.open(path) as pdf:
        pages = pdf.pages if limit is None else pdf.pages[:limit]
        print(f"# {path}")
        print(f"# total pages: {len(pdf.pages)}  (showing {len(pages)})\n")
        for i, page in enumerate(pages, 1):
            text = page.extract_text() or ""
            has_text = bool(text.strip())
            print(f"{'='*78}")
            print(f"PAGE {i}  |  text-layer: {'YES' if has_text else 'NO (needs OCR)'}"
                  f"  |  chars: {len(text)}")
            print(f"{'='*78}")
            print(text)
            print()


if __name__ == "__main__":
    main()
