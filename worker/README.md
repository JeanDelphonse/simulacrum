# Run Videos render worker

Renders the cycle videos members ask for. It runs **off cPanel** (shared hosting can't run headless
Chromium), pulls work from the app over HTTPS, and exits when the queue is empty. It is not part of
`simulacrum_deploy.zip`.

## What it needs

| Setting | Where | Value |
|---|---|---|
| `RUN_VIDEO_WORKER_TOKEN` | cPanel app environment **and** the job's secret store | the same long random string in both |
| `SIMISI_BASE_URL` | the job's environment | `https://simisi.io` |
| `ELEVENLABS_API_KEY` | cPanel app environment only (already set) | the worker never sees it |

Generate the token once, for example `python -c "import secrets;print(secrets.token_urlsafe(48))"`.

## Google Cloud Run Jobs (recommended)

Set up for SimiSI in project `simisi-run-videos`, region `us-central1` (Dec 28, 2026). PowerShell:

```powershell
$P = "simisi-run-videos"; $R = "us-central1"
gcloud config set project $P            # billing must be linked first
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com cloudscheduler.googleapis.com
gcloud artifacts repositories create simisi --repository-format=docker --location=$R

# The token (same value as the cPanel env var), from a file kept outside the repo
gcloud secrets create run-video-worker-token --data-file=$HOME/simisi_worker_token.txt

# Newer projects give the default compute service account no roles: grant only what the build and job need
$N  = gcloud projects describe $P --format="value(projectNumber)"
$SA = "serviceAccount:$N-compute@developer.gserviceaccount.com"
foreach ($role in "roles/storage.objectViewer","roles/artifactregistry.writer","roles/logging.logWriter") {
  gcloud projects add-iam-policy-binding $P --member=$SA --role=$role --condition=None }
gcloud secrets add-iam-policy-binding run-video-worker-token --member=$SA --role=roles/secretmanager.secretAccessor

# Build (from the repo root) and create the job: 2 vCPU, 2 GiB, one task, 30 minute timeout
gcloud builds submit worker --tag "$R-docker.pkg.dev/$P/simisi/run-video-worker"
gcloud run jobs create simisi-run-video-worker --image "$R-docker.pkg.dev/$P/simisi/run-video-worker" --region $R --cpu 2 --memory 2Gi --task-timeout 30m --max-retries 0 --set-env-vars SIMISI_BASE_URL=https://simisi.io --set-secrets RUN_VIDEO_WORKER_TOKEN=run-video-worker-token:latest

# Every 5 minutes through Cloud Scheduler
gcloud iam service-accounts create rv-scheduler
gcloud run jobs add-iam-policy-binding simisi-run-video-worker --region $R --member="serviceAccount:rv-scheduler@$P.iam.gserviceaccount.com" --role=roles/run.invoker
gcloud scheduler jobs create http rv-worker-every-5min --location $R --schedule "*/5 * * * *" --http-method POST --uri "https://run.googleapis.com/v2/projects/$P/locations/$R/jobs/simisi-run-video-worker:run" --oauth-service-account-email "rv-scheduler@$P.iam.gserviceaccount.com"
```

Day to day:

- Run once by hand: `gcloud run jobs execute simisi-run-video-worker --region us-central1 --wait`
- Pause / resume the schedule: `gcloud scheduler jobs pause|resume rv-worker-every-5min --location us-central1`
- Ship a new worker version: rebuild (the `builds submit` line), then
  `gcloud run jobs update simisi-run-video-worker --region us-central1 --image us-central1-docker.pkg.dev/simisi-run-videos/simisi/run-video-worker`
- Rotate the token: `gcloud secrets versions add run-video-worker-token --data-file=...`, and put the same value in cPanel.

An empty queue costs a few seconds of container time per run.

## Run it locally

```
pip install -r worker/requirements.txt && playwright install chromium
SIMISI_BASE_URL=https://simisi.io RUN_VIDEO_WORKER_TOKEN=... python worker/render_worker.py --once
```

## What it does

`claim` → the app records any missing narration lines (ElevenLabs, cached per voice and line) →
`job` (timings, frame rate, size, music on/off) → Chromium steps `/run-videos/film/<id>` frame by frame
into H.264 → narration clips at their start times with the synthesized music ducked underneath →
upload MP4 + thumbnail. On any error it reports a short code; the app retries up to the limit set in
Admin → Run Videos and then marks the video failed.
