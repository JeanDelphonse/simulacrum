# SimiSI Run Videos render worker. Chromium (Playwright) + ffmpeg.
# Build:  docker build -t simisi-run-video-worker worker/
FROM mcr.microsoft.com/playwright/python:v1.58.0-noble

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg fonts-inter fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /worker
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY render_worker.py music.py ./

# Runs until the queue is empty, then exits (a scheduled job, not a server).
CMD ["python", "render_worker.py"]
