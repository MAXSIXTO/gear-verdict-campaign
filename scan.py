#!/usr/bin/env python3
"""Scan live Amazon Best Sellers (and try Movers & Shakers) for demand picks.

Standard library only. No keys, no paid services.
Writes:
  picks/YYYY-MM-DD-raw.json   raw rows from the fetched pages
  picks/YYYY-MM-DD.json       scored picks with reasons

Signals are live and real: Best Sellers rank, Movers & Shakers 24-hour gain
when present, rating and review count, page price, and the Associates rate
from commission_rates.json.

Usage:
  python3 scan.py
  python3 scan.py --date 2026-12-24
  python3 scan.py --offline-fixture tests/sample_best_sellers.html
"""

from __future__ import annotations

import argparse
import html
import json
import math
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
PICKS_DIR = HERE / "picks"
RATES_PATH = HERE / "commission_rates.json"
TAG = "maxmoneysix-20"
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

BEST_SELLER_CATEGORIES = [
    {
        "key": "electronics",
        "name": "Electronics",
        "url": "https://www.amazon.com/Best-Sellers-Electronics/zgbs/electronics/",
        "movers_url": "https://www.amazon.com/gp/movers-and-shakers/electronics/",
    },
    {
        "key": "home_kitchen",
        "name": "Home & Kitchen",
        "url": "https://www.amazon.com/Best-Sellers-Home-Kitchen/zgbs/home-garden/",
        "movers_url": "https://www.amazon.com/gp/movers-and-shakers/home-garden/",
    },
    {
        "key": "tools_home_improvement",
        "name": "Tools & Home Improvement",
        "url": "https://www.amazon.com/Best-Sellers-Tools-Home-Improvement/zgbs/hi/",
        "movers_url": "https://www.amazon.com/gp/movers-and-shakers/hi/",
    },
    {
        "key": "appliances",
        "name": "Appliances",
        "url": "https://www.amazon.com/Best-Sellers-Appliances/zgbs/appliances/",
        "movers_url": "https://www.amazon.com/gp/movers-and-shakers/appliances/",
    },
    {
        "key": "pet_supplies",
        "name": "Pet Supplies",
        "url": "https://www.amazon.com/Best-Sellers-Pet-Supplies/zgbs/pet-supplies/",
        "movers_url": "https://www.amazon.com/gp/movers-and-shakers/pet-supplies/",
    },
    {
        "key": "sports_outdoors",
        "name": "Sports & Outdoors",
        "url": "https://www.amazon.com/Best-Sellers-Sports-Outdoors/zgbs/sporting-goods/",
        "movers_url": "https://www.amazon.com/gp/movers-and-shakers/sporting-goods/",
    },
    {
        "key": "health_household",
        "name": "Health & Household",
        "url": "https://www.amazon.com/Best-Sellers-Health-Household/zgbs/hpc/",
        "movers_url": "https://www.amazon.com/gp/movers-and-shakers/hpc/",
    },
    {
        "key": "cell_phones_accessories",
        "name": "Cell Phones & Accessories",
        "url": "https://www.amazon.com/Best-Sellers-Cell-Phones-Accessories/zgbs/wireless/",
        "movers_url": "https://www.amazon.com/gp/movers-and-shakers/wireless/",
    },
    {
        "key": "computers_accessories",
        "name": "Computers & Accessories",
        "url": "https://www.amazon.com/Best-Sellers-Computers-Accessories/zgbs/pc/",
        "movers_url": "https://www.amazon.com/gp/movers-and-shakers/pc/",
    },
]

MOVERS_ROOT_URL = "https://www.amazon.com/gp/movers-and-shakers/"


def fetch(url: str, timeout: int = 30) -> str:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", "replace")


