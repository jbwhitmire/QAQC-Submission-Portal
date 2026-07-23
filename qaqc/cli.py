"""Command-line entry point for the QAQC Form Validator.

Examples
--------
  # validate one PDF, write an Excel report next to it
  python -m qaqc validate "C:\\path\\GENERATORS.pdf"

  # validate every PDF in a folder (the pluggable "watched folder" interface)
  python -m qaqc validate "C:\\path\\inbox" --out reports\\batch.xlsx --html

  # list the loaded test-page definitions
  python -m qaqc defs
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .definitions import DEFINITIONS_DIR, load_definitions
from .notify import EmailConfig, build_failure_email, send_email, write_preview
from .report import console_summary, write_excel, write_html
from .validate import validate_pdf


def _collect_pdfs(target: Path) -> list[Path]:
    if target.is_dir():
        return sorted(target.glob("*.pdf"))
    return [target]


def cmd_validate(args) -> int:
    defs = load_definitions(args.defs)
    if not defs:
        print(f"No definitions found in {args.defs or DEFINITIONS_DIR}", file=sys.stderr)
        return 2
    target = Path(args.target)
    pdfs = _collect_pdfs(target)
    if not pdfs:
        print(f"No PDFs found at {target}", file=sys.stderr)
        return 2

    results = []
    for pdf in pdfs:
        print(f"Validating {pdf.name} ...")
        results.append(validate_pdf(pdf, defs))

    print(console_summary(results))

    out = Path(args.out) if args.out else (
        (target if target.is_dir() else target.parent) / "qaqc_report.xlsx"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    write_excel(results, out)
    print(f"\nExcel report: {out}")
    if args.html:
        html_out = out.with_suffix(".html")
        write_html(results, html_out)
        print(f"HTML report:  {html_out}")

    # --- one consolidated failure-digest email for the whole batch --------- #
    _handle_email(args, results, out)

    # non-zero exit when any identified page failed -> handy for automation
    return 0 if all(r.passed for r in results) else 1


def _handle_email(args, results, out_path: Path) -> None:
    total_failures = sum(len(r.all_failures) for r in results)
    subject, text_body, html_body = build_failure_email(results)

    if args.email_preview:
        p = write_preview(args.email_preview, subject, text_body, html_body)
        print(f"Email preview: {p}  (and {p.with_suffix('.txt')})")

    if not args.email:
        return
    if total_failures == 0 and not args.email_always:
        print("No failures — digest email skipped (use --email-always to send anyway).")
        return

    cfg = EmailConfig.from_env()
    if not cfg.is_complete():
        print("Email NOT sent — missing env vars: " + ", ".join(cfg.missing())
              + "\n  (set QAQC_SMTP_HOST/PORT/USER/PASS and QAQC_EMAIL_TO; see README).")
        return
    try:
        send_email(cfg, subject, text_body, html_body)
        print(f"Digest email sent to {', '.join(cfg.recipients)} "
              f"({total_failures} failure(s)).")
    except Exception as exc:  # never crash the run over a mail failure
        print(f"Email send FAILED: {exc}")


def cmd_serve(args) -> int:
    from .web import serve
    serve(host=args.host, port=args.port, debug=args.debug)
    return 0


def cmd_defs(args) -> int:
    defs = load_definitions(args.defs)
    print(f"Loaded {len(defs)} definition(s) from {args.defs or DEFINITIONS_DIR}:")
    for d in defs:
        print(f"  - {d.id}: {d.display_name}")
        print(f"      identify: {d.title_contains}")
        print(f"      fields: {len(d.fields)} | rules: {len(d.rules)}"
              f" | standard: {d.standard or '(unset)'}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="qaqc", description="QAQC Form Validator")
    sub = p.add_subparsers(dest="command", required=True)

    v = sub.add_parser("validate", help="validate a PDF or a folder of PDFs")
    v.add_argument("target", help="path to a PDF file or a folder of PDFs")
    v.add_argument("--defs", help="definitions folder (default: ./definitions)")
    v.add_argument("--out", help="output .xlsx path")
    v.add_argument("--html", action="store_true", help="also write an HTML report")
    v.add_argument("--email", action="store_true",
                   help="send ONE consolidated failure-digest email for the batch "
                        "(SMTP settings from env vars; see README)")
    v.add_argument("--email-always", action="store_true",
                   help="with --email, send even when there are no failures")
    v.add_argument("--email-preview", metavar="PATH",
                   help="write the digest email to PATH (.html + .txt) without sending")
    v.set_defaults(func=cmd_validate)

    d = sub.add_parser("defs", help="list loaded test-page definitions")
    d.add_argument("--defs", help="definitions folder (default: ./definitions)")
    d.set_defaults(func=cmd_defs)

    s = sub.add_parser("serve", help="launch the local web dashboard")
    s.add_argument("--host", default="127.0.0.1", help="bind address (default 127.0.0.1)")
    s.add_argument("--port", type=int, default=8000, help="port (default 8000)")
    s.add_argument("--debug", action="store_true", help="Flask debug mode")
    s.set_defaults(func=cmd_serve)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
