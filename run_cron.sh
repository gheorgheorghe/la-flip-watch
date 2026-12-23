#!/usr/bin/env bash
set -euo pipefail

export PATH="/home/gheorghe/.local/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
REPO="/home/gheorghe/.gemini/antigravity/scratch/la-flip-watch"
mkdir -p "$REPO/logs"

exec 9>"$REPO/logs/cron.lock"
if ! flock -n 9; then
  echo "$(date '+%Y-%m-%d %H:%M:%S') Previous scan still running; skipping." >> "$REPO/logs/cron_scan.log"
  exit 0
fi

cd "$REPO"
echo "=== $(date '+%Y-%m-%d %H:%M:%S') Starting scheduled 4h scan ===" >> "$REPO/logs/cron_scan.log"
timeout 20m uv run python -m scraper.pipeline \
  --sources craigslist,offerup,reverb,estatesales,ebay-cards,facebook \
  --max-per-query 25 \
  --max-score 250 \
  --publish \
  --notify >> "$REPO/logs/cron_scan.log" 2>&1 || echo "$(date '+%Y-%m-%d %H:%M:%S') Scan exited non-zero or timed out." >> "$REPO/logs/cron_scan.log"
echo "=== $(date '+%Y-%m-%d %H:%M:%S') Finished scheduled 4h scan ===" >> "$REPO/logs/cron_scan.log"
