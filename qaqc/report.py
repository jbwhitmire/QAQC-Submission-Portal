"""Aggregate SubmittalResults into an Excel workbook, an HTML page, and console text.

Excel: one row per rule FAILURE (the actionable output) plus a Summary sheet and
a Coverage sheet listing unidentified pages so gaps in the definition library are
visible.
"""
from __future__ import annotations

import html
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from .models import SubmittalResult

_HEADER_FILL = PatternFill("solid", fgColor="1F3864")
_HEADER_FONT = Font(bold=True, color="FFFFFF")
_FAIL_FILL = PatternFill("solid", fgColor="F8CBAD")
_WARN_FILL = PatternFill("solid", fgColor="FFE699")


def _style_header(ws, ncols: int) -> None:
    for c in range(1, ncols + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(vertical="center")


def write_excel(results: list[SubmittalResult], out_path: str | Path) -> Path:
    out_path = Path(out_path)
    wb = Workbook()

    # --- Failures sheet ---------------------------------------------------- #
    ws = wb.active
    ws.title = "Failures"
    cols = ["Submittal", "Page", "Test Type", "Rule", "Severity",
            "Field", "Value Found", "Detail", "Placeholder Criteria"]
    ws.append(cols)
    _style_header(ws, len(cols))
    for res in results:
        for page_no, r in res.all_failures:
            page = next(p for p in res.pages if p.page_number == page_no)
            ws.append([
                res.file_name, page_no, page.test_name or "", r.rule, r.severity.value,
                r.field or "", r.value_found or "", r.detail,
                "YES" if r.placeholder else "",
            ])
            row = ws.max_row
            fill = _WARN_FILL if r.severity.value == "warn" else _FAIL_FILL
            ws.cell(row=row, column=5).fill = fill
    widths = [26, 6, 34, 26, 9, 20, 18, 44, 10]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = w
    ws.freeze_panes = "A2"

    # --- Summary sheet ----------------------------------------------------- #
    sm = wb.create_sheet("Summary")
    sm.append(["Submittal", "Pages", "Identified", "Unidentified",
               "Failures", "Result"])
    _style_header(sm, 6)
    for res in results:
        ident = sum(1 for p in res.pages if p.identified)
        sm.append([
            res.file_name, res.page_count, ident,
            len(res.unidentified_pages), len(res.all_failures),
            "PASS" if res.passed else "FAIL",
        ])
    for i, w in enumerate([26, 7, 11, 13, 9, 8], 1):
        sm.column_dimensions[sm.cell(row=1, column=i).column_letter].width = w
    sm.freeze_panes = "A2"

    # --- Coverage sheet ---------------------------------------------------- #
    cov = wb.create_sheet("Coverage")
    cov.append(["Submittal", "Page", "Status", "Title Line (detected)"])
    _style_header(cov, 4)
    for res in results:
        for p in res.pages:
            status = p.test_name if (p.identified or p.continuation) else "UNIDENTIFIED"
            cov.append([res.file_name, p.page_number, status, p.title_line or ""])
    for i, w in enumerate([26, 6, 34, 50], 1):
        cov.column_dimensions[cov.cell(row=1, column=i).column_letter].width = w
    cov.freeze_panes = "A2"

    wb.save(out_path)
    return out_path


def write_html(results: list[SubmittalResult], out_path: str | Path) -> Path:
    out_path = Path(out_path)
    rows = []
    for res in results:
        for page_no, r in res.all_failures:
            page = next(p for p in res.pages if p.page_number == page_no)
            cls = "warn" if r.severity.value == "warn" else "fail"
            rows.append(
                f"<tr class='{cls}'><td>{html.escape(res.file_name)}</td>"
                f"<td>{page_no}</td><td>{html.escape(page.test_name or '')}</td>"
                f"<td>{html.escape(r.rule)}</td><td>{r.severity.value}</td>"
                f"<td>{html.escape(r.field or '')}</td>"
                f"<td>{html.escape(r.value_found or '')}</td>"
                f"<td>{html.escape(r.detail)}</td></tr>"
            )
    body = "\n".join(rows) or "<tr><td colspan='8'>No failures.</td></tr>"
    doc = f"""<!doctype html><meta charset="utf-8">
<title>QAQC Validation Report</title>
<style>
 body{{font:14px system-ui,Segoe UI,sans-serif;margin:24px;color:#1a1a1a}}
 h1{{font-size:20px}} table{{border-collapse:collapse;width:100%}}
 th,td{{border:1px solid #ccc;padding:6px 8px;text-align:left;vertical-align:top}}
 th{{background:#1F3864;color:#fff}}
 tr.fail td{{background:#fbe4dc}} tr.warn td{{background:#fff5da}}
</style>
<h1>QAQC Validation Report</h1>
<table><thead><tr>
<th>Submittal</th><th>Page</th><th>Test Type</th><th>Rule</th><th>Severity</th>
<th>Field</th><th>Value Found</th><th>Detail</th></tr></thead>
<tbody>{body}</tbody></table>"""
    out_path.write_text(doc, encoding="utf-8")
    return out_path


def console_summary(results: list[SubmittalResult]) -> str:
    lines: list[str] = []
    for res in results:
        ident = sum(1 for p in res.pages if p.identified)
        status = "PASS" if res.passed else "FAIL"
        lines.append(f"\n{res.file_name}  [{status}]")
        lines.append(f"  pages: {res.page_count} | identified: {ident} | "
                     f"unidentified: {len(res.unidentified_pages)} | "
                     f"failures: {len(res.all_failures)}")
        for page_no, r in res.all_failures:
            tag = "WARN" if r.severity.value == "warn" else "FAIL"
            star = " *(placeholder)" if r.placeholder else ""
            lines.append(f"    p{page_no} [{tag}] {r.rule}: {r.detail}{star}")
        if res.unidentified_pages:
            preview = ", ".join(str(n) for n in res.unidentified_pages[:12])
            more = "" if len(res.unidentified_pages) <= 12 else " ..."
            lines.append(f"    unidentified pages: {preview}{more}")
    return "\n".join(lines)
