# Deploying to Cloud Run via the Google Cloud Console

This mirrors how DocMan and the receipt tracker are set up: the code lives in a
**GitHub repo**, and **Cloud Run "Deploy from repository"** rebuilds it from the
`Dockerfile` automatically on every push. All point-and-click in the Console —
no local `gcloud` needed. Access is gated by a **shared password** login.

---

## Step 1 — Get the project on GitHub  ✅ DONE

The project is pushed to **`jbwhitmire/QAQC-Submission-Portal`** (branch `main`).
Future updates: commit in this folder and `git push` — Cloud Run redeploys
automatically once Step 3 is wired up.

---

## Step 2 — Create the secrets (Secret Manager, in the Console)

Console ▸ **Security ▸ Secret Manager ▸ + Create secret**. Create these
(name → value), one per secret:

| Secret name | Value |
|---|---|
| `qaqc-app-password` | the password users type at the login screen (pick a strong one) |
| `qaqc-secret-key` | any long random string (signs the login cookie) |
| `qaqc-smtp-pass` | your SMTP app-password *(skip if not sending email yet)* |

Leave the other options default; click **Create secret** for each.

---

## Step 3 — Create the Cloud Run service from the repo

Console ▸ **Cloud Run ▸ + Deploy container ▸ Service**.

1. Choose **“Continuously deploy from a repository (source or function)”** →
   **Set up with Cloud Build**.
2. **Repository provider:** GitHub → authenticate if asked → pick
   **`jbwhitmire/QAQC-Submission-Portal`**. (If the repo isn't listed, click
   *Manage connected repositories* / install the Google Cloud Build GitHub app on
   it — the same one-time authorization your other apps used.)
3. **Branch:** `^main$`.  **Build type:** **Dockerfile** (path `/Dockerfile`).
   Save.
4. **Service name:** `qaqc-validator`.  **Region:** pick one near you
   (e.g. `us-central1`).
5. **Authentication:** **Allow unauthenticated invocations** — the *app's own*
   password login is the gate, so Cloud Run's IAM gate stays open. (Without this,
   nobody could reach the login page.)

---

## Step 4 — Configure the service (same screen, expand “Container(s)…”)

**Container ▸ Settings**
- **Memory:** 1 GiB · **CPU:** 1 · **Request timeout:** 300 s.
- **Port:** leave 8080 (the Dockerfile/app already use `$PORT`).

**Container ▸ Variables & Secrets**
- **Environment variables** (Add variable) — only if sending email:
  `QAQC_SMTP_HOST=smtp.office365.com`, `QAQC_SMTP_PORT=587`,
  `QAQC_SMTP_USER=qaqc@yourco.com`, `QAQC_EMAIL_FROM=qaqc@yourco.com`,
  `QAQC_EMAIL_TO=you@yourco.com`
- **Secrets exposed as environment variables** (Reference a secret):
  - `QAQC_APP_PASSWORD` → secret `qaqc-app-password`, version `latest`
  - `QAQC_SECRET_KEY` → secret `qaqc-secret-key`, version `latest`
  - `QAQC_SMTP_PASS` → secret `qaqc-smtp-pass`, version `latest` *(if emailing)*

Click **Create**. Cloud Build builds the image from the Dockerfile and deploys it
(first build ~2–4 min). When it's green, the service page shows the **URL**
(`https://qaqc-validator-…-uc.a.run.app`) → open it → login screen → password.

> Safety net: if `QAQC_APP_PASSWORD` is ever missing, the app serves **500 on
> every page** instead of running unprotected. So if you see 500s, the secret
> isn't wired — recheck Step 4.

---

## Saved recipient list — one-time Cloud Storage bucket

The in-app "saved recipients" list needs a durable place to live (Cloud Run has no
persistent disk). Point it at a small Cloud Storage bucket — one-time setup:

1. **Create a bucket** — Console ▸ **Cloud Storage ▸ Buckets ▸ + Create**.
   - **Name:** globally-unique, e.g. `qaqc-validator-state-<something>`.
   - **Region:** same region as the service. Uniform access. Standard class. **Create**.
2. **Grant the service account access to it** — open the bucket ▸ **Permissions** ▸
   **Grant access**:
   - **Principal:** `486506476843-compute@developer.gserviceaccount.com`
   - **Role:** **Storage Object Admin** (`roles/storage.objectAdmin`) → **Save**.
3. **Tell the app the bucket name** — Cloud Run ▸ `qaqc-validator` ▸ **Edit & Deploy
   New Revision** ▸ **Variables & Secrets** ▸ add env var
   **`QAQC_STATE_BUCKET`** = your bucket name → **Deploy**.

That's it — add/remove recipients in the app's ✉ dialog and they persist for
everyone. Without `QAQC_STATE_BUCKET`, the list still works but only in the local
container instance (lost on redeploy) — so set the bucket for the shared list.

## Updating it later

Just **push to `main`** — Cloud Build redeploys automatically (same as your other
apps). Add or edit a test definition (`definitions/*.yaml`), commit, push, done.
To change config only (env var / secret / memory): Cloud Run ▸ the service ▸
**Edit & deploy new revision**.

---

## Known limits / next steps

- **Request size:** Cloud Run caps one request at **32 MB**. Very large multi-file
  uploads should be split; individual PDFs here are well under it.
- **Reports are ephemeral:** the Excel is meant to be downloaded right after
  validating. Durable fix (when you want it): store reports in a Cloud Storage
  bucket — a small add.
- **Automated intake (Phase 4):** PDFs landing in a Cloud Storage bucket → an
  Eventarc trigger validates them → digest email. Fully hands-off; separate build.
- **Cost:** scales to zero — near-zero when idle; a low-traffic QC tool typically
  stays in the free tier.
