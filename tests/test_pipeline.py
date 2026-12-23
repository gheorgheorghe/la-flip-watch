"""Unit tests for LA Flip Watch v2 scrapers, renderer, filters, dedupe, and Helium->Neon scorer."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from approval_queue import enqueue_deal, get_draft, mark_status, update_draft_text
from portfolio import parse_item_and_amount, record_buy, record_sell, summarize_portfolio
from render import build_site
from scraper.config import estimate_net_profit, passes_hard_filters
from scraper.models import RawListing
from scraper.scorer import TieredDealScorer
from scraper.sources.craigslist import parse_craigslist_detail_html, parse_craigslist_html
from scraper.sources.ebay_cards import (
    compute_comp_stats,
    parse_ebay_browse_json,
    parse_ebay_search_html,
    parse_sold_prices_from_html,
)
from scraper.sources.estatesales import parse_estatesales_html
from scraper.sources.facebook_marketplace import parse_fb_card_text
from scraper.sources.offerup import parse_offerup_html
from scraper.sources.reverb import parse_reverb_json
from scraper.storage import ListingStore


def test_hard_filters_rules():
    assert passes_hard_filters("Moog Sub Phatty Synth", 400)[0] is True
    assert passes_hard_filters("Expensive Leica M11", 5500) == (False, "over_budget")
    assert passes_hard_filters("WTB Herman Miller Aeron", 200) == (False, "banned_keyword")
    assert passes_hard_filters("Sony a7 III for parts broken", 300) == (False, "banned_keyword")
    assert passes_hard_filters("Used Nike Dunk Low size 10", 120) == (False, "used_shoes_excluded")
    assert passes_hard_filters("Deadstock Nike Dunk Low BNIB size 10", 120)[0] is True


def test_estimate_net_profit():
    net, margin = estimate_net_profit(ask=400, est_resale=775, shipping=45)
    assert net == 227.31
    assert margin == 56.8


def test_parse_craigslist_search_and_detail_html():
    sample = """
    <ul>
      <li class="cl-static-search-result">
        <a href="https://losangeles.craigslist.org/sfv/msg/d/moog/123.html">
          <div class="title">Moog Sub Phatty</div>
          <div class="price">$400</div>
          <div class="location">North Hollywood</div>
        </a>
      </li>
    </ul>
    """
    items = parse_craigslist_html(sample, vertical="gear_furniture", subarea="sfv")
    assert len(items) == 1
    assert items[0].source == "Craigslist LA (SFV)"

    detail = """
    <html><head><meta property="og:image" content="https://images.craigslist.org/pic.jpg"></head>
    <body><section id="postingbody"><div class="print-information">QR</div>Studio kept, works great.</section></body></html>
    """
    desc, img = parse_craigslist_detail_html(detail)
    assert desc == "Studio kept, works great."
    assert img == "https://images.craigslist.org/pic.jpg"


def test_parse_offerup_next_data():
    sample = """
    <html><script id="__NEXT_DATA__" type="application/json">
    {"props":{"pageProps":{"feed":[{"listingId":"998877","title":"Fujifilm X100VI","price":"950","locationName":"La Canada","image":{"url":"https://img.offerup.com/1.jpg"}}]}}}
    </script></html>
    """
    items = parse_offerup_html(sample, vertical="gear_furniture")
    assert len(items) == 1
    assert items[0].listing_id == "ou-998877"
    assert items[0].ask == 950.0


def test_parse_ebay_cards_and_comps():
    sample = """
    <ul>
      <li class="s-item"><div class="s-item__title">Shop on eBay</div><span class="s-item__price">$20</span></li>
      <li class="s-item">
        <a class="s-item__link" href="https://www.ebay.com/itm/123456?hash=abc">
          <div class="s-item__title">Charizard ex SIR 199/165 Pokemon 151 NM</div>
        </a>
        <span class="s-item__price">$265.00</span>
      </li>
    </ul>
    """
    items = parse_ebay_search_html(sample, sub_vertical="pokemon")
    assert len(items) == 1
    assert items[0].vertical == "trading_cards:pokemon"
    assert items[0].ask == 265.0

    prices = parse_sold_prices_from_html(sample)
    stats = compute_comp_stats("Charizard ex 199", prices + [280.0, 295.0, 300.0])
    assert stats is not None
    assert stats.median_usd == 287.5

    browse_payload = {
        "itemSummaries": [
            {
                "itemId": "v1|12345|0",
                "title": "Pikachu Grey Felt Hat 085 PSA 10",
                "price": {"value": "650.00", "currency": "USD"},
                "itemWebUrl": "https://www.ebay.com/itm/12345?foo=bar",
                "condition": "Graded",
                "image": {"imageUrl": "https://i.ebayimg.com/1.jpg"},
                "itemLocation": {"country": "US"},
            }
        ]
    }
    browse_items = parse_ebay_browse_json(browse_payload, sub_vertical="pokemon")
    assert len(browse_items) == 1
    assert browse_items[0].source == "eBay Browse API"
    assert browse_items[0].ask == 650.0


def test_parse_fb_marketplace_card():
    item = parse_fb_card_text(
        "$400\nMoog Sub Phatty Analog Synth\nBurbank, CA",
        href="/marketplace/item/123456789/?ref=search",
        vertical="gear_furniture",
    )
    assert item is not None
    assert item.ask == 400.0
    assert item.title == "Moog Sub Phatty Analog Synth"
    assert item.location == "Burbank, CA"
    assert item.url == "https://www.facebook.com/marketplace/item/123456789/"


def test_sqlite_dedupe(tmp_path: Path):
    store = ListingStore(db_path=tmp_path / "test.db")
    item = RawListing("cl-1", "gear", "Craigslist LA", "Moog", 400, "NoHo", "https://example.com/1")
    assert len(store.filter_unseen([item])) == 1
    store.mark_seen(item, "actionable")
    assert len(store.filter_unseen([item])) == 0


def test_tiered_helium_to_neon_scoring():
    client = MagicMock()
    client.interactions.create.side_effect = [
        SimpleNamespace(
            output_text='{"brand_model":"Moog Sub Phatty","category":"Audio","est_resale_usd":780,"scam_risk":"low","is_used_shoes":false,"pass_to_neon":true,"reason":"Strong spread"}'
        ),
        SimpleNamespace(
            output_text='{"decision":"actionable","title":"Moog Sub Phatty","badge":"Top pick","badge_style":"pick","sold_comps":"$775 median","condition":"Clean","safety":"Test in person","risk_label":"","draft_message":"Hey, still available?"}'
        ),
    ]
    scorer = TieredDealScorer(client=client, max_workers=2)
    item = RawListing("cl-2", "gear_furniture", "Craigslist LA", "Moog Sub Phatty", 400, "NoHo", "https://example.com/2")
    triage = scorer.triage_one(item)
    assert triage.pass_to_neon is True
    verdict = scorer.analyze_with_neon(item, triage)
    assert verdict.decision == "actionable"
    assert verdict.est_net > 200
    assert verdict.draft_message == "Hey, still available?"


def test_render_html_from_deals_json(tmp_path: Path):
    out = build_site(out_path=tmp_path / "index.html", portfolio_path=tmp_path / "p.json")
    content = out.read_text(encoding="utf-8")
    assert "Moog Sub Phatty Analog Synth" in content
    assert "Charizard ex SIR #199" in content
    assert "Copy seller message" in content
    assert "Flip portfolio &amp; ROI" in content


def test_neon_multimodal_photo_payload():
    client = MagicMock()
    client.interactions.create.return_value = SimpleNamespace(
        output_text='{"decision":"actionable","title":"Charizard ex 199","badge":"Clean Raw","badge_style":"green","sold_comps":"$1150 PSA 10","condition":"50/50 centering, crisp corners","safety":"Verify texture","risk_label":"","draft_message":"Still available?"}'
    )
    scorer = TieredDealScorer(client=client, inspect_photos=True)
    item = RawListing("c1", "trading_cards", "OfferUp LA", "Charizard ex 199", 260, "LA", "https://example.com")
    triage = scorer._build_triage(
        item,
        {"brand_model": "Charizard ex 199", "category": "Cards", "est_resale_usd": 600, "scam_risk": "low", "is_used_shoes": False, "pass_to_neon": True, "reason": "Clean raw"},
    )
    verdict = scorer.analyze_with_neon(item, triage, photo_override=("AAAA", "image/jpeg"))
    assert verdict.extra["photo_inspected"] is True
    sent = client.interactions.create.call_args.kwargs["input"]
    assert isinstance(sent, list) and sent[1]["type"] == "image"


def test_parse_reverb_and_estatesales():
    rev = parse_reverb_json(
        {
            "listings": [
                {
                    "id": "555",
                    "title": "Moog Sub Phatty",
                    "price": {"amount": "450.00"},
                    "_links": {"web": {"href": "https://reverb.com/item/555"}},
                    "condition": {"display_name": "Very Good"},
                    "shop": {"name": "LA Synths"},
                    "photos": [{"_links": {"large_crop": {"href": "https://img.reverb.com/1.jpg"}}}],
                }
            ]
        }
    )
    assert len(rev) == 1 and rev[0].source == "Reverb" and rev[0].ask == 450.0

    es_html = '<a href="/CA/Los-Angeles/90027/4299999">Mid-Century Modern Estate Sale with Leica Cameras & Vintage Vinyl</a>'
    sales = parse_estatesales_html(es_html)
    assert len(sales) == 1 and "leica" in sales[0].description.lower()


def test_portfolio_buy_sell_and_summary(tmp_path: Path):
    p = tmp_path / "portfolio.json"
    assert parse_item_and_amount(["400", "Moog", "Sub", "Phatty"]) == ("Moog Sub Phatty", 400.0, None)
    assert parse_item_and_amount(["Moog", "760", "0"]) == ("Moog", 760.0, 0.0)

    b = record_buy("Moog Sub Phatty", 400.0, "Gheorghe", path=p)
    assert b["status"] == "holding"
    s = record_sell("Moog", 760.0, fees=0.0, seller="Gheorghe", path=p)
    assert s["net_profit"] == 360.0 and s["roi_pct"] == 90.0
    stats = summarize_portfolio([s])
    assert stats["realized_profit"] == 360.0 and stats["sold_count"] == 1


def test_sqlite_price_drop_and_approval_queue(tmp_path: Path):
    store = ListingStore(db_path=tmp_path / "drops.db")
    item = RawListing("cl-drop", "gear", "Craigslist LA", "Aeron Size B", 350, "LA", "https://example.com/aeron")
    store.mark_seen(item, "pass_helium")

    # Same price -> filtered out
    cands, drops = store.filter_unseen_or_price_drop([item])
    assert cands == [] and drops == {}

    # Dropped from $350 -> $220 (-37%) -> re-admitted as price drop!
    dropped = RawListing("cl-drop", "gear", "Craigslist LA", "Aeron Size B", 220, "LA", "https://example.com/aeron")
    cands, drops = store.filter_unseen_or_price_drop([dropped])
    assert len(cands) == 1 and "cl-drop" in drops
    assert "PRICE DROP" in cands[0].description

    # Approval queue round-trip
    qpath = tmp_path / "queue.json"
    enqueue_deal("cl-drop", "Aeron Size B", "Craigslist LA", "LA", 220, 140, "https://example.com/aeron", "Hi $200 cash?", True, path=qpath)
    assert get_draft("cl-drop", path=qpath)["status"] == "pending"
    update_draft_text("cl-drop", "Hi, can pick up today for $210 cash?", path=qpath)
    assert get_draft("cl-drop", path=qpath)["draft_message"] == "Hi, can pick up today for $210 cash?"
    mark_status("cl-drop", "approved_manual", by="Gheorghe", path=qpath)
    assert get_draft("cl-drop", path=qpath)["status"] == "approved_manual"


