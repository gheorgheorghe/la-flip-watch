# LA Flip Watch v2

Deterministic LA resell scraper, tiered **Gemini Helium → Gemini 4 Neon** deal-scoring pipeline, and mobile-first GitHub Pages report generator.

- **Live report:** https://gheorgheorghe.github.io/la-flip-watch/
- **Data source:** `deals.json` → rendered into `index.html` via `render.py`

## Quick commands

```bash
# Re-render index.html from deals.json and publish to GitHub Pages
./publish.sh

# Dry-run Craigslist LA deterministic ingest + hard filters (0 LLM tokens)
uv run python -m scraper.pipeline --dry-run --max-per-query 5

# Full live scan (Craigslist LA -> parallel Helium triage -> Neon analyst -> deals.json -> GitHub Pages)
uv run python -m scraper.pipeline --max-per-query 10 --publish

# Run unit tests
uv run pytest -v
```
