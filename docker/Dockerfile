# Linux tools for running this repo's scripts on Windows. The Python packages are not in here: scripts/setup.sh
# installs them into the yt-review-venv volume.
FROM python:3.12-slim-bookworm
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl git poppler-data poppler-utils tzdata \
 && rm -rf /var/lib/apt/lists/*
CMD ["sleep", "infinity"]
