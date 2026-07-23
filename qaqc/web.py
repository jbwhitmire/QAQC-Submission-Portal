"""Local web dashboard for the QAQC Form Validator.

Start it with `python -m qaqc serve` (binds to 127.0.0.1 by default -- local
tool, not exposed on the network).  The page lets you drop PDFs or point at a
folder on this machine, see a live pass/fail table, download the Excel report,
and send the consolidated failure-digest email.

The engine is unchanged: this module only adds an HTTP layer + JSON serialization
on top of validate_pdf / report / notify.
"""
from __future__ import annotations

import hmac
import os
import tempfile
import uuid
from pathlib import Path

from flask import (Flask, abort, jsonify, redirect, request, send_file,
                   session, url_for)

from .definitions import load_definitions
from .models import SubmittalResult
from .notify import EmailConfig, build_failure_email, send_email
from .report import write_excel
from .validate import validate_pdf

UI_HTML = (Path(__file__).resolve().parent / "ui.html")

# Cloud Run sets K_SERVICE; used to fail-closed if auth is misconfigured in cloud.
ON_CLOUD = bool(os.environ.get("K_SERVICE"))
_PUBLIC_PATHS = {"/login", "/logout", "/healthz"}

_LOGIN_HTML = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>QAQC Form Validator — Sign in</title>
<style>
 body{{margin:0;font:15px system-ui,Segoe UI,sans-serif;background:#1F3864;color:#1a2230;
      display:flex;min-height:100vh;align-items:center;justify-content:center}}
 .box{{background:#fff;border-radius:12px;padding:28px 30px;width:320px;
      box-shadow:0 12px 40px rgba(0,0,0,.25)}}
 h1{{font-size:18px;margin:0 0 4px;color:#1F3864}} p{{color:#5a6675;margin:0 0 18px;font-size:13px}}
 label{{font-size:13px;font-weight:600;display:block;margin-bottom:6px}}
 input{{width:100%;padding:10px 12px;border:1px solid #d9dee6;border-radius:8px;font:inherit}}
 button{{width:100%;margin-top:14px;padding:11px;border:0;border-radius:8px;background:#1F3864;
        color:#fff;font-weight:600;font-size:15px;cursor:pointer}}
 .err{{color:#b42318;font-size:13px;margin-top:12px;min-height:16px}}
</style></head><body>
<form class="box" method="post" action="/login">
 <h1>QAQC Form Validator</h1>
 <p>Enter the access password to continue.</p>
 <label for="pw">Password</label>
 <input id="pw" name="password" type="password" autofocus autocomplete="current-password">
 <input type="hidden" name="next" value="{next}">
 <button type="submit">Sign in</button>
 <div class="err">{error}</div>
</form></body></html>"""

# in-process store of recent batches: id -> {"results": [...], "xlsx": Path}
_BATCHES: dict[str, dict] = {}
_REPORTS_DIR = Path(tempfile.gettempdir()) / "qaqc_web_reports"


# --------------------------------------------------------------------------- #
#  Serialization                                                               #
# --------------------------------------------------------------------------- #
def _submittal_json(res: SubmittalResult) -> dict:
    failures = []
    for page_no, rr in res.all_failures:
        page = next(p for p in res.pages if p.page_number == page_no)
        failures.append({
            "page": page_no,
            "test_name": page.test_name or "",
            "rule": rr.rule,
            "severity": rr.severity.value,
            "value_found": rr.value_found or "",
            "detail": rr.detail,
            "placeholder": rr.placeholder,
        })
    identified = [
        {"page": p.page_number, "test_name": p.test_name}
        for p in res.pages if p.identified
    ]
    return {
        "file_name": res.file_name,
        "page_count": res.page_count,
        "identified": identified,
        "identified_count": len(identified),
        "unidentified_pages": res.unidentified_pages,
        "failures": failures,
        "failure_count": len(failures),
        "passed": res.passed,
    }


def _batch_json(batch_id: str, results: list[SubmittalResult]) -> dict:
    total_failures = sum(len(r.all_failures) for r in results)
    return {
        "batch_id": batch_id,
        "submittals": [_submittal_json(r) for r in results],
        "total_failures": total_failures,
        "files_failed": sum(1 for r in results if r.all_failures),
        "files_passed": sum(1 for r in results if not r.all_failures),
        "unidentified_total": sum(len(r.unidentified_pages) for r in results),
        "xlsx_url": f"/download/{batch_id}.xlsx",
    }


def _store_err(exc: Exception) -> str:
    return (f"Recipient store error: {exc}. If hosted, check QAQC_STATE_BUCKET is "
            "set and the service account has Storage Object Admin on that bucket "
            "(see DEPLOY-gcp.md).")


def _run_batch(pdf_paths: list[Path]) -> tuple[str, list[SubmittalResult]]:
    defs = load_definitions()
    results = [validate_pdf(p, defs) for p in pdf_paths]
    batch_id = uuid.uuid4().hex[:12]
    _REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    xlsx = _REPORTS_DIR / f"{batch_id}.xlsx"
    write_excel(results, xlsx)
    _BATCHES[batch_id] = {"results": results, "xlsx": xlsx}
    return batch_id, results


# --------------------------------------------------------------------------- #
#  App                                                                         #
# --------------------------------------------------------------------------- #
def create_app(allow_local_path: bool | None = None) -> Flask:
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 200 * 1024 * 1024  # 200 MB batch cap
    app.secret_key = os.environ.get("QAQC_SECRET_KEY") or os.urandom(32)

    app_password = os.environ.get("QAQC_APP_PASSWORD")
    # /api/validate-path reads the SERVER's filesystem -> only for local use.
    if allow_local_path is None:
        allow_local_path = os.environ.get("QAQC_ALLOW_LOCAL_PATH", "").lower() in ("1", "true", "yes")

    def _authed() -> bool:
        return session.get("auth") is True

    @app.before_request
    def _guard():
        p = request.path
        if p in _PUBLIC_PATHS or p.startswith("/static/"):
            return None
        if not app_password:
            # Fail CLOSED in the cloud if no password is configured; allow open
            # access only for genuine local dev (no K_SERVICE).
            if ON_CLOUD:
                return ("Auth not configured: set QAQC_APP_PASSWORD "
                        "(see DEPLOY-gcp.md).", 500)
            return None
        if _authed():
            return None
        if p.startswith("/api/") or p.startswith("/download/"):
            return jsonify({"error": "Not authenticated."}), 401
        return redirect(url_for("login", next=p))

    @app.get("/login")
    def login():
        if not app_password or _authed():
            return redirect("/")
        nxt = request.args.get("next", "/")
        return _LOGIN_HTML.format(next=nxt, error="")

    @app.post("/login")
    def login_post():
        pw = request.form.get("password", "")
        nxt = request.form.get("next") or "/"
        if app_password and hmac.compare_digest(pw, app_password):
            session["auth"] = True
            session.permanent = True
            return redirect(nxt if nxt.startswith("/") else "/")
        return _LOGIN_HTML.format(next=nxt, error="Incorrect password."), 401

    @app.get("/logout")
    def logout():
        session.clear()
        return redirect("/login")

    @app.get("/healthz")
    def healthz():
        return jsonify({"ok": True})

    @app.get("/")
    def index():
        return UI_HTML.read_text(encoding="utf-8")

    @app.get("/api/definitions")
    def api_definitions():
        defs = load_definitions()
        return jsonify([
            {"id": d.id, "display_name": d.display_name,
             "standard": d.standard, "fields": len(d.fields), "rules": len(d.rules)}
            for d in defs
        ])

    @app.get("/api/email/status")
    def api_email_status():
        cfg = EmailConfig.from_env()
        return jsonify({"configured": cfg.transport_ready(),
                        "missing": cfg.transport_missing()})

    @app.get("/api/recipients")
    def api_get_recipients():
        from .store import get_recipients, set_recipients
        try:
            saved = get_recipients()
            # one-time seed from QAQC_EMAIL_TO so the existing recipient carries over
            if not saved:
                env_default = EmailConfig.from_env().recipients
                if env_default:
                    saved = set_recipients(env_default)
            return jsonify({"recipients": saved})
        except Exception as exc:
            return jsonify({"error": _store_err(exc), "recipients": []}), 502

    @app.put("/api/recipients")
    def api_put_recipients():
        from .store import EMAIL_RE, set_recipients
        data = request.get_json(silent=True) or {}
        incoming = data.get("recipients") or []
        rejected = [e for e in incoming
                    if (e or "").strip() and not EMAIL_RE.match((e or "").strip())]
        try:
            saved = set_recipients(incoming)
        except Exception as exc:
            return jsonify({"error": _store_err(exc)}), 502
        return jsonify({"recipients": saved, "rejected": rejected})

    @app.post("/api/validate")
    def api_validate():
        """Validate uploaded PDF files (multipart 'files')."""
        files = request.files.getlist("files")
        pdfs = [f for f in files if f.filename.lower().endswith(".pdf")]
        if not pdfs:
            return jsonify({"error": "No PDF files uploaded."}), 400
        upload_dir = _REPORTS_DIR / ("upload_" + uuid.uuid4().hex[:8])
        upload_dir.mkdir(parents=True, exist_ok=True)
        paths = []
        for f in pdfs:
            dest = upload_dir / Path(f.filename).name
            f.save(str(dest))
            paths.append(dest)
        batch_id, results = _run_batch(sorted(paths))
        return jsonify(_batch_json(batch_id, results))

    @app.get("/api/capabilities")
    def api_capabilities():
        return jsonify({"local_path": allow_local_path,
                        "auth": bool(app_password)})

    @app.post("/api/validate-path")
    def api_validate_path():
        """Validate a folder or file path that exists on THIS machine."""
        if not allow_local_path:
            return jsonify({"error": "Local-path validation is disabled on this "
                            "server. Upload the PDFs instead."}), 403
        data = request.get_json(silent=True) or {}
        raw = (data.get("path") or "").strip().strip('"')
        if not raw:
            return jsonify({"error": "No path provided."}), 400
        target = Path(raw)
        if not target.exists():
            return jsonify({"error": f"Path not found: {raw}"}), 400
        pdfs = sorted(target.glob("*.pdf")) if target.is_dir() else [target]
        pdfs = [p for p in pdfs if p.suffix.lower() == ".pdf"]
        if not pdfs:
            return jsonify({"error": "No PDF files found at that path."}), 400
        batch_id, results = _run_batch(pdfs)
        return jsonify(_batch_json(batch_id, results))

    @app.get("/download/<batch_id>.xlsx")
    def download_xlsx(batch_id: str):
        batch = _BATCHES.get(batch_id)
        if not batch:
            abort(404)
        return send_file(batch["xlsx"], as_attachment=True,
                         download_name="qaqc_report.xlsx")

    @app.post("/api/email/<batch_id>")
    def api_email(batch_id: str):
        from .store import clean_emails, get_recipients
        batch = _BATCHES.get(batch_id)
        if not batch:
            return jsonify({"error": "Unknown batch (re-run validation)."}), 404
        cfg = EmailConfig.from_env()
        if not cfg.transport_ready():
            return jsonify({"error": "Email sending not configured. Missing: "
                            + ", ".join(cfg.transport_missing())}), 400
        # recipients: the send-time picker selection, else the saved list
        data = request.get_json(silent=True) or {}
        chosen = clean_emails(data.get("recipients")) if data.get("recipients") is not None \
            else get_recipients()
        if not chosen:
            return jsonify({"error": "No recipients selected. Add or pick at least "
                            "one recipient."}), 400
        subject, text_body, html_body = build_failure_email(batch["results"])
        try:
            send_email(cfg, subject, text_body, html_body, recipients=chosen)
        except Exception as exc:
            msg = str(exc)
            hint = ""
            low = msg.lower()
            if "name or service not known" in low or "-2" in msg or "getaddrinfo" in low:
                hint = " — can't resolve the mail server; check QAQC_SMTP_HOST (should be just 'smtp.gmail.com')."
            elif "authentication" in low or "username and password" in low or "5.7.8" in msg:
                hint = " — Gmail rejected the login; use a 16-char App Password (not your account password) in QAQC_SMTP_PASS."
            return jsonify({"error": f"Send failed: {msg}{hint}"}), 502
        return jsonify({"sent": True, "recipients": chosen, "subject": subject})

    return app


def serve(host: str = "127.0.0.1", port: int = 8000, debug: bool = False) -> None:
    # Local run: enable the convenience local-path endpoint by default.
    app = create_app(allow_local_path=True)
    port = int(os.environ.get("PORT", port))
    print(f"QAQC Form Validator — dashboard at http://{host}:{port}")
    app.run(host=host, port=port, debug=debug)
