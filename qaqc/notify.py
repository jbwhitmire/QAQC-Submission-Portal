"""Compose and send ONE consolidated failure-digest email per batch run.

Design: a single email details every failure across all submittals in the run
(not one email per failure).  SMTP settings and recipients come from environment
variables -- credentials are never stored in code or committed:

    QAQC_SMTP_HOST      e.g. smtp.office365.com / smtp.gmail.com
    QAQC_SMTP_PORT      587 (STARTTLS, default) or 465 (SSL)
    QAQC_SMTP_USER      login / sending mailbox
    QAQC_SMTP_PASS      app password or SMTP secret  (set in your env, not here)
    QAQC_EMAIL_FROM     From: address (defaults to QAQC_SMTP_USER)
    QAQC_EMAIL_TO       comma-separated recipient list

`build_failure_email()` is pure (no I/O) so it can be previewed/tested offline;
`send_email()` does the SMTP work; `write_preview()` dumps the composed message
to an .html file so you can eyeball it without sending.
"""
from __future__ import annotations

import html
import os
import smtplib
import ssl
from dataclasses import dataclass, field
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Optional

from .models import SubmittalResult


# --------------------------------------------------------------------------- #
#  SMTP configuration (from environment)                                       #
# --------------------------------------------------------------------------- #
def _clean_host_port(raw_host, port: int) -> tuple[Optional[str], int]:
    """Normalize a pasted SMTP host so common mistakes don't cause DNS failures:
    strip whitespace/quotes, drop a scheme (https://), and split an accidental
    host:port back into host + port.  'smtp.gmail.com:587' -> ('smtp.gmail.com', 587).
    """
    h = (raw_host or "").strip().strip('"').strip("'").strip()
    if not h:
        return None, port
    if "://" in h:                      # someone pasted https://smtp...
        h = h.split("://", 1)[1]
    h = h.strip("/")
    if ":" in h:                        # host:port baked into the host field
        base, _, tail = h.rpartition(":")
        if tail.isdigit():
            h, port = base, int(tail)
    return h.strip() or None, port


@dataclass
class EmailConfig:
    host: Optional[str] = None
    port: int = 587
    user: Optional[str] = None
    password: Optional[str] = None
    sender: Optional[str] = None
    recipients: list[str] = field(default_factory=list)

    @classmethod
    def from_env(cls) -> "EmailConfig":
        to = os.environ.get("QAQC_EMAIL_TO", "")
        recipients = [r.strip() for r in to.split(",") if r.strip()]
        user = (os.environ.get("QAQC_SMTP_USER") or "").strip() or None
        try:
            port = int((os.environ.get("QAQC_SMTP_PORT") or "587").strip())
        except ValueError:
            port = 587
        host, port = _clean_host_port(os.environ.get("QAQC_SMTP_HOST"), port)
        return cls(
            host=host,
            port=port,
            user=user,
            password=os.environ.get("QAQC_SMTP_PASS"),
            sender=(os.environ.get("QAQC_EMAIL_FROM") or "").strip() or user,
            recipients=recipients,
        )

    def missing(self) -> list[str]:
        need = {"QAQC_SMTP_HOST": self.host, "QAQC_SMTP_USER": self.user,
                "QAQC_SMTP_PASS": self.password, "QAQC_EMAIL_TO": self.recipients}
        return [k for k, v in need.items() if not v]

    def is_complete(self) -> bool:
        return not self.missing()

    def transport_missing(self) -> list[str]:
        """What's missing to SEND (ignores recipients — those come from the
        saved list / send-time picker now, not necessarily QAQC_EMAIL_TO)."""
        need = {"QAQC_SMTP_HOST": self.host, "QAQC_SMTP_USER": self.user,
                "QAQC_SMTP_PASS": self.password}
        return [k for k, v in need.items() if not v]

    def transport_ready(self) -> bool:
        return not self.transport_missing()


# --------------------------------------------------------------------------- #
#  Email composition (pure)                                                    #
# --------------------------------------------------------------------------- #
def _stamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _counts(results: list[SubmittalResult]) -> tuple[int, int, int, int]:
    total_fail = sum(len(r.all_failures) for r in results)
    files_failed = sum(1 for r in results if r.all_failures)
    files_passed = len(results) - files_failed
    unident = sum(len(r.unidentified_pages) for r in results)
    return total_fail, files_failed, files_passed, unident


def build_subject(results: list[SubmittalResult]) -> str:
    total_fail, files_failed, _, _ = _counts(results)
    if total_fail == 0:
        return f"QAQC Validation - all clear ({len(results)} submittal(s)) - {_stamp()}"
    return (f"QAQC Validation - {total_fail} failure(s) in {files_failed} of "
            f"{len(results)} submittal(s) - {_stamp()}")


