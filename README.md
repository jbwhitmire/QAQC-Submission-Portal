# QAQC Form Validator

Validate subcontractor PDF form submittals (PowerDB / NETA electrical test
reports) against **format** rules (field present, right pattern) and **value
range** rules (engineering acceptance limits), and produce a per-batch report
of every failure.

Local-first Python tool, built with clean boundaries so it can graduate to a
shared server later. Intake is pluggable — today a **watched folder** (point
`validate` at a directory); an automated connector (Autodesk APS/Forge,
SharePoint/OneDrive sync) can fill that folder later without changing anything
downstream.

## Status

**Phase 1 proof — done and running end-to-end on two real layouts.**

- **PowerDB Generator PI test** (`GENERATORS.pdf`): identifies the real PI forms,
  excludes the Megohms chart pages, passes header/format checks, flags the PI
  reading as missing on the blank template. Its acceptance number is a
  **PLACEHOLDER** (`placeholder: true`) pending the real project-spec value.
- **Shermco Power Transformer Tests** (`Forms from Jeremy/…XFMR.pdf`, a REAL
  filled submittal): **PASS** — reads the header, the `TEST STATUS`, and the
  form's own printed limits (`Allowed TTR Error 0.5%`, `Winding Res Error 1%`),
  then range-checks the worst-case per-tap TTR % error (0.07 ≤ 0.5) and winding-
  resistance difference (0.108 ≤ 1.0). No placeholder — real criteria off the form.

Both PowerDB and Shermco are just different PowerDB *form schemas*; the engine is
unchanged between them — only the YAML differs. Multi-page tests are handled: a
header-bearing page plus its trailing header-less chart/continuation pages form
one test instance, and fields are extracted across the whole group (that's how
the page-2 TTR grid is read for a test identified on page 1).

## Setup

```powershell
# from this folder
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Hosting on Google Cloud

To run this as a hosted web app (Cloud Run, HTTPS, shared-password login) see
**`DEPLOY-gcp.md`** — copy-paste `gcloud` steps. The container (`Dockerfile`) runs
the same app under gunicorn; access is gated by `QAQC_APP_PASSWORD` (stored in
Secret Manager), and the local-folder endpoint is auto-disabled when hosted.

## Web dashboard (easiest, local)

A local browser dashboard: drop PDFs or point it at a folder, see a live pass/fail
table, download the Excel report, and send the digest email — all in the browser.

```powershell
.\.venv\Scripts\python.exe -m qaqc serve        # then open http://127.0.0.1:8000
```

Or just double-click **`Start Dashboard.bat`** (launches the server and opens your
browser). It binds to `127.0.0.1` only — local to this machine, not on the network.
`--port N` / `--host H` override the defaults. The dashboard reuses the same engine,
Excel report, and email digest as the CLI below.

## Usage (CLI)

```powershell
$py = ".\.venv\Scripts\python.exe"

# list the loaded test-page definitions
& $py -m qaqc defs

# validate a single PDF (writes qaqc_report.xlsx next to it)
& $py -m qaqc validate "C:\path\GENERATORS.pdf" --html

# validate every PDF in a folder — the "watched folder" intake interface
& $py -m qaqc validate "C:\path\inbox" --out reports\batch.xlsx --html

# same, plus ONE consolidated failure-digest email for the whole batch
& $py -m qaqc validate "C:\path\inbox" --email

# compose the digest to a file WITHOUT sending (no credentials needed)
& $py -m qaqc validate "C:\path\inbox" --email-preview reports\digest.html
```

### Email notifications (one digest per run)

A single email details **every** failure across the batch (not one per failure):
a subject with the failure count, a per-submittal summary, a failures table, and
the coverage gaps. Add `--email` to send it. By default it sends only when there
are failures — add `--email-always` to send an all-clear too.

SMTP settings come from **environment variables** (credentials never live in code
or the repo):

| Var | Meaning |
|---|---|
| `QAQC_SMTP_HOST` | e.g. `smtp.office365.com`, `smtp.gmail.com` |
| `QAQC_SMTP_PORT` | `587` (STARTTLS, default) or `465` (SSL) |
| `QAQC_SMTP_USER` | login / sending mailbox |
| `QAQC_SMTP_PASS` | app password or SMTP secret (set in your shell, not here) |
| `QAQC_EMAIL_FROM` | From address (defaults to `QAQC_SMTP_USER`) |
| `QAQC_EMAIL_TO` | comma-separated recipients |

```powershell
$env:QAQC_SMTP_HOST="smtp.office365.com"; $env:QAQC_SMTP_PORT="587"
$env:QAQC_SMTP_USER="qaqc@yourco.com"; $env:QAQC_SMTP_PASS="<app-password>"
$env:QAQC_EMAIL_TO="you@yourco.com, qc-lead@yourco.com"
& $py -m qaqc validate "C:\path\inbox" --out reports\batch.xlsx --email
```

Use `--email-preview <path>` first to eyeball the exact message offline. A mail
failure never crashes the run (it prints the error and continues).

Exit code is `0` when all identified pages pass, `1` when any fail (handy for
automation), `2` on a usage error.

### Report

Excel workbook with three sheets:
- **Failures** — one row per rule failure: submittal, page, test type, rule,
  severity, field, value found, detail, and whether the criteria was a placeholder.
- **Summary** — per-submittal pages / identified / unidentified / failures / PASS-FAIL.
- **Coverage** — every page and whether it was identified (so gaps in the
  definition library are visible). `--html` also writes a standalone HTML page.

## How it works

```
submittal.pdf
  └─ for each page:
       identify test type   (qaqc/identify.py — title whitelist + structural anchor)
       └─ extract fields    (qaqc/extract.py  — table-cell pairing, line/coord fallback)
            └─ run rules     (qaqc/rules.py    — format + range engine)
                 └─ aggregate (qaqc/report.py  — Excel / HTML / console)
