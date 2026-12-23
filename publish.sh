#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

uv run python render.py

if git diff --quiet deals.json index.html; then
  echo "No changes to deals.json or index.html; nothing to publish."
  exit 0
fi

MSG="${1:-Update LA Flip Watch report ($(date '+%Y-%m-%d %H:%M'))}"
git add deals.json index.html
git commit -m "$MSG"
git push origin main

echo "Published -> https://gheorgheorghe.github.io/la-flip-watch/"
