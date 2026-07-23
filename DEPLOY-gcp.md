# Deploying to Google Cloud Run

The QAQC Form Validator ships as a container and runs on **Cloud Run** — HTTPS out
of the box, scales to zero when idle. Access is gated by a **shared password**
(app login). This guide is copy-paste; replace the `CAPS` placeholders.

> You run these commands (they need your Google account + your GCP project). I
> can't deploy on your behalf — deployment authenticates as you and is billed to
> your project. Nothing here creates accounts or asks me for your password.

---

## 0. One-time prerequisites

- A **Google Cloud project** with **billing enabled**.
- The **gcloud CLI** installed and signed in:
  ```powershell
  gcloud auth login
  gcloud config set project YOUR_PROJECT_ID
  ```
  (No gcloud? Install: https://cloud.google.com/sdk/docs/install )
- Enable the APIs this uses (Cloud Run, Cloud Build, Artifact Registry, Secret Manager):
  ```powershell
  gcloud services enable run.googleapis.com cloudbuild.googleapis.com `
      artifactregistry.googleapis.com secretmanager.googleapis.com
  ```

Set two shell variables you'll reuse (PowerShell):
```powershell
$PROJECT = "YOUR_PROJECT_ID"
$REGION  = "us-central1"          # pick a region near you
```

---

## 1. Create the secrets

Never bake these into the image or env-vars-in-the-clear. Store them in
**Secret Manager**; Cloud Run mounts them as env vars at runtime.

```powershell
# The access password users type at the login screen:
"CHOOSE-A-STRONG-PASSWORD" | gcloud secrets create qaqc-app-password --data-file=-

# A random key that signs the login session cookie (any long random string):
python -c "import secrets; print(secrets.token_urlsafe(48))" | `
    gcloud secrets create qaqc-secret-key --data-file=-

# SMTP password for the failure-digest email (skip if you won't send email yet):
"YOUR-SMTP-APP-PASSWORD" | gcloud secrets create qaqc-smtp-pass --data-file=-
```
To rotate any secret later: `... | gcloud secrets versions add qaqc-app-password --data-file=-`.

---

## 2. Deploy

`--source .` hands the folder to Cloud Build, which builds the `Dockerfile` and
deploys the result — no local Docker needed.

```powershell
gcloud run deploy qaqc-validator `
  --source . `
  --region $REGION `
  --allow-unauthenticated `
  --memory 1Gi --cpu 1 --timeout 300 --max-instances 3 `
  --set-secrets "QAQC_APP_PASSWORD=qaqc-app-password:latest,QAQC_SECRET_KEY=qaqc-secret-key:latest,QAQC_SMTP_PASS=qaqc-smtp-pass:latest" `
  --set-env-vars "QAQC_SMTP_HOST=smtp.office365.com,QAQC_SMTP_PORT=587,QAQC_SMTP_USER=qaqc@yourco.com,QAQC_EMAIL_FROM=qaqc@yourco.com,QAQC_EMAIL_TO=you@yourco.com"
```

Notes on the flags:
- **`--allow-unauthenticated`** means Cloud Run's *own* IAM gate is open — that's
  intentional here because YOUR app enforces the password login. (If you ever
  switch to Google-account access instead, drop this flag and add IAP.)
- Omit the `QAQC_SMTP_*` env vars and the `qaqc-smtp-pass` secret if you're not
  sending email yet — the app just shows "email not configured."
- The app **fails closed**: if `QAQC_APP_PASSWORD` is ever missing on Cloud Run,
  every page returns 500 instead of serving unprotected.

When it finishes, gcloud prints the **Service URL** (e.g.
`https://qaqc-validator-abc123-uc.a.run.app`). Open it → login screen → password.

---

## 3. Update after code changes

Re-run the same `gcloud run deploy ... --source .`. To change only configuration:
```powershell
gcloud run services update qaqc-validator --region $REGION `
  --update-env-vars "QAQC_EMAIL_TO=newlist@yourco.com"
```

---

## 4. Adding new test definitions

Definitions are baked into the image (`definitions/*.yaml`). Add/edit a YAML, then
re-deploy (step 3). If you'd rather update rules **without** redeploying, tell me
and I'll switch definition-loading to a Cloud Storage bucket the app reads at
startup.

---

## Known limits / next steps

- **Request size:** Cloud Run caps a single request at **32 MB**. A very large
  batch upload can exceed that — validate in smaller groups, or (durable fix) add
  a "upload straight to Cloud Storage" step. Individual PDFs here are well under
  the cap; this only bites huge multi-file drops.
- **Reports are ephemeral:** the Excel file lives in the instance's memory/tmp and
  is meant to be downloaded right after validation. If an instance recycles between
  validating and downloading (rare, interactive use), just re-run. Durable fix:
  store reports in a Cloud Storage bucket — a small add when you want it.
- **Automated intake (Phase 4):** the natural GCP pattern is PDFs landing in a
  Cloud Storage bucket → an Eventarc trigger validates them → digest email. That
  replaces the manual upload for a fully hands-off pipeline. Separate build.
- **Cost:** scales to zero, so idle cost is ~nothing; you pay per request/CPU-second
  while in use. A low-traffic QC tool typically runs within the free tier.