```

- **Extraction is text-layer only, no OCR** — the PDFs carry a clean,
  coordinate-accurate text layer; `pdfplumber.find_tables()` pairs the fixed
  label column (x0≈38) with values directly.
- **Identification is a whitelist + anchor gate, not "first line."** Chart
  continuation pages repeat the title (and rotated axis labels like `smhogeM`
  = "Megohms" leak into the text), so a page must contain the title phrase **and**
  the structural anchors (`requires_all`, e.g. `OWNER`, `JOB #`) to match. This
  keeps chart pages from being validated as fresh test instances.

## Definitions — one YAML per test-page type

Each `definitions/*.yaml` declares identification, a field map, and rules. The
~50 equipment reports compose from a smaller library of these reusable test
pages. See `definitions/generator_polarization_index.yaml` for the worked example.

### Adding a new test page

1. **Inspect the page** to see labels/values and confirm the title line:
   ```powershell
   & $py inspect_layout.py "C:\path\SOME_REPORT.pdf" 5
   ```
2. **Copy** `definitions/generator_polarization_index.yaml` to a new file.
3. **`title_contains`** — phrase(s) unique to the page title.
   **`requires_all`** — a couple of header labels that appear ONLY on the
   primary page (excludes chart/continuation pages).
4. **`fields`** — one entry per value to pull. Methods:
   - `table_label` (default) — cell equal to `label`, take the neighbour cell.
   - `line_label` — find the label token, read words to its right on the line.
   - `coord_anchor` — crop a `bbox: [x0, top, x1, bottom]` and read it.
   - `regex` — first capture group of `regex:` over the page text (best for
     mid-line labels, e.g. `'Allowed TTR Error\s+([0-9.]+)'`).
   - `table_column` — in the table containing `table_anchor`, collect the
     column(s) whose header matches `column_header`, and `reduce:` them
     (`max`/`min`/`mean`/`first`) — e.g. worst-case per-tap TTR `% Error`.
   - `table_row` — in the table containing `table_anchor`, take the row whose
     first cell matches `row_label`, collect its numbers, and `reduce:` them.
     `reduce: spread_pct_of_min` gives `(max-min)/min*100` — for "readings within
     X% of the lowest" checks (e.g. pole balance); `reduce: min` for a row floor
     (e.g. every insulation reading `>` 100,000).
5. **`rules`** — pick from the engine:
   | type | params | example |
   |---|---|---|
   | `present` | `field` | required field filled |
   | `format` | `field`, `pattern` | date `\d{1,2}/\d{1,2}/\d{4}` |
   | `threshold` | `field`, `op`, `limit` | PI `>=` 2.0 |
   | `deviation` | `field`, `nominal`/`nominal_field`, `tolerance_pct` | TTR within 0.5% of nameplate |
   | `phase_balance` | `fields`, `tolerance_pct` | winding R spread ≤ X% |
   | `lookup_table` | `field`, `key_field`, `table` | min IR by voltage class |
   Mark stand-in criteria `placeholder: true` until the real spec value is set.
6. **Run** `& $py -m qaqc defs` then `validate` against the sample.

## Not copyrighted-content

NETA/IEEE acceptance tables are copyrighted and are **not** hard-coded from the
standards. Real limits come from your project spec / your copy of the standard,
encoded into the YAML per test.

## Next steps

1. Grow the definition library — the Coverage sheet lists what's still
   unidentified (e.g. Shermco `MV Switch`, `Distribution Switchgear`; the many
   PowerDB test pages in `TRANSFORMERS.pdf`). Each is one new YAML.
2. Confirm which acceptance limits come from the **form itself** (like the XFMR's
   printed TTR/winding limits) vs. from **project spec / NETA-IEEE** (supply
   those values to replace any `placeholder: true`, e.g. the Generator PI ≥ 2.0).
3. For blank-template PowerDB reading grids, finalize `coord_anchor`/`table_column`
   extraction against a filled sample of that specific form.
4. Optional: email-per-failure notification; automated intake connector
   (Autodesk APS/Forge or a cloud-folder sync feeding the watched folder).