def build_text_body(results: list[SubmittalResult]) -> str:
    total_fail, files_failed, files_passed, unident = _counts(results)
    L: list[str] = []
    L.append(f"QAQC Validation Report - {_stamp()}")
    L.append(f"{total_fail} failure(s) across {files_failed} submittal(s); "
             f"{files_passed} passed; {unident} page(s) unidentified.")
    L.append("")
    L.append("SUMMARY")
    for r in results:
        n = len(r.all_failures)
        status = "FAIL" if n else "PASS"
        extra = []
        if r.unidentified_pages:
            extra.append(f"{len(r.unidentified_pages)} page(s) no definition")
        tail = f"  ({', '.join(extra)})" if extra else ""
        L.append(f"  [{status}] {r.file_name} - {n} failure(s){tail}")
    L.append("")

    if total_fail:
        L.append("FAILURES")
        for r in results:
            if not r.all_failures:
                continue
            L.append(f"  {r.file_name}")
            for page_no, rr in r.all_failures:
                page = next(p for p in r.pages if p.page_number == page_no)
                sev = rr.severity.value.upper()
                ph = "  *placeholder criteria" if rr.placeholder else ""
                val = f" [value: {rr.value_found}]" if rr.value_found else ""
                L.append(f"    p{page_no} [{sev}] {rr.rule} "
                         f"({page.test_name or '?'}){val}")
                L.append(f"         {rr.detail}{ph}")
        L.append("")

    gaps = [(r.file_name, r.unidentified_pages) for r in results if r.unidentified_pages]
    if gaps:
        L.append("COVERAGE GAPS (pages with no matching definition)")
        for name, pages in gaps:
            preview = ", ".join(f"p{n}" for n in pages[:15])
            more = "" if len(pages) <= 15 else f" (+{len(pages) - 15} more)"
            L.append(f"  {name}: {preview}{more}")
        L.append("")

    L.append("-- QAQC Form Validator (automated). Full detail in the attached/linked "
             "Excel report.")
    return "\n".join(L)


def build_html_body(results: list[SubmittalResult]) -> str:
    total_fail, files_failed, files_passed, unident = _counts(results)
    rows: list[str] = []
    for r in results:
        for page_no, rr in r.all_failures:
            page = next(p for p in r.pages if p.page_number == page_no)
            cls = "warn" if rr.severity.value == "warn" else "fail"
            ph = " <span class='ph'>placeholder</span>" if rr.placeholder else ""
            rows.append(
                f"<tr class='{cls}'><td>{html.escape(r.file_name)}</td>"
                f"<td>{page_no}</td><td>{html.escape(page.test_name or '')}</td>"
                f"<td>{html.escape(rr.rule)}</td><td>{rr.severity.value}</td>"
                f"<td>{html.escape(rr.value_found or '')}</td>"
                f"<td>{html.escape(rr.detail)}{ph}</td></tr>"
            )
    fail_table = ("\n".join(rows) if rows
                  else "<tr><td colspan='7'>No failures.</td></tr>")

    summ = []
    for r in results:
        n = len(r.all_failures)
        badge = ("<b style='color:#b00'>FAIL</b>" if n
                 else "<b style='color:#0a0'>PASS</b>")
        gap = (f" · {len(r.unidentified_pages)} page(s) no definition"
               if r.unidentified_pages else "")
        summ.append(f"<li>{badge} {html.escape(r.file_name)} - {n} failure(s){gap}</li>")

    return f"""<!doctype html><meta charset="utf-8">
<div style="font:14px system-ui,Segoe UI,sans-serif;color:#1a1a1a;max-width:900px">
 <h2 style="margin:0 0 4px">QAQC Validation Report</h2>
 <div style="color:#555">{_stamp()} - <b>{total_fail}</b> failure(s) across
   <b>{files_failed}</b> submittal(s); {files_passed} passed; {unident} page(s) unidentified.</div>
 <ul style="line-height:1.6">{''.join(summ)}</ul>
 <table style="border-collapse:collapse;width:100%;margin-top:8px">
  <thead><tr>
   <th style="{_TH}">Submittal</th><th style="{_TH}">Page</th>
   <th style="{_TH}">Test Type</th><th style="{_TH}">Rule</th>
   <th style="{_TH}">Severity</th><th style="{_TH}">Value</th><th style="{_TH}">Detail</th>
  </tr></thead>
  <tbody>{fail_table}</tbody>
 </table>
 <style>
  td{{border:1px solid #ccc;padding:6px 8px;vertical-align:top}}
  tr.fail td{{background:#fbe4dc}} tr.warn td{{background:#fff5da}}
  .ph{{color:#8a6d00;font-style:italic;margin-left:6px}}
 </style>
 <p style="color:#777;margin-top:12px">Automated - full detail in the Excel report.</p>
</div>"""


_TH = "border:1px solid #ccc;padding:6px 8px;background:#1F3864;color:#fff;text-align:left"


def build_failure_email(results: list[SubmittalResult]) -> tuple[str, str, str]:
    """Return (subject, text_body, html_body) for the batch digest."""
    return build_subject(results), build_text_body(results), build_html_body(results)


# --------------------------------------------------------------------------- #
#  Send / preview                                                              #
# --------------------------------------------------------------------------- #
def write_preview(path, subject: str, text_body: str, html_body: str):
    from pathlib import Path
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"<!-- SUBJECT: {html.escape(subject)} -->\n{html_body}", encoding="utf-8")
    p.with_suffix(".txt").write_text(f"SUBJECT: {subject}\n\n{text_body}", encoding="utf-8")
    return p


def send_email(cfg: EmailConfig, subject: str, text_body: str, html_body: str,
               recipients: Optional[list[str]] = None) -> None:
    if not cfg.transport_ready():
        raise RuntimeError("SMTP config incomplete; missing env vars: "
                           + ", ".join(cfg.transport_missing()))
    to = recipients if recipients is not None else cfg.recipients
    if not to:
        raise RuntimeError("No recipients to send to.")
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = cfg.sender or cfg.user
    msg["To"] = ", ".join(to)
    msg.attach(MIMEText(text_body, "plain", "utf-8"))
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    if cfg.port == 465:
        ctx = ssl.create_default_context()
        with smtplib.SMTP_SSL(cfg.host, cfg.port, context=ctx) as s:
            s.login(cfg.user, cfg.password)
            s.sendmail(cfg.sender or cfg.user, to, msg.as_string())
    else:
        with smtplib.SMTP(cfg.host, cfg.port) as s:
            s.starttls(context=ssl.create_default_context())
            s.login(cfg.user, cfg.password)
            s.sendmail(cfg.sender or cfg.user, to, msg.as_string())
