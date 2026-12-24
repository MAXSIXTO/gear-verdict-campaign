#!/usr/bin/env python3
"""Offline check for the Gear Verdict live-pick campaign generator."""

from __future__ import annotations

import copy
import json
import os
import tempfile
from datetime import date
from pathlib import Path

import generate
import scan

HERE = Path(__file__).resolve().parent
TESTS = HERE / "tests"


def clear_secret_env() -> None:
    for key in list(os.environ):
        if any(word in key.upper() for word in ("KEY", "TOKEN", "SECRET", "PASSWORD")):
            os.environ.pop(key, None)


def pinterest_block(markdown: str) -> str:
    start = markdown.index("## Pinterest pin")
    end = markdown.index("## Short video")
    return markdown[start:end]


def main() -> int:
    clear_secret_env()
    snippet = (TESTS / "sample_best_sellers.html").read_text(encoding="utf-8")
    category = scan.BEST_SELLER_CATEGORIES[0]
    parsed = scan.parse_best_sellers_html(snippet, category)
    assert len(parsed) == 2, f"parser expected 2 rows, got {len(parsed)}"
    first, second = parsed
    assert first["asin"] == "B0TEST0002" and first["rank"] == 1
    assert first["title"] == "Test Widget One with Fast Charging"
    assert first["price_usd"] == 49.99
    assert first["rating"] == 4.7 and first["review_count"] == 12345
    assert second["asin"] == "B0TEST0003" and second["price_usd"] is None
    rates = scan.load_rates()
    scored_rows = scan.score_rows(parsed, rates)
    assert scored_rows[0]["score"] > scored_rows[1]["score"], "priced, higher-ranked row must score higher"
    assert any("Penalty" in r for r in scored_rows[1]["reasons"]), "missing price must add a penalty"
    print(f"PASS scan parser: {len(parsed)} rows parsed from saved HTML, scored offline")

    items_config = generate.load_items(HERE / "items.json")
    base_picks = json.loads((TESTS / "sample_picks.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as tmp:
        out_dir = Path(tmp) / "queue"
        day_no_guide = generate.build_day(base_picks, date(2026, 12, 24), items_config)
        assert day_no_guide["pick"]["asin"] == "B0TEST0001"
        assert day_no_guide["item"]["needs_guide_page"] is True
        assert day_no_guide["pinterest"]["link"] == generate.SITE_HOME
        assert day_no_guide["item"]["promo_link"] == day_no_guide["item"]["amazon_url"]
        json_path, md_path = generate.write_day(day_no_guide, out_dir)
        assert json_path.exists() and md_path.exists()
        md_no_guide = md_path.read_text(encoding="utf-8")
        assert "PIN NEEDS A GUIDE PAGE" in md_no_guide
        assert "amazon." not in pinterest_block(md_no_guide).lower()
        assert "tag=" not in pinterest_block(md_no_guide).lower()
        assert "https://www.amazon.com/dp/B0TEST0001/?tag=maxmoneysix-20" in day_no_guide["x_post"]
        assert "Paid link" in day_no_guide["video"]["caption"]
        print(f"PASS 2026-12-24 no-guide pick | {day_no_guide['item']['product']} | X {len(day_no_guide['x_post'])} chars | pin title {len(day_no_guide['pinterest']['title'])} chars | video {day_no_guide['video']['seconds']}s | pin -> homepage with needs-a-page note")

        guide_picks = copy.deepcopy(base_picks)
        guide_picks["products"][0]["score"] = 99.0
        day_guide = generate.build_day(guide_picks, date(2026, 12, 25), items_config)
        assert day_guide["pick"]["asin"] == "B00CH9QWOU"
        assert day_guide["item"]["guide_page_exists"] is True
        assert day_guide["item"]["promo_link"] == day_guide["item"]["guide_url"]
        assert day_guide["pinterest"]["link"] == day_guide["item"]["guide_url"]
        assert day_guide["pinterest"]["needs_guide_page"] is False
        json_path2, md_path2 = generate.write_day(day_guide, out_dir)
        md_guide = md_path2.read_text(encoding="utf-8")
        assert "amazon." not in pinterest_block(md_guide).lower()
        print(f"PASS 2026-12-25 guide pick | {day_guide['item']['product']} | X {len(day_guide['x_post'])} chars | pin -> {day_guide['pinterest']['link']}")

        for payload, path in ((day_no_guide, json_path), (day_guide, json_path2)):
            assert json.loads(path.read_text(encoding="utf-8")) == payload
            blob = json.dumps(payload)
            assert "maxmoneysix-20" in blob
        sample_md = md_no_guide

    print("\n--- sample day output ---\n")
    print(sample_md)
    print("--- end sample ---\n")
    print("OK: queue generated offline with no secrets, no network; all rules passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
