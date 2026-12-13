"""Step 3 - scrape reviews for each cafe via Google Search's GetLocalBoqProxy.

Reads output/step2_details.json (falling back to output/step1_places.json),
fetches paginated review HTML via GetLocalBoqProxy using each place's feature_id,
parses full untruncated review text, sub-ratings, visit spend, and media URLs,
and writes output/step3_reviews.json.
"""

import json
import re

from bs4 import BeautifulSoup

from handler import config
from handler.common import (
    get_proxies,
    load_json,
    make_session,
    parse_pblite,
    polite_sleep,
    safe_get,
    write_json,
)

GOOGLE_SEARCH_URL = "https://www.google.com/search"
LOCAL_REVIEWS_URL = (
    "https://www.google.com/httpservice/web/PrivateLocalSearchUiDataService/GetLocalBoqProxy"
)


# ==========================================
# 1. REQUEST & SESSION HELPERS
# ==========================================
def clean_text(text: str | None) -> str | None:
    if text is None:
        return None
    return text.replace("\xa0", " ").strip()


def fetch_sca_esv(session, sample_query: str, proxies=None) -> str:
    """Warms up google.com cookies and extracts a live sca_esv session hash."""
    resp = session.get(
        GOOGLE_SEARCH_URL,
        params={"q": sample_query, "hl": config.HL, "gl": config.GL},
        headers={
            "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "accept-language": config.HEADERS["accept-language"],
            "accept-encoding": config.HEADERS["accept-encoding"],
        },
        cookies=config.COOKIES,
        proxies=proxies,
        timeout=30,
    )
    match = (
        re.search(r"sca_esv=([a-zA-Z0-9_-]+)", resp.text)
        or re.search(r'"sca_esv":"([^"]+)"', resp.text)
    )
    if match:
        print(f"[Step 3] Got live sca_esv={match.group(1)}")
        return match.group(1)
    print("[Step 3] Warning: could not extract sca_esv; continuing without it.")
    return ""


def build_reqpld(
    feature_id: str,
    cursor: str | None = None,
    sort_by: int = 1,
    page_size: int = 10,
) -> str:
    """Builds the reqpld JSON payload expected by GetLocalBoqProxy."""
    inner = [
        None,
        sort_by,
        None, None, None, None, None, None, None,
        page_size,
        None,
        [feature_id],
        None, None, None, None,
        [1, 1, None, [[3], [4], [5], [6], [7]]],
        None, None,
        cursor,
        None, None, None,
        0,
    ]
    payload = [None, [None, None, None, None, None, None, None, None, None, inner]]
    return json.dumps(payload, separators=(",", ":"))


# ==========================================
# 2. RESPONSE & HTML PARSERS
# ==========================================
def extract_structured_reviews(reviews_raw: list) -> list[dict]:
    """Maps GetLocalBoqProxy's pblite review records into readable dicts."""
    reviews = []
    for r in reviews_raw:
        if not isinstance(r, list):
            continue

        text = safe_get(r, 27) or safe_get(r, 28) or ""
        text = clean_text(re.sub(r"<br\s*/?>", "\n", text)) if text else ""

        media = []
        for m in safe_get(r, 14, default=[]) or []:
            url = safe_get(m, 0)
            if url:
                media.append({
                    "type": "photo",
                    "url": url,
                    "alt": clean_text(safe_get(m, 1)) or "",
                })

        aspects = {}
        visit_info = []
        price_range = None
        price_range_long = None
        for aspect in safe_get(r, 30, default=[]) or []:
            label = safe_get(aspect, 5) or safe_get(aspect, 1)
            values = safe_get(aspect, 11)
            value = values[0] if isinstance(values, list) and values else None
            if label and value is not None:
                aspects[label] = value

            # Selected option, e.g. [["E:IDR_25000_TO_50000"], "Rp 25–50 rb", 2, null, "Rp 25.000 ke Rp 50.000"]
            selected = safe_get(aspect, 2, 0, 0)
            short_value = clean_text(safe_get(selected, 1))
            if label and short_value:
                visit_info.append(f"{label} | {short_value}")
                if safe_get(aspect, 0, 0) == "GUIDED_DINING_PRICE_RANGE":
                    price_range = short_value
                    price_range_long = clean_text(safe_get(selected, 4))

        owner = safe_get(r, 4)
        owner_response = None
        if isinstance(owner, list) and len(owner) >= 3:
            owner_text = safe_get(owner, 2) or ""
            owner_response = {
                "time": safe_get(owner, 1),
                "text": clean_text(re.sub(r"<br\s*/?>", "\n", owner_text)),
            }

        reviews.append({
            "review_id": safe_get(r, 5),
            "author": safe_get(r, 3, 0),
            "author_avatar": safe_get(r, 3, 1),
            "author_meta": None,
            "rating": safe_get(r, 1),
            "relative_time": safe_get(r, 2, 0),
            "visit_info": visit_info,
            "price_range": price_range,
            "price_range_long": price_range_long,
            "text": text,
            "extra_details": aspects,
            "owner_response": owner_response,
            "reactions": None,
            "media": media,
            "permalink": safe_get(r, 12),
        })
    return reviews


