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

1. Build and push the image (from the repo root):
   ```
   gcloud builds submit worker --tag REGION-docker.pkg.dev/PROJECT/simisi/run-video-worker
   ```
2. Store the token: `gcloud secrets create run-video-worker-token --data-file=-` (paste the token, then Ctrl+D).
3. Create the job (2 vCPU, 2 GiB, one task, 30 minute timeout):
   ```
   gcloud run jobs create simisi-run-video-worker \
     --image REGION-docker.pkg.dev/PROJECT/simisi/run-video-worker \
     --region REGION --cpu 2 --memory 2Gi --task-timeout 30m --max-retries 0 \
     --set-env-vars SIMISI_BASE_URL=https://simisi.io \
     --set-secrets RUN_VIDEO_WORKER_TOKEN=run-video-worker-token:latest
   ```
4. Run it every 5 minutes with Cloud Scheduler (`gcloud scheduler jobs create http ...` targeting the job's
   `:run` endpoint), or start it by hand: `gcloud run jobs execute simisi-run-video-worker --region REGION`.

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
