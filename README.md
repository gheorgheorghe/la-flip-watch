# LA Flip Watch v2

Deterministic multi-source LA resell scraper (**Craigslist LA deep**, **OfferUp LA**, **eBay Trading Cards BIN + sold comps**, **Facebook Marketplace LA**), tiered **Gemini Helium → Gemini 4 Neon** deal-scoring pipeline, and mobile-first GitHub Pages report generator.

- **Live report:** https://gheorgheorghe.github.io/la-flip-watch/

## Quick commands

```bash
# Re-render index.html from deals.json and publish to GitHub Pages
./publish.sh

# One-time Facebook Marketplace login (opens a visible Chromium window)
uv run playwright install chromium
uv run python -m scraper.sources.facebook_marketplace --login

# Dry-run deterministic ingest + hard filters (0 LLM tokens)
uv run python -m scraper.pipeline --sources craigslist,offerup,ebay-cards --dry-run --max-per-query 5

# Deep multi-source live scan + GitHub Pages publish
uv run python -m scraper.pipeline --sources craigslist,offerup,ebay-cards,facebook --deep --publish

# Run unit tests
uv run pytest -v
```
