#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

uv run python render.py

FILES=(deals.json index.html)
if [[ -f portfolio.json ]]; then
  FILES+=(portfolio.json)
fi

if git diff --quiet -- "${FILES[@]}" && [[ -z "$(git ls-files --others --exclude-standard "${FILES[@]}")" ]]; then
  echo "No changes to deals.json, portfolio.json, or index.html; nothing to publish."
  exit 0
fi

MSG="${1:-Update LA Flip Watch report ($(date '+%Y-%m-%d %H:%M'))}"
git add "${FILES[@]}"
git commit -m "$MSG"
git push origin main

echo "Published -> https://gheorgheorghe.github.io/la-flip-watch/"
