#!/usr/bin/env python3
"""Build one day of Gear Verdict affiliate campaign content from live demand picks."""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
ITEMS_PATH = HERE / "items.json"
PICKS_DIR = HERE / "picks"
DEFAULT_OUT = HERE / "queue"
SITE_HOME = "https://the-gear-verdict-12l1m3.freebuff.site/"
TAG = "maxmoneysix-20"
AMAZON_RE = re.compile(r"^https://www\.amazon\.com/dp/[A-Z0-9]{10}/\?tag=" + re.escape(TAG) + r"$")
AMAZON_HOST_RE = re.compile(r"(?:https?://[^\s\"']*(?:amazon\.|amzn\.to|a\.co/)|amazon\.[a-z]{2,4}/|amzn\.to/|tag=)", re.I)
PRICE_RE = re.compile(r"\$\s*\d|\b\d[\d,]*\s*(?:USD|dollars)\b|(?i:msrp|was/now|% off)", re.I)
URL_RE = re.compile(r"https?://\S+")
WORDS_PER_SECOND = 2.5


def load_items(path: Path = ITEMS_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def guides_by_asin(items_config: dict) -> dict[str, dict]:
    return {item["asin"]: item for item in items_config.get("items", [])}


def load_picks(path: Path) -> dict:
    if not path.exists():
        raise FileNotFoundError(f"Missing picks file {path}. Run: python3 scan.py --date {path.name[:10]}")
    return json.loads(path.read_text(encoding="utf-8"))


def choose_pick(picks_data: dict) -> dict:
    products = picks_data.get("products", [])
    if not products:
        raise ValueError("Picks file has no products. Run scan.py again.")
    return sorted(
        products,
        key=lambda row: (
            -float(row.get("score", 0)),
            -float(row.get("expected_commission_usd", 0)),
            row.get("rank") if isinstance(row.get("rank"), int) else 999,
            row.get("asin", ""),
        ),
    )[0]


def short_product_name(title: str, limit: int = 58) -> str:
    name = re.split(r"\s+[-|–—]\s+|,\s+|\s+\(", title, maxsplit=1)[0].strip()
    if len(name) > limit:
        name = name[:limit].rsplit(" ", 1)[0].rstrip(",;:- ")
    return name or title[:limit]


def word_count(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9']+", text))


def build_item_from_pick(pick: dict, guide: dict | None) -> tuple[dict, dict]:
    if guide is not None:
        item = {
            "id": guide["id"],
            "category": guide["category"],
            "guide_url": guide["guide_url"],
            "product": guide["product"],
            "asin": guide["asin"],
            "amazon_url": guide["amazon_url"],
            "points": list(guide["points"]),
            "x_points": list(guide["x_points"]),
            "hook": guide["hook"],
            "guide_note": guide["guide_note"],
            "guide_page_exists": True,
            "pin_link": guide["guide_url"],
            "promo_link": guide["guide_url"],
            "needs_guide_page": False,
            "pin_note": None,
        }
        return item, {"guide_match": True, "match_basis": "ASIN matches a Gear Verdict guide in items.json"}

    product = short_product_name(pick["title"])
    category = pick["category"]
    points: list[str] = []
    if isinstance(pick.get("rank"), int):
        points.append(f"Number {pick['rank']} best seller in {category} on Amazon right now.")
    if pick.get("rating") is not None and pick.get("review_count"):
        points.append(f"{pick['rating']:g} stars from {pick['review_count']:,} ratings.")
    if pick.get("sales_rank_gain_24h_pct") is not None:
        points.append(f"Sales rank up {pick['sales_rank_gain_24h_pct']:g}% in the past 24 hours.")
    if not points:
        points.append("On the live Amazon Best Sellers list for " + category + ".")

    x_points: list[str] = []
    if isinstance(pick.get("rank"), int):
        x_points.append(f"#{pick['rank']} best seller in {category}")
    if pick.get("rating") is not None and pick.get("review_count"):
        x_points.append(f"{pick['rating']:g} stars from {pick['review_count']:,} ratings")
    if not x_points:
        x_points = ["live Amazon Best Seller"]

    hook = f"Looking for what is moving in {category} right now?"
    item = {
        "id": pick["asin"],
        "category": category,
        "guide_url": SITE_HOME,
        "product": product,
        "full_title": pick["title"],
        "asin": pick["asin"],
        "amazon_url": pick["amazon_url"],
        "points": points[:3],
        "x_points": x_points[:2],
        "hook": hook,
        "guide_note": "Check the live Amazon listing for full details and the current price before you buy.",
        "guide_page_exists": False,
        "pin_link": SITE_HOME,
        "promo_link": pick["amazon_url"],
        "needs_guide_page": True,
        "pick_rank": pick.get("rank"),
        "pin_note": (
            "No dedicated Gear Verdict guide page exists for this product yet. "
            "The pin links to the Gear Verdict homepage. Create a guide page for this product "
            "to replace the homepage link."
        ),
    }
    return item, {"guide_match": False, "match_basis": "No ASIN match in items.json"}


def build_x_post(item: dict) -> tuple[str, str]:
    product = item["product"]
    points = list(item["x_points"])
    link = item["promo_link"]
    candidate = f"{item['hook']} {product}: {', '.join(points)}. #ad {link}"
    while len(candidate) >= 280 and len(points) > 1:
        points = points[:1]
        candidate = f"{item['hook']} {product}: {', '.join(points)}. #ad {link}"
    while len(candidate) >= 280 and len(product) > 24:
        product = product[: len(product) - 6].rsplit(" ", 1)[0].rstrip(",;:- ")
        candidate = f"{item['hook']} {product}: {', '.join(points)}. #ad {link}"
    if len(candidate) >= 280:
        candidate = f"{product}: {points[0]}. #ad {link}"
    if len(candidate) >= 280:
        candidate = f"{product[:40]} #ad {link}"
    return candidate, product


def build_pinterest(item: dict, product: str) -> dict:
    title = f"{product}: Gear Verdict top pick"
    if len(title) >= 100:
        title = f"{product[:70]}: top pick"
    description = (
        f"{product} is a live Amazon Best Seller in {item['category']}. "
        + " ".join(item["points"])
        + " Read more on The Gear Verdict."
    )
    return {
        "title": title,
        "description": description,
        "points": list(item["points"]),
        "link": item["pin_link"],
        "needs_guide_page": item["needs_guide_page"],
        "note": item["pin_note"],
    }


def build_video(item: dict, product: str) -> dict:
    lines = [item["hook"]]
    if item["guide_page_exists"]:
        lines.append(f"The Gear Verdict names the {product} its top pick in {item['category']}.")
        lines.append("Why it is on the list: " + item["points"][0])
        if len(item["points"]) > 1:
            lines.append(item["points"][1])
        lines.append("One honest note from the guide: " + item["guide_note"])
    else:
        rank = next((p for p in item["points"] if p.startswith("Number ")), None)
        rating_line = next((p for p in item["points"] if "stars from" in p), None)
        if rank:
            lines.append(
                f"Right now, the {product} is the number {item['pick_rank']} best seller in {item['category']} on Amazon."
            )
        else:
            lines.append(f"Right now, the {product} is moving on Amazon.")
        if rating_line:
            lines.append("It holds " + rating_line[0].lower() + rating_line[1:])
        lines.append("That live demand is why it is today's pick.")
        lines.append("One honest note: " + item["guide_note"])
    lines.append("Check the link in the caption. Paid link. I may earn a commission if you buy.")
    script = " ".join(lines)
    seconds = round(word_count(script) / WORDS_PER_SECOND)
    if item["guide_page_exists"]:
        caption = (
            "Paid link. I may earn a commission if you buy. "
            f"{product} is the top pick in The Gear Verdict {item['category']} guide. "
            f"Read it here: {item['promo_link']} #ad"
        )
    else:
        caption = (
            "Paid link. I may earn a commission if you buy. "
            f"{product} is a live Amazon Best Seller in {item['category']}. "
            f"Check the live listing: {item['promo_link']} #ad"
        )
    return {"seconds": seconds, "spoken_lines": lines, "script": script, "caption": caption}


def validate_day(day: dict) -> list[str]:
    errors: list[str] = []
    item = day["item"]
    if not item["amazon_url"].startswith("https://www.amazon.com/dp/"):
        errors.append("amazon_url must point at an Amazon product page")
    if not AMAZON_RE.match(item["amazon_url"]):
        errors.append("amazon_url must be https://www.amazon.com/dp/ASIN/?tag=maxmoneysix-20")
    if not (2 <= len(item["points"]) <= 3):
        errors.append("item needs 2 or 3 honest selling points")
    if not item["hook"].strip():
        errors.append("item needs a hook")
    x = day["x_post"]
    if len(x) >= 280:
        errors.append(f"X post is {len(x)} characters (must be under 280)")
    if "#ad" not in x.lower() and " ad " not in f" {x.lower()} ":
        errors.append("X post needs an ad disclosure")
    if item["promo_link"] not in x:
        errors.append("X post needs its link (guide page or tagged Amazon link)")
    if not (item["promo_link"] == item["guide_url"] or AMAZON_RE.match(item["promo_link"])):
        errors.append("X post link must be the guide page or a tagged Amazon link")
    if PRICE_RE.search(x):
        errors.append("X post must not quote a price")
    pin = day["pinterest"]
    if len(pin["title"]) >= 100:
        errors.append(f"Pinterest title is {len(pin['title'])} characters (must be under 100)")
    if not pin["link"].startswith(SITE_HOME):
        errors.append("Pinterest link must point at Sergio's Gear Verdict site")
    pin_blob = json.dumps(pin, ensure_ascii=True)
    if AMAZON_HOST_RE.search(pin_blob):
        errors.append("Pinterest must never contain an Amazon link or tag")
    if PRICE_RE.search(pin_blob):
        errors.append("Pinterest copy must not quote a price")
    if item["needs_guide_page"] and not pin.get("needs_guide_page"):
        errors.append("queue must mark that the pin needs a guide page")
    video = day["video"]
    if not (30 <= video["seconds"] <= 45):
        errors.append(f"video script is {video['seconds']} seconds (must be 30-45)")
    if URL_RE.search(video["script"]) or re.search(r"(?:amazon\.[a-z]{2,4}/|amzn\.to/|tag=)", video["script"], re.I):
        errors.append("video spoken lines must not contain links")
    if "paid link" not in video["caption"].lower():
        errors.append("video caption must disclose 'paid link'")
    if item["promo_link"] not in video["caption"]:
        errors.append("video caption must contain the guide page or tagged Amazon link")
    if PRICE_RE.search(video["script"]) or PRICE_RE.search(video["caption"]):
        errors.append("video copy must not quote a price")
    public_copy = json.dumps({"x_post": x, "pinterest": pin, "video": video}, ensure_ascii=True)
    if PRICE_RE.search(public_copy):
        errors.append("public copy must not quote a price")
    whole = json.dumps(day, ensure_ascii=True)
    tags = set(re.findall(r"tag=([A-Za-z0-9-]+)", whole))
    if tags and tags != {TAG}:
        errors.append(f"unexpected Associates tag: {sorted(tags)}")
    return errors


def render_markdown(day: dict) -> str:
    item = day["item"]
    pick = day["pick"]
    x = day["x_post"]
    pin = day["pinterest"]
    video = day["video"]
    lines = [
        f"# The Gear Verdict daily campaign - {day['date']}",
        "",
        f"- Product: {pick['title']}",
        f"- Live signal: Best Sellers rank #{pick['rank']} in {pick['category']} (score {pick['score']})",
        f"- Guide page: {item['guide_url']}" if item["guide_page_exists"] else "- Guide page: none yet for this product",
        f"- Link used in X and video caption: {item['promo_link']}",
        "",
        "## X / Twitter post",
        "",
        "```text",
        x,
        "```",
        "",
        f"Characters: {len(x)} / 280",
        "",
        "## Pinterest pin",
        "",
        f"Title ({len(pin['title'])} / 100 characters):",
        "",
        "```text",
        pin["title"],
        "```",
        "",
        "Description:",
        "",
        "```text",
        pin["description"],
        "```",
        "",
        "Points:",
        "",
    ]
    lines += [f"- {p}" for p in pin["points"]]
    lines += ["", f"Link: {pin['link']}"]
    if pin.get("needs_guide_page"):
        lines += ["", "PIN NEEDS A GUIDE PAGE: " + (pin.get("note") or "")]
    lines += [
        "",
        "## Short video (30-45 seconds)",
        "",
        f"Length: about {video['seconds']} seconds spoken",
        "",
        "Spoken script (no links in the video):",
        "",
        "```text",
        "\n".join(video["spoken_lines"]),
        "```",
        "",
        "Caption:",
        "",
        "```text",
        video["caption"],
        "```",
        "",
        "## Why this product won today",
        "",
    ]
    lines += [f"- {reason}" for reason in pick.get("reasons", [])]
    lines += [
        "",
        "## Rules for this file",
        "",
        "- Amazon links belong only on Facebook, Instagram, X, YouTube, TikTok and Twitch.",
        "- Never put an Amazon link on Pinterest. The pin links to Sergio's Gear Verdict site.",
        "- Do not add prices to any post. Prices change, so the guide or live listing is the link.",
        "- Paid link disclosure stays visible before any link or click.",
        "",
    ]
    return "\n".join(lines)


def build_day(picks_data: dict, day: date, items_config: dict) -> dict:
    pick = choose_pick(picks_data)
    guide = guides_by_asin(items_config).get(pick["asin"])
    item, guide_meta = build_item_from_pick(pick, guide)
    x_post, product_name = build_x_post(item)
    payload = {
        "date": day.isoformat(),
        "site": items_config.get("site", "The Gear Verdict"),
        "affiliate_tag": TAG,
        "selection": {
            "method": "Top score from live Amazon demand scan for this date",
            "picks_file": f"picks/{day.isoformat()}.json",
            "candidate_count": picks_data.get("product_count", len(picks_data.get("products", []))),
            "conversion_data_available": False,
            "guide_match": guide_meta["guide_match"],
            "guide_match_basis": guide_meta["match_basis"],
        },
        "pick": {
            "asin": pick["asin"],
            "title": pick["title"],
            "category": pick["category"],
            "rank": pick.get("rank"),
            "score": pick.get("score"),
            "price_usd": pick.get("price_usd"),
            "rating": pick.get("rating"),
            "review_count": pick.get("review_count"),
            "sales_rank_gain_24h_pct": pick.get("sales_rank_gain_24h_pct"),
            "commission_rate_pct": pick.get("commission_rate_pct"),
            "expected_commission_usd": pick.get("expected_commission_usd"),
            "amazon_url": pick["amazon_url"],
            "reasons": pick.get("reasons", []),
            "signals": pick.get("signals", {}),
            "performance": pick.get("performance", {}),
        },
        "item": item,
        "x_post": x_post,
        "pinterest": build_pinterest(item, product_name),
        "video": build_video(item, product_name),
    }
    errors = validate_day(payload)
    if errors:
        raise ValueError("Queue validation failed:\n- " + "\n- ".join(errors))
    return payload


def write_day(payload: dict, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = payload["date"]
    json_path = out_dir / f"{stem}.json"
    md_path = out_dir / f"{stem}.md"
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    md_path.write_text(render_markdown(payload), encoding="utf-8")
    return json_path, md_path


def parse_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("date must be YYYY-MM-DD") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate one day of Gear Verdict campaign content from live picks.")
    parser.add_argument("--date", type=parse_date, default=date.today(), help="day to generate (default: today)")
    parser.add_argument("--picks", type=Path, help="scored picks JSON (default: picks/YYYY-MM-DD.json)")
    parser.add_argument("--items", type=Path, default=ITEMS_PATH, help="Gear Verdict guide mapping file")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output folder")
    args = parser.parse_args(argv)
    picks_path = args.picks or (PICKS_DIR / f"{args.date.isoformat()}.json")
    picks_data = load_picks(picks_path)
    items_config = load_items(args.items)
    payload = build_day(picks_data, args.date, items_config)
    json_path, md_path = write_day(payload, args.out)
    item = payload["item"]
    pick = payload["pick"]
    print(f"Wrote {json_path}")
    print(f"Wrote {md_path}")
    print(f"Date: {payload['date']} | winner: {pick['title']} | ASIN {pick['asin']} | score {pick['score']} | rank #{pick['rank']} {pick['category']}")
    print(f"Guide page: {'yes' if item['guide_page_exists'] else 'none (pin links to homepage, queue notes it)'} | X post: {len(payload['x_post'])} chars | Pinterest title: {len(payload['pinterest']['title'])} chars | video: {payload['video']['seconds']}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
