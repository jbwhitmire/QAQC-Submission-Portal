"""Tiny durable JSON state store for app-managed settings (e.g. the saved
email-recipient list).

Backend is chosen at runtime:
  - if QAQC_STATE_BUCKET is set  -> Google Cloud Storage object `qaqc-state.json`
    (durable across Cloud Run redeploys/instances; the "shared server list").
  - otherwise                    -> a local JSON file (dev/tests; QAQC_STATE_FILE
    overrides the path).

The state is one small JSON object. Concurrent edits are rare (a shared-password
tool), so a per-instance lock + last-write-wins is sufficient.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from pathlib import Path

_LOCK = threading.Lock()
_OBJECT = "qaqc-state.json"

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _bucket() -> str | None:
    b = (os.environ.get("QAQC_STATE_BUCKET") or "").strip()
    if b.startswith("gs://"):
        b = b[5:]
    b = b.strip("/").split("/")[0]
    return b or None


def _local_path() -> Path:
    p = os.environ.get("QAQC_STATE_FILE")
    return Path(p) if p else Path(tempfile.gettempdir()) / "qaqc-state.json"


def _load_gcs(bucket: str) -> dict:
    from google.cloud import storage  # lazy: only when a bucket is configured
    blob = storage.Client().bucket(bucket).blob(_OBJECT)
    if not blob.exists():
        return {}
    try:
        return json.loads(blob.download_as_text() or "{}")
    except Exception:
        return {}


def _save_gcs(bucket: str, data: dict) -> None:
    from google.cloud import storage
    blob = storage.Client().bucket(bucket).blob(_OBJECT)
    blob.upload_from_string(json.dumps(data, indent=2),
                            content_type="application/json")


def load_state() -> dict:
    b = _bucket()
    if b:
        return _load_gcs(b)
    p = _local_path()
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8") or "{}")
        except Exception:
            return {}
    return {}


def save_state(data: dict) -> None:
    b = _bucket()
    if b:
        _save_gcs(b, data)
        return
    p = _local_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2), encoding="utf-8")


# --- recipients ------------------------------------------------------------ #
def clean_emails(emails) -> list[str]:
    """Validate, trim, and de-dupe (case-insensitive) a list of addresses."""
    out: list[str] = []
    seen: set[str] = set()
    for e in emails or []:
        e = (e or "").strip()
        if e and EMAIL_RE.match(e) and e.lower() not in seen:
            seen.add(e.lower())
            out.append(e)
    return out


def get_recipients() -> list[str]:
    r = load_state().get("recipients")
    return r if isinstance(r, list) else []


def set_recipients(emails) -> list[str]:
    clean = clean_emails(emails)
    with _LOCK:
        st = load_state()
        st["recipients"] = clean
        save_state(st)
    return clean
