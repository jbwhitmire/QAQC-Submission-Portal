"""Orchestrate validation of a submittal PDF: identify -> extract -> rules."""
from __future__ import annotations

from pathlib import Path

import pdfplumber

from .extract import extract_fields
from .identify import identify_page, title_present
from .models import PageResult, SubmittalResult, TestPageDef
from .rules import evaluate_rule


def validate_pdf(path: str | Path, definitions: list[TestPageDef]) -> SubmittalResult:
    """Validate a submittal.

    Pages are grouped into test instances: an identified (header-bearing) page
    plus any immediately-following header-less pages that repeat its title
    (chart/continuation pages).  Fields are extracted across the whole group, so
    values on a continuation page (e.g. a page-2 TTR grid) are still found.  A
    header-less page that does NOT repeat the current title ends the group and
    is reported as genuinely unidentified (a test type not yet defined).
    """
    path = Path(path)
    result = SubmittalResult(source_path=str(path), file_name=path.name, page_count=0)

    with pdfplumber.open(str(path)) as pdf:
        result.page_count = len(pdf.pages)

        # --- pass 1: assign every page to a group or mark it unidentified ----
        groups: list[dict] = []          # {'def', 'title', 'primary': int, 'pages': [(i, page)]}
        loose: list[tuple[int, str | None]] = []   # (page_number, title) truly unidentified
        current: dict | None = None
        for i, page in enumerate(pdf.pages, 1):
            definition, title = identify_page(page, definitions)
            if definition is not None:
                current = {"def": definition, "title": title, "primary": i,
                           "pages": [(i, page)]}
                groups.append(current)
            elif current is not None and title_present(page, current["def"]):
                current["pages"].append((i, page))          # continuation page
            else:
                loose.append((i, title))
                current = None

        # --- pass 2: extract + validate each group --------------------------
        for g in groups:
            definition = g["def"]
            pages_only = [pg for _, pg in g["pages"]]
            field_values = extract_fields(pages_only, definition.fields)
            primary = PageResult(
                page_number=g["primary"], identified=True,
                test_id=definition.id, test_name=definition.display_name,
                title_line=g["title"], fields=list(field_values.values()),
            )
            for rule in definition.rules:
                primary.rule_results.append(evaluate_rule(rule, field_values))
            result.pages.append(primary)
            for (pnum, _) in g["pages"][1:]:
                result.pages.append(PageResult(
                    page_number=pnum, identified=False, continuation=True,
                    test_id=definition.id,
                    test_name=f"{definition.display_name} (cont.)",
                ))

        for pnum, title in loose:
            result.pages.append(PageResult(page_number=pnum, identified=False,
                                           title_line=title))

    result.pages.sort(key=lambda p: p.page_number)
    return result


def validate_paths(paths: list[str | Path], definitions: list[TestPageDef]) -> list[SubmittalResult]:
    return [validate_pdf(p, definitions) for p in paths]