def clean_text(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", value)
    return " ".join(html.unescape(text).split()).strip()


def parse_price(text: str | None) -> float | None:
    if not text:
        return None
    match = re.search(r"\$\s*([\d,]+(?:\.\d{1,2})?)", html.unescape(text))
    if not match:
        return None
    try:
        return round(float(match.group(1).replace(",", "")), 2)
    except ValueError:
        return None


def parse_int(text: str | None) -> int | None:
    if text is None:
        return None
    digits = re.sub(r"[^\d]", "", text)
    return int(digits) if digits else None


def parse_blocks(page_html: str) -> list[str]:
    """Split an Amazon Best Sellers grid into per-product HTML blocks."""
    parts = page_html.split('<div id="p13n-asin-index-')
    return ["<div id=\"p13n-asin-index-" + part for part in parts[1:]]


def parse_gain_24h(block: str) -> float | None:
    text = clean_text(block)
    patterns = [
        r"(?:up|gained|gain of|increase of|increased)\s*([\d,]+(?:\.\d+)?)\s*%",
        r"([\d,]+(?:\.\d+)?)\s*%\s*(?:increase|gain|up)\b",
        r"sales rank[^.%]{0,40}?([\d,]+(?:\.\d+)?)\s*%",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.I)
        if match:
            try:
                return float(match.group(1).replace(",", ""))
            except ValueError:
                pass
    return None


def parse_product_blocks(page_html: str, category: dict, source: str, category_url: str) -> list[dict]:
    rows: list[dict] = []
    for block in parse_blocks(page_html):
        asin_match = re.search(r'data-asin="([A-Z0-9]{10})"', block)
        if not asin_match:
            continue
        asin = asin_match.group(1)

        rank_match = re.search(r'zg-bdg-text">\s*#(\d+)', block)
        rank = int(rank_match.group(1)) if rank_match else None

        title = None
        title_patterns = [
            r'_cDEzb_p13n-sc-css-line-clamp-\d+_[A-Za-z0-9]+">(.*?)</div>',
            r'<img[^>]+alt="([^"]+)"',
        ]
        for pattern in title_patterns:
            match = re.search(pattern, block, re.S)
            if match:
                candidate = clean_text(match.group(1))
                if candidate:
                    title = candidate
                    break
        if not title or len(title) < 3:
            continue

        rating = None
        review_count = None
        rating_match = re.search(
            r'aria-label="([\d.]+) out of 5 stars,\s*([\d,]+)\s*ratings?"', block
        )
        if rating_match:
            rating = float(rating_match.group(1))
            review_count = parse_int(rating_match.group(2))
        else:
            alt_rating = re.search(r'a-icon-alt">\s*([\d.]+) out of 5 stars', block)
            if alt_rating:
                rating = float(alt_rating.group(1))
            alt_count = re.search(r'a-size-small">\s*([\d,]+)\s*</span>', block)
            if alt_count:
                review_count = parse_int(alt_count.group(1))

        price = None
        price_patterns = [
            r'_cDEzb_p13n-sc-price_[A-Za-z0-9]+">([^<]+)</span>',
            r'<span class="a-color-price">\s*([^<]+)</span>',
            r'<span class="p13n-sc-price">\s*([^<]+)</span>',
        ]
        for pattern in price_patterns:
            match = re.search(pattern, block)
            if match:
                price = parse_price(match.group(1))
                if price is not None:
                    break

        rows.append(
            {
                "asin": asin,
                "title": title,
                "rank": rank,
                "source": source,
                "category": category["name"],
                "category_key": category["key"],
                "category_url": category_url,
                "price_usd": price,
                "rating": rating,
                "review_count": review_count,
                "sales_rank_gain_24h_pct": parse_gain_24h(block),
                "amazon_url": f"https://www.amazon.com/dp/{asin}/?tag={TAG}",
                "performance": {
                    "clicks": None,
                    "orders": None,
                    "revenue_usd": None,
                    "epc_usd": None,
                    "source": None,
                    "note": "Add real Gear Verdict click and order data here later. Score does not use it yet.",
                },
            }
        )
    return rows


def parse_best_sellers_html(page_html: str, category: dict, category_url: str | None = None) -> list[dict]:
    return parse_product_blocks(
        page_html, category, "best_sellers", category_url or category["url"]
    )


def parse_movers_html(page_html: str, category: dict, category_url: str) -> list[dict]:
    rows = parse_product_blocks(page_html, category, "movers_and_shakers", category_url)
    return [row for row in rows if row["sales_rank_gain_24h_pct"] is not None]


def page_status(page_html: str) -> str:
    lower = page_html.lower()
    if "no movers and shakers available" in lower:
        return "page said: Sorry, there are no movers and shakers available in this category"
    if "captcha" in lower or "robot check" in lower:
        return "page showed a CAPTCHA or robot check"
    return "no product cards found in the page HTML"


def big_brands(title: str, strong_brands: list[str]) -> list[str]:
    found = []
    lowered = title.lower()
    for brand in strong_brands:
        pattern = r"(?<![a-z0-9])" + re.escape(brand.lower()) + r"(?![a-z0-9])"
        if re.search(pattern, lowered):
            found.append(brand)
    return found


def pick_rate(title: str, category_key: str, rates: dict) -> tuple[float, str]:
    lowered = title.lower()
    for rule in rates.get("keyword_overrides", []):
        for word in rule["match"]:
            pattern = r"(?<![a-z0-9])" + re.escape(word.lower().strip()) + r"(?![a-z0-9])"
            if re.search(pattern, lowered):
                return float(rule["rate_pct"]), rule["label"]
    base = rates["category_rates"][category_key]
    return float(base["rate_pct"]), base["label"]


def score_row(row: dict, rates: dict) -> dict:
    weights = rates.get("weights", {"demand": 0.40, "review_confidence": 0.20, "expected_commission": 0.40})
    penalties_cfg = rates.get("penalties", {})
    reasons: list[str] = []

    rank = row.get("rank")
    gain = row.get("sales_rank_gain_24h_pct")
    rank_score = 0.0
    if isinstance(rank, int) and rank >= 1:
        rank_score = max(0.0, 100.0 * (1.0 - (rank - 1) / 29.0))
        reasons.append(f"Best Sellers rank #{rank} in {row['category']} right now")
    gain_score = None
    if gain is not None:
        gain_score = min(100.0, float(gain) / 2.0)
        reasons.append(f"Movers & Shakers gain {gain:g}% in the past 24 hours")
    if rank_score and gain_score is not None:
        demand_score = 0.7 * rank_score + 0.3 * gain_score
    elif rank_score:
        demand_score = rank_score
    elif gain_score is not None:
        demand_score = gain_score
    else:
        demand_score = 0.0
    if rank_score and gain_score is None:
        reasons.append("No Movers & Shakers 24h gain available for this item")

    rating = row.get("rating")
    reviews = row.get("review_count")
    review_raw = 0.0
    review_score = 0.0
    if rating is not None and reviews is not None and reviews > 0:
        review_raw = float(rating) * math.log10(reviews + 1)
        review_score = min(100.0, 100.0 * review_raw / (5.0 * 5.5))
        reasons.append(f"{rating:g} stars from {reviews:,} ratings")

    price = row.get("price_usd")
    rate_pct, rate_label = pick_rate(row["title"], row["category_key"], rates)
    expected_commission = 0.0
    if price is not None:
        expected_commission = round(price * rate_pct / 100.0, 2)
        commission_score = 100.0 * min(1.0, math.log1p(expected_commission) / math.log1p(8.0))
        reasons.append(
            f"Price ${price:.2f} at {rate_pct:g}% Associates rate ({rate_label}) gives about ${expected_commission:.2f} per sale"
        )
    else:
        commission_score = 0.0
        reasons.append(f"No price on the Best Sellers page; {rate_pct:g}% rate is an estimate only")

    brands = big_brands(row["title"], rates.get("strong_brands", []))
    penalty = 0.0
    if price is None:
        penalty += float(penalties_cfg.get("missing_price", 20.0))
        reasons.append("Penalty: price missing so commission cannot be checked")
    elif price < 15.0:
        penalty += float(penalties_cfg.get("price_under_15", 12.0))
        reasons.append("Penalty: price under about $15, so commission is near zero")
    if brands:
        penalty += float(penalties_cfg.get("strong_brand", 8.0))
        reasons.append("Penalty: strong brand in title (" + ", ".join(brands) + ")")

    base_score = (
        weights["demand"] * demand_score
        + weights["review_confidence"] * review_score
        + weights["expected_commission"] * commission_score
    )
    total = round(max(0.0, base_score - penalty), 1)

    scored = dict(row)
    scored.update(
        {
            "score": total,
            "brand_matches": brands,
            "commission_rate_pct": rate_pct,
            "commission_rate_label": rate_label,
            "commission_rate_estimate": True,
            "expected_commission_usd": expected_commission,
            "signals": {
                "demand_score": round(demand_score, 1),
                "best_seller_rank_score": round(rank_score, 1),
                "movers_gain_24h_score": round(gain_score, 1) if gain_score is not None else None,
                "review_confidence_raw": round(review_raw, 2),
                "review_confidence_score": round(review_score, 1),
                "expected_commission_score": round(commission_score, 1),
                "penalty": round(penalty, 1),
            },
            "reasons": reasons,
            "score_note": "Score uses live demand and expected commission per sale only. No Gear Verdict click or conversion data yet.",
        }
    )
    return scored


def load_rates(path: Path = RATES_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def score_rows(rows: list[dict], rates: dict) -> list[dict]:
    scored = [score_row(row, rates) for row in rows]
    best_by_asin: dict[str, dict] = {}
    for row in scored:
        current = best_by_asin.get(row["asin"])
        if current is None or row["score"] > current["score"]:
            if current is not None:
                row = dict(row)
                seen = list(current.get("also_seen_in", []))
                seen.append(current["category"])
                row["also_seen_in"] = sorted(set(seen))
            best_by_asin[row["asin"]] = row
        else:
            current["also_seen_in"] = sorted(
                set(current.get("also_seen_in", []) + [row["category"]])
            )
    ranked = sorted(
        best_by_asin.values(),
        key=lambda row: (-row["score"], -row["expected_commission_usd"], row["rank"] or 999, row["asin"]),
    )
    return ranked


def scan_online(categories: list[dict]) -> tuple[dict, dict]:
    raw_rows: list[dict] = []
    category_report: list[dict] = []

    for category in categories:
        report = {
            "key": category["key"],
            "name": category["name"],
            "url": category["url"],
            "status": "ok",
            "rows": 0,
        }
        try:
            page = fetch(category["url"])
            rows = parse_best_sellers_html(page, category)
            if rows:
                raw_rows.extend(rows)
                report["rows"] = len(rows)
            else:
                report["status"] = "empty: " + page_status(page)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            report["status"] = f"error: {exc}"
        category_report.append(report)
        time.sleep(0.4)

    movers: dict = {
        "url": MOVERS_ROOT_URL,
        "status": "not_attempted",
        "rows": 0,
        "attempts": [],
        "errors": [],
    }
    movers_rows: list[dict] = []

    root_category = {"key": "movers_root", "name": "Movers & Shakers (all)", "url": MOVERS_ROOT_URL}
    try:
        page = fetch(MOVERS_ROOT_URL)
        rows = parse_movers_html(page, root_category, MOVERS_ROOT_URL)
        if rows:
            movers_rows.extend(rows)
            movers["attempts"].append({"url": MOVERS_ROOT_URL, "rows": len(rows), "status": "ok"})
        else:
            note = page_status(page)
            movers["attempts"].append({"url": MOVERS_ROOT_URL, "rows": 0, "status": note})
            movers["errors"].append(f"{MOVERS_ROOT_URL}: {note}")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        movers["attempts"].append({"url": MOVERS_ROOT_URL, "rows": 0, "status": f"error: {exc}"})
        movers["errors"].append(f"{MOVERS_ROOT_URL}: error: {exc}")
    time.sleep(0.4)

    for category in categories:
        url = category["movers_url"]
        attempt = {"url": url, "rows": 0, "status": "ok"}
        try:
            page = fetch(url)
            rows = parse_movers_html(page, category, url)
            if rows:
                movers_rows.extend(rows)
                attempt["rows"] = len(rows)
            else:
                note = page_status(page)
                attempt["status"] = note
                movers["errors"].append(f"{url}: {note}")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            attempt["status"] = f"error: {exc}"
            movers["errors"].append(f"{url}: error: {exc}")
        movers["attempts"].append(attempt)
        time.sleep(0.4)

    movers["rows"] = len(movers_rows)
    movers["status"] = "ok" if movers_rows else "unavailable: no product rows on any plain fetch"
    raw_rows.extend(movers_rows)

    raw = {
        "date": None,
        "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "method": "Plain HTTPS fetch of Amazon Best Sellers category pages, plus Movers & Shakers attempts. No login, no API key.",
        "categories": category_report,
        "movers_and_shakers": movers,
        "row_count": len(raw_rows),
        "rows": raw_rows,
    }
    return raw, {"categories": category_report, "movers": movers, "rows": raw_rows}


def build_scored(raw: dict, rates: dict) -> dict:
    ranked = score_rows(raw["rows"], rates)
    return {
        "date": raw["date"],
        "fetched_at": raw["fetched_at"],
        "source": "live Amazon Best Sellers" if raw["rows"] else "no live rows",
        "method": raw["method"],
        "note": "We have no Gear Verdict click or conversion data yet. This ranks products by live demand and expected commission per sale, not by measured conversion rate.",
        "data_quality": {
            "categories": raw["categories"],
            "movers_and_shakers": raw["movers_and_shakers"],
            "conversion_data": {
                "available": False,
                "where_to_add": "Add real clicks, orders, revenue and EPC to each product's performance block in the scored picks file, or merge a CSV in picks/. The scorer does not use it yet.",
                "fields": ["clicks", "orders", "revenue_usd", "epc_usd"],
            },
        },
        "commission_rate_source": {
            "checked_date": rates.get("checked_date"),
            "source": rates.get("source"),
            "note": rates.get("source_note"),
            "file": "commission_rates.json",
        },
        "product_count": len(ranked),
        "products": ranked,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan live Amazon demand pages and score picks.")
    parser.add_argument("--date", type=date.fromisoformat, default=date.today(), help="pick date (default: today UTC)")
    parser.add_argument("--out", type=Path, default=PICKS_DIR, help="picks output folder")
    parser.add_argument("--rates", type=Path, default=RATES_PATH, help="commission rates file")
    parser.add_argument("--offline-fixture", type=Path, help="parse this saved Best Sellers HTML instead of network")
    args = parser.parse_args(argv)

    rates = load_rates(args.rates)
    if args.offline_fixture:
        category = BEST_SELLER_CATEGORIES[0]
        page = args.offline_fixture.read_text(encoding="utf-8")
        rows = parse_best_sellers_html(page, category)
        raw = {
            "date": args.date.isoformat(),
            "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "method": f"Offline fixture: {args.offline_fixture}",
            "categories": [
                {
                    "key": category["key"],
                    "name": category["name"],
                    "url": category["url"],
                    "status": "ok" if rows else "empty",
                    "rows": len(rows),
                }
            ],
            "movers_and_shakers": {
                "url": MOVERS_ROOT_URL,
                "status": "not_attempted",
                "rows": 0,
                "attempts": [],
                "errors": [],
            },
            "row_count": len(rows),
            "rows": rows,
        }
    else:
        raw, _ = scan_online(BEST_SELLER_CATEGORIES)
        if not raw["rows"]:
            print("No live product rows were fetched. Check the category errors below.", file=sys.stderr)
            for item in raw["categories"]:
                print(f"  {item['name']}: {item['status']}", file=sys.stderr)
            return 1

    raw["date"] = args.date.isoformat()
    scored = build_scored(raw, rates)
    args.out.mkdir(parents=True, exist_ok=True)
    raw_path = args.out / f"{args.date.isoformat()}-raw.json"
    scored_path = args.out / f"{args.date.isoformat()}.json"
    raw_path.write_text(json.dumps(raw, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    scored_path.write_text(json.dumps(scored, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(f"Wrote {raw_path} ({raw['row_count']} raw rows)")
    print(f"Wrote {scored_path} ({scored['product_count']} unique products)")
    print("Categories:")
    for item in raw["categories"]:
        print(f"  {item['name']}: {item['status']} ({item['rows']} rows)")
    movers = raw["movers_and_shakers"]
    print(f"Movers & Shakers: {movers['status']} ({movers['rows']} rows)")
    if movers["errors"]:
        print(f"  first error: {movers['errors'][0]}")
    print("Top 10:")
    for index, row in enumerate(scored["products"][:10], 1):
        price = f"${row['price_usd']:.2f}" if row["price_usd"] is not None else "price n/a"
        print(
            f"  {index:2d}. score {row['score']:5.1f} | #{row['rank']} {row['category']} | "
            f"{row['title'][:70]} | {price} | {row['commission_rate_pct']:g}% -> "
            f"${row['expected_commission_usd']:.2f} | {row['reasons'][0]}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