def parse_structured_response(text: str):
    """Returns (reviews, next_cursor) for the pblite layout, or None for HTML."""
    try:
        data = parse_pblite(text)
    except (ValueError, json.JSONDecodeError):
        return None
    node = safe_get(data, 1, 10)
    if not isinstance(node, list) or not isinstance(safe_get(node, 2), list):
        return None
    return extract_structured_reviews(node[2]), safe_get(node, 6)


def parse_html_response(text: str, current_cursor: str | None) -> tuple[str, str | None]:
    """Extracts the <c-wiz> HTML fragment and next-page cursor from GetLocalBoqProxy."""
    if text.lstrip().startswith("<!DOCTYPE html") or "<title>Sorry..." in text:
        raise RuntimeError(
            "Blocked by Google CAPTCHA/Sorry page. Add fresh COOKIES or PROXY_URL in config.py."
        )

    try:
        data = parse_pblite(text)
    except (ValueError, json.JSONDecodeError):
        return text, None

    html_chunks = []
    token_candidates = []

    def walk(node):
        if isinstance(node, str):
            if "bwb7ce" in node or "<c-wiz" in node:
                html_chunks.append(node)
            elif (
                node != current_cursor
                and not node.startswith("ChIJ")
                and re.match(r"^(?:Cj|CA)[A-Za-z0-9_-]{20,}$", node)
            ):
                token_candidates.append(node)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(data)
    html_body = max(html_chunks, key=len) if html_chunks else ""
    next_cursor = token_candidates[0] if token_candidates else None
    return html_body, next_cursor


def parse_extra_details(extra_block) -> dict:
    """Parses structured sub-ratings & attributes inside div.zMjRQd cleanly."""
    if not extra_block:
        return {}

    parsed = {}
    first_span = extra_block.find("span", recursive=False)
    if first_span:
        line = clean_text(first_span.get_text(" ", strip=True)) or ""
        for part in line.split("|"):
            if ":" in part:
                k, v = part.split(":", 1)
                parsed[k.strip()] = v.strip()

    divs = extra_block.find_all("div", recursive=False)
    for i in range(0, len(divs) - 1, 2):
        key = clean_text(divs[i].get_text(" ", strip=True))
        val = clean_text(divs[i + 1].get_text(" ", strip=True))
        if key and val:
            parsed[key] = val

    return parsed


def parse_reviews_from_html(html_body: str) -> list[dict]:
    """Parses review cards from the Google Search review-dialog HTML."""
    if not html_body:
        return []

    soup = BeautifulSoup(html_body, "html.parser")
    reviews = []

    for card in soup.select("div.bwb7ce[data-id]"):
        review_id = card.get("data-id")
        author_el = card.select_one("div.rhtdWc")
        author_meta_el = card.select_one("div.YE6B9b")
        stars = len(card.select('div.h3PQJ path[fill="#fabb05"]'))
        time_el = card.select_one("span.m6Mr5d")

        visit_el = card.select_one("div.ME0dBc")
        visit_info = (
            [clean_text(s) for s in visit_el.get_text(" | ", strip=True).split("|") if clean_text(s)]
            if visit_el
            else []
        )

        # div.gbdaZe holds full untruncated text; short reviews may only use div.EJ8fFf
        full_container = card.select_one("div.gbdaZe div.d83Iyc") or card.select_one("div.EJ8fFf div.d83Iyc")
        extra_details = {}
        review_text = ""

        if full_container:
            extra_block = full_container.select_one("div.zMjRQd")
            if extra_block:
                extra_details = parse_extra_details(extra_block)
                extra_block.decompose()
            review_text = clean_text(full_container.get_text("\n", strip=True)) or ""

        media = []
        for img in card.select("div[data-review-id] img.SeRB9d"):
            alt = clean_text(img.get("alt", "")) or ""
            media.append({
                "type": "video" if alt.lower().startswith("video") else "photo",
                "url": img.get("src"),
                "alt": alt,
            })

        reaction_el = card.select_one("div.uo5PT")

        reviews.append({
            "review_id": review_id,
            "author": clean_text(author_el.get_text(strip=True)) if author_el else None,
            "author_meta": clean_text(author_meta_el.get_text(" ", strip=True)) if author_meta_el else None,
            "rating": stars or None,
            "relative_time": clean_text(time_el.get_text(strip=True)) if time_el else None,
            "visit_info": visit_info,
            "text": review_text,
            "extra_details": extra_details,
            "reactions": clean_text(reaction_el.get_text(strip=True)) if reaction_el else None,
            "media": media,
        })

    return reviews


