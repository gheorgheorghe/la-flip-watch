"""Render mobile-first index.html from deals.json."""

from __future__ import annotations

import html
import json
from pathlib import Path

from portfolio import PORTFOLIO_PATH, load_portfolio, summarize_portfolio

BASE_DIR = Path(__file__).resolve().parent
DEALS_PATH = BASE_DIR / "deals.json"
INDEX_PATH = BASE_DIR / "index.html"


def esc(val: object) -> str:
    return html.escape(str(val or ""), quote=True)


def badge_html(label: str, style: str) -> str:
    if not label:
        return ""
    cls = f"badge-{style}" if style in {"pick", "green", "warn", "gold"} else "badge-pick"
    return f'<span class="badge {cls}">{esc(label)}</span>'


def render_deal_card(deal: dict) -> str:
    ask = deal.get("ask", 0)
    est_net = deal.get("est_net", 0)
    margin = deal.get("margin_pct", 0)
    risk = deal.get("risk_label", "")
    risk_span = f' · <span class="risk">{esc(risk)}</span>' if risk else ""
    loc = f" · {esc(deal['location'])}" if deal.get("location") else ""
    url = deal.get("url", "")
    draft = deal.get("draft_message", "")

    kv_rows = []
    for label, key in [
        ("Category", "category"),
        ("Sold comps", "sold_comps"),
        ("Est. net", "net_breakdown"),
        ("Condition", "condition"),
        ("Safety", "safety"),
    ]:
        if deal.get(key):
            kv_rows.append(f"<dt>{label}</dt><dd>{esc(deal[key])}</dd>")

    actions = []
    if draft:
        actions.append(
            f'<button class="btn btn-primary copy-msg" data-msg="{esc(draft)}">Copy seller message</button>'
        )
        actions.append('<button class="btn toggle-draft">Preview draft</button>')
    if url:
        actions.append(
            f'<a class="btn" href="{esc(url)}" target="_blank" rel="noopener">View listing ↗</a>'
        )

    draft_block = f'<div class="draft-box">{esc(draft)}</div>' if draft else ""

    return f"""    <article class="card">
      <div class="card-head">
        <div class="card-title">{esc(deal.get("title"))}</div>
        {badge_html(deal.get("badge", ""), deal.get("badge_style", ""))}
      </div>
      <div class="price-line">${ask:,} · <span class="profit">Est. ${est_net:,} net · {margin}% margin</span>{risk_span}</div>
      <div class="source-line">{esc(deal.get("source"))}{loc}</div>
      <dl class="kv">
        {"".join(kv_rows)}
      </dl>
      <div class="actions">
        {"".join(actions)}
      </div>
      {draft_block}
    </article>"""


def render_watchlist_row(item: dict) -> str:
    right = ""
    if item.get("draft_message"):
        right = f'<button class="mini-copy copy-msg" data-msg="{esc(item["draft_message"])}">Copy offer</button>'
    elif item.get("badge"):
        right = badge_html(item["badge"], item.get("badge_style", ""))

    return f"""      <div class="list-row">
        <div class="row-main">
          <div class="row-title">{esc(item.get("title"))}</div>
          <div class="row-meta">{esc(item.get("meta"))}</div>
          <div class="row-src">{esc(item.get("source"))}</div>
        </div>
        {right}
      </div>"""


def render_card_benchmark(card: dict) -> str:
    tiers_html = []
    for tier in card.get("tiers", []):
        style = ' style="color:var(--mint)"' if tier.get("highlight") else ""
        tiers_html.append(
            f'<div class="tier-box"><div class="tier-lbl">{esc(tier.get("label"))}</div>'
            f'<div class="tier-val"{style}>{esc(tier.get("value"))}</div></div>'
        )
    return f"""    <article class="card">
      <div class="card-head">
        <div class="card-title">{esc(card.get("title"))}</div>
        {badge_html(card.get("badge", ""), card.get("badge_style", ""))}
      </div>
      <div class="source-line">{esc(card.get("notes"))}</div>
      <div class="card-grid">
        {"".join(tiers_html)}
      </div>
    </article>"""


