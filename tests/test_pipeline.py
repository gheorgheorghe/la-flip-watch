"""Unit tests for LA Flip Watch v2 renderer, hard filters, SQLite dedupe, and Helium->Neon scorer."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from render import build_site, render_html
from scraper.config import estimate_net_profit, passes_hard_filters
from scraper.models import RawListing
from scraper.pipeline import merge_verdicts_into_deals
from scraper.scorer import TieredDealScorer
from scraper.sources.craigslist import parse_craigslist_html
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


def test_parse_craigslist_html():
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
    items = parse_craigslist_html(sample, vertical="gear_furniture")
    assert len(items) == 1
    assert items[0].title == "Moog Sub Phatty"
    assert items[0].ask == 400.0
    assert items[0].location == "North Hollywood"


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
    out = build_site(out_path=tmp_path / "index.html")
    content = out.read_text(encoding="utf-8")
    assert "Moog Sub Phatty Analog Synth" in content
    assert "Charizard ex SIR #199" in content
    assert "Copy seller message" in content