# ==========================================
# 3. PIPELINE RUNNER
# ==========================================
def fetch_place_reviews(session, place: dict, sca_esv: str, proxies=None, save_sample: bool = False) -> list[dict]:
    """Paginates GetLocalBoqProxy for a single place."""
    feature_id = place["feature_id"]
    all_reviews = []
    seen_ids = set()
    cursor = None

    headers = {**config.HEADERS, "x-dos-behavior": "Embed"}

    for page in range(1, config.STEP3_MAX_REVIEW_PAGES + 1):
        params = {
            "reqpld": build_reqpld(feature_id, cursor=cursor, sort_by=config.STEP3_REVIEW_SORT),
            "msc": "gwsrpc",
            "opi": "89978449",
        }
        if sca_esv:
            params["sca_esv"] = sca_esv

        resp = session.get(
            LOCAL_REVIEWS_URL,
            params=params,
            headers=headers,
            cookies=config.COOKIES,
            proxies=proxies,
            timeout=25,
        )

        if save_sample and page == 1:
            config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            with open(config.STEP3_DEBUG_SAMPLE_FILE, "w", encoding="utf-8") as sf:
                sf.write(resp.text)
            print(f"         -> Saved raw BOQ response to {config.STEP3_DEBUG_SAMPLE_FILE}")

        if resp.status_code != 200:
            print(f"         -> HTTP {resp.status_code} on page {page}; stopping.")
            break

        structured = parse_structured_response(resp.text)
        if structured is not None:
            batch, next_cursor = structured
        else:
            html_body, next_cursor = parse_html_response(resp.text, cursor)
            batch = parse_reviews_from_html(html_body)

        new_count = 0
        for r in batch:
            if r["review_id"] not in seen_ids:
                seen_ids.add(r["review_id"])
                all_reviews.append(r)
                new_count += 1

        print(f"         Page {page}: {len(batch)} reviews ({new_count} new). Next cursor: {bool(next_cursor)}")
        if not next_cursor or new_count == 0:
            break

        cursor = next_cursor
        polite_sleep()

    return all_reviews


def run(places=None) -> list[dict]:
    if places is None:
        if config.STEP2_OUTPUT.exists():
            places = load_json(config.STEP2_OUTPUT)
            print(f"[Step 3] Loaded {len(places)} places from {config.STEP2_OUTPUT}.")
        else:
            places = load_json(config.STEP1_OUTPUT)
            print(f"[Step 3] Loaded {len(places)} places from {config.STEP1_OUTPUT}.")

    if config.STEP3_MAX_PLACES:
        places = places[: config.STEP3_MAX_PLACES]

    session = make_session()
    proxies = get_proxies()
    sca_esv = fetch_sca_esv(session, places[0]["name"], proxies=proxies) if places else ""

    results = []
    for idx, place in enumerate(places, start=1):
        expected_count = (place.get("details") or {}).get("review_count")
        if place.get("matched") and not expected_count:
            print(f"[Step 3] ({idx}/{len(places)}) Skipping {place['name']} (no reviews).")
            results.append({**place, "reviews": []})
            continue

        print(f"[Step 3] ({idx}/{len(places)}) Fetching reviews: {place['name']} (total ~{expected_count})...")
        reviews = fetch_place_reviews(
            session,
            place,
            sca_esv,
            proxies=proxies,
            save_sample=(config.STEP3_DEBUG_SAMPLE and idx == 1),
        )
        results.append({**place, "reviews": reviews})
        polite_sleep()

    write_json(config.STEP3_OUTPUT, results)
    return results


if __name__ == "__main__":
    run()