def render_source_row(src: dict) -> str:
    return f"""      <div class="list-row">
        <div class="row-main">
          <div class="row-title">{esc(src.get("name"))}</div>
          <div class="row-meta">{esc(src.get("meta"))}</div>
        </div>
        {badge_html(src.get("status", ""), src.get("style", ""))}
      </div>"""


def render_run_row(run: dict) -> str:
    return f"""      <div class="list-row">
        <div class="row-main">
          <div class="row-title">{esc(run.get("summary"))}</div>
          <div class="row-meta">{esc(run.get("detail"))}</div>
          <div class="row-src">{esc(run.get("timestamp"))}</div>
        </div>
      </div>"""


def render_portfolio_section(entries: list[dict]) -> str:
    stats = summarize_portfolio(entries)
    if not entries:
        rows = (
            '<div class="list-row"><div class="row-main">'
            '<div class="row-title">No flips logged yet</div>'
            '<div class="row-meta">Use /bought 400 Moog Sub Phatty and /sold 760 Moog Sub Phatty in Resell Endgame to track real ROI.</div>'
            "</div></div>"
        )
    else:
        parts = []
        for e in entries:
            is_sold = e.get("status") == "sold"
            if is_sold:
                net = float(e.get("net_profit", 0) or 0)
                roi = float(e.get("roi_pct", 0) or 0)
                sign = "+" if net >= 0 else ""
                meta = f"Bought ${e['cost']:,.0f} → Sold ${e['sold_price']:,.0f} (fees ${e['fees']:,.0f}) · {sign}${net:,.0f} ({roi:+.1f}%)"
                badge = badge_html(f"Sold {sign}${net:,.0f}", "green" if net >= 0 else "warn")
                src = f"{e.get('buyer', '')} · {e.get('bought_at', '')} → {e.get('sold_at', '')}"
            else:
                meta = f"Bought ${e['cost']:,.0f} · Holding"
                badge = badge_html("Holding", "gold")
                src = f"{e.get('buyer', '')} · {e.get('bought_at', '')}"
            parts.append(
                f'      <div class="list-row"><div class="row-main">'
                f'<div class="row-title">{esc(e.get("item"))}</div>'
                f'<div class="row-meta">{esc(meta)}</div>'
                f'<div class="row-src">{esc(src)}</div>'
                f"</div>{badge}</div>"
            )
        rows = "\n".join(parts)

    profit_color = "var(--mint)" if stats["realized_profit"] >= 0 else "var(--coral)"
    return f"""    <div class="kpis" style="margin-bottom:14px">
      <div class="kpi"><div class="kpi-val" style="color:{profit_color}">${stats["realized_profit"]:,.0f}</div><div class="kpi-lbl">Realized profit</div></div>
      <div class="kpi"><div class="kpi-val">{stats["avg_roi_pct"]:+.1f}%</div><div class="kpi-lbl">Avg ROI</div></div>
      <div class="kpi"><div class="kpi-val">${stats["open_capital"]:,.0f}</div><div class="kpi-lbl">Open inventory ({stats["open_count"]})</div></div>
      <div class="kpi"><div class="kpi-val">{stats["sold_count"]}</div><div class="kpi-lbl">Closed flips</div></div>
    </div>
    <div class="list-card">
{rows}
    </div>"""


def format_scanned(n: int) -> str:
    return f"{n / 1000:.1f}k" if n >= 1000 else str(n)


def render_html(data: dict, portfolio_entries: list[dict] | None = None) -> str:
    meta = data.get("meta", {})
    deals = data.get("actionable_deals", [])
    watchlist = data.get("watchlist", [])
    cards = data.get("trading_cards", [])
    sources = data.get("sources", [])
    run_log = data.get("run_log", [])

    deals_html = "\n".join(render_deal_card(d) for d in deals) or '<div class="card">No actionable deals yet.</div>'
    watchlist_html = "\n".join(render_watchlist_row(w) for w in watchlist)
    cards_html = "\n".join(render_card_benchmark(c) for c in cards)
    sources_html = "\n".join(render_source_row(s) for s in sources)
    runs_html = "\n".join(render_run_row(r) for r in run_log)
    portfolio_html = render_portfolio_section(portfolio_entries or [])

    budget = int(meta.get("budget_max", 1000))
    scanned = format_scanned(int(meta.get("listings_scanned", 0)))

    return f"""<!doctype html>
<html lang="en" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(meta.get("title", "LA Flip Watch"))} — Deal Log &amp; Card Benchmarks</title>
<style>
  :root {{
    --bg: #0D0E10;
    --surface: #15171A;
    --surface-alt: #1C1F24;
    --border: #272B31;
    --border-strong: #363C45;
    --ink: #ECEEF2;
    --ink-2: #BEC4CE;
    --muted: #8F97A3;
    --blue: #4DA3FF;
    --mint: #2EC492;
    --gold: #E8B339;
    --coral: #F06A50;
    --btn-bg: #ECEEF2;
    --btn-ink: #0D0E10;
    --shadow: 0 2px 10px rgba(0, 0, 0, 0.35);
  }}
  [data-theme="light"] {{
    --bg: #F5F6F8;
    --surface: #FFFFFF;
    --surface-alt: #F0F2F5;
    --border: #E2E5EA;
    --border-strong: #CFD5DE;
    --ink: #111317;
    --ink-2: #3A404B;
    --muted: #68707E;
    --blue: #1D6FE2;
    --mint: #128A62;
    --gold: #B0790B;
    --coral: #D4462C;
    --btn-bg: #111317;
    --btn-ink: #FFFFFF;
    --shadow: 0 2px 12px rgba(17, 19, 23, 0.06);
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    background: var(--bg);
    color: var(--ink);
    line-height: 1.5;
    -webkit-font-smoothing: antialiased;
  }}
  .wrap {{ max-width: 760px; margin: 0 auto; padding: 20px 16px 64px; }}
  header {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; margin-bottom: 18px; }}
  h1 {{ font-size: 1.65rem; font-weight: 700; letter-spacing: -0.02em; line-height: 1.2; }}
  .subtitle {{ color: var(--muted); font-size: 0.88rem; margin-top: 4px; }}
  .theme-btn {{
    border: 1px solid var(--border-strong); background: var(--surface); color: var(--ink);
    padding: 7px 12px; border-radius: 999px; font-size: 0.82rem; font-weight: 600;
    cursor: pointer; white-space: nowrap;
  }}
  .theme-btn:hover {{ border-color: var(--blue); }}
  .kpis {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-bottom: 20px; }}
  @media (max-width: 540px) {{ .kpis {{ grid-template-columns: repeat(2, 1fr); }} }}
  .kpi {{ background: var(--surface); border: 1px solid var(--border); border-radius: 14px; padding: 13px 14px; box-shadow: var(--shadow); }}
  .kpi-val {{ font-size: 1.35rem; font-weight: 700; letter-spacing: -0.02em; }}
  .kpi-lbl {{ font-size: 0.78rem; color: var(--muted); margin-top: 2px; }}
  .tabs {{ display: flex; gap: 8px; overflow-x: auto; padding-bottom: 6px; margin-bottom: 18px; -webkit-overflow-scrolling: touch; }}
  .tab {{
    border: 1px solid var(--border); background: var(--surface); color: var(--ink-2);
    padding: 8px 14px; border-radius: 999px; font-size: 0.84rem; font-weight: 600;
    cursor: pointer; white-space: nowrap;
  }}
  .tab.active {{ background: var(--btn-bg); color: var(--btn-ink); border-color: var(--btn-bg); }}
  section {{ margin-bottom: 26px; }}
  section.hidden {{ display: none; }}
  .sec-title {{ font-size: 1.08rem; font-weight: 700; margin-bottom: 12px; display: flex; align-items: center; gap: 8px; }}
  .count-pill {{
    font-size: 0.75rem; font-weight: 600; color: var(--muted); background: var(--surface-alt);
    border: 1px solid var(--border); padding: 2px 8px; border-radius: 999px;
  }}
  .card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 16px; padding: 16px; margin-bottom: 12px; box-shadow: var(--shadow); }}
  .card-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; margin-bottom: 6px; }}
  .card-title {{ font-size: 1.02rem; font-weight: 700; line-height: 1.3; }}
  .badge {{ font-size: 0.72rem; font-weight: 700; padding: 3px 9px; border-radius: 999px; white-space: nowrap; }}
  .badge-pick {{ background: rgba(77, 163, 255, 0.16); color: var(--blue); }}
  .badge-green {{ background: rgba(46, 196, 146, 0.16); color: var(--mint); }}
  .badge-warn {{ background: rgba(240, 106, 80, 0.16); color: var(--coral); }}
  .badge-gold {{ background: rgba(232, 179, 57, 0.16); color: var(--gold); }}
  .price-line {{ font-size: 0.92rem; font-weight: 600; margin-bottom: 4px; }}
  .price-line .profit {{ color: var(--mint); }}
  .price-line .risk {{ color: var(--coral); }}
  .source-line {{ font-size: 0.8rem; color: var(--muted); margin-bottom: 12px; }}
  .kv {{ display: grid; grid-template-columns: 105px 1fr; gap: 6px 12px; font-size: 0.86rem; border-top: 1px solid var(--border); padding-top: 10px; }}
  .kv dt {{ color: var(--muted); font-weight: 500; }}
  .kv dd {{ color: var(--ink-2); }}
  .actions {{ display: flex; gap: 8px; margin-top: 14px; flex-wrap: wrap; }}
  .btn {{
    flex: 1; min-width: 140px; border: 1px solid var(--border-strong); border-radius: 10px;
    padding: 10px 14px; font-size: 0.85rem; font-weight: 600; cursor: pointer;
    text-align: center; text-decoration: none; background: var(--surface-alt); color: var(--ink);
  }}
  .btn-primary {{ background: var(--btn-bg); color: var(--btn-ink); border-color: var(--btn-bg); }}
  .draft-box {{
    display: none; margin-top: 10px; background: var(--surface-alt); border: 1px solid var(--border);
    border-radius: 10px; padding: 10px 12px; font-size: 0.84rem; color: var(--ink-2);
  }}
  .draft-box.open {{ display: block; }}
  .list-card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 16px; overflow: hidden; box-shadow: var(--shadow); margin-bottom: 12px; }}
  .list-row {{ padding: 13px 16px; border-bottom: 1px solid var(--border); display: flex; justify-content: space-between; align-items: center; gap: 12px; }}
  .list-row:last-child {{ border-bottom: none; }}
  .row-main {{ min-width: 0; }}
  .row-title {{ font-size: 0.93rem; font-weight: 650; }}
  .row-meta {{ font-size: 0.83rem; color: var(--ink-2); margin-top: 2px; }}
  .row-src {{ font-size: 0.77rem; color: var(--muted); margin-top: 2px; }}
  .mini-copy {{
    border: 1px solid var(--border-strong); background: var(--surface-alt); color: var(--ink);
    border-radius: 8px; padding: 6px 10px; font-size: 0.76rem; font-weight: 600; cursor: pointer; white-space: nowrap;
  }}
  .card-grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-top: 10px; }}
  @media (max-width: 540px) {{ .card-grid {{ grid-template-columns: 1fr; }} }}
  .tier-box {{ background: var(--surface-alt); border: 1px solid var(--border); border-radius: 10px; padding: 9px 11px; }}
  .tier-lbl {{ font-size: 0.72rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }}
  .tier-val {{ font-size: 0.94rem; font-weight: 700; margin-top: 2px; }}
  .note-box {{ background: var(--surface-alt); border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px; font-size: 0.84rem; color: var(--ink-2); margin-top: 12px; }}
  .note-box strong {{ color: var(--ink); }}
  footer {{ margin-top: 28px; text-align: center; font-size: 0.78rem; color: var(--muted); }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>{esc(meta.get("title", "LA Flip Watch"))}</h1>
      <div class="subtitle">{esc(meta.get("subtitle", ""))}</div>
    </div>
    <button class="theme-btn" id="themeToggle" type="button">Light mode</button>
  </header>

  <div class="kpis">
    <div class="kpi"><div class="kpi-val" style="color:var(--mint)">{len(deals)}</div><div class="kpi-lbl">Actionable deals</div></div>
    <div class="kpi"><div class="kpi-val">{len(watchlist)}</div><div class="kpi-lbl">Watchlist picks</div></div>
    <div class="kpi"><div class="kpi-val">${budget:,}</div><div class="kpi-lbl">Max per item</div></div>
    <div class="kpi"><div class="kpi-val">{scanned}</div><div class="kpi-lbl">Listings scanned</div></div>
  </div>

  <nav class="tabs" role="tablist">
    <button class="tab active" data-filter="all">All</button>
    <button class="tab" data-filter="deals">Actionable Deals</button>
    <button class="tab" data-filter="watchlist">Watchlist</button>
    <button class="tab" data-filter="cards">Trading Cards</button>
    <button class="tab" data-filter="portfolio">Portfolio &amp; ROI</button>
    <button class="tab" data-filter="ops">Rules &amp; Run Log</button>
  </nav>

  <section data-section="deals">
    <h2 class="sec-title">Actionable deals <span class="count-pill">{len(deals)}</span></h2>
{deals_html}
  </section>

  <section data-section="watchlist">
    <h2 class="sec-title">Negotiate &amp; watchlist <span class="count-pill">{len(watchlist)}</span></h2>
    <div class="list-card">
{watchlist_html}
    </div>
  </section>

  <section data-section="cards">
    <h2 class="sec-title">Trading card benchmarks (Erick) <span class="count-pill">{len(cards)} plays</span></h2>
{cards_html}
    <div class="note-box">
      <strong>Two core card plays under $1,000:</strong> (1) Snipe mispriced slabs 25–35%+ below 90-day eBay sold comps, or (2) buy crisp raw cards where a PSA 10 pays 2.5×–3×+ raw + grading fees so a PSA 9 protects your downside.
    </div>
  </section>

  <section data-section="portfolio">
    <h2 class="sec-title">Flip portfolio &amp; ROI</h2>
{portfolio_html}
  </section>

  <section data-section="ops">
    <h2 class="sec-title">Sources &amp; run log</h2>
    <div class="list-card">
{sources_html}
    </div>
    <h2 class="sec-title" style="margin-top:18px">Recent runs</h2>
    <div class="list-card">
{runs_html}
    </div>
  </section>

  <footer>
    LA Flip Watch · Auto-rendered from deals.json on GitHub Pages · Verify items in person before buying.
  </footer>
</div>

<script>
  const root = document.documentElement;
  const themeBtn = document.getElementById('themeToggle');
  function applyTheme(t) {{
    root.setAttribute('data-theme', t);
    themeBtn.textContent = t === 'dark' ? 'Light mode' : 'Dark mode';
    localStorage.setItem('lafw-theme', t);
  }}
  applyTheme(localStorage.getItem('lafw-theme') || 'dark');
  themeBtn.addEventListener('click', () => applyTheme(root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark'));

  const tabs = document.querySelectorAll('.tab');
  const sections = document.querySelectorAll('section[data-section]');
  tabs.forEach(tab => tab.addEventListener('click', () => {{
    tabs.forEach(t => t.classList.remove('active'));
    tab.classList.add('active');
    const f = tab.dataset.filter;
    sections.forEach(s => s.classList.toggle('hidden', f !== 'all' && s.dataset.section !== f));
  }}));

  document.querySelectorAll('.copy-msg').forEach(btn => btn.addEventListener('click', async () => {{
    const orig = btn.textContent;
    try {{ await navigator.clipboard.writeText(btn.dataset.msg); btn.textContent = 'Copied!'; }}
    catch {{ btn.textContent = 'Select draft'; }}
    setTimeout(() => {{ btn.textContent = orig; }}, 1600);
  }}));

  document.querySelectorAll('.toggle-draft').forEach(btn => btn.addEventListener('click', () => {{
    const box = btn.closest('.card').querySelector('.draft-box');
    box.classList.toggle('open');
    btn.textContent = box.classList.contains('open') ? 'Hide draft' : 'Preview draft';
  }}));
</script>
</body>
</html>
"""


def build_site(
    deals_path: Path = DEALS_PATH,
    out_path: Path = INDEX_PATH,
    portfolio_path: Path = PORTFOLIO_PATH,
) -> Path:
    data = json.loads(deals_path.read_text(encoding="utf-8"))
    portfolio_entries = load_portfolio(portfolio_path)
    out_path.write_text(render_html(data, portfolio_entries=portfolio_entries), encoding="utf-8")
    return out_path


if __name__ == "__main__":
    out = build_site()
    print(f"Rendered {out}")
