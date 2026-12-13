"""Step 2 - enrich each place with details.

Reads output/step1_places.json (or a list passed in), fetches each place's
details from the Google Maps embed page, and writes output/step2_details.json.
"""

import json
import re
from urllib.parse import quote

from handler import config
from handler.common import (
    get_proxies,
    load_json,
    make_session,
    polite_sleep,
    safe_get,
    write_json,
)


def fetch_embed_record(session, query: str, proxies=None):
    """Returns the richest place record found in the embed page for a query."""
    url = config.MAPS_EMBED_URL.format(query=quote(query), hl=config.HL)
    resp = session.get(
        url,
        headers={"accept-language": config.HEADERS["accept-language"]},
        proxies=proxies,
        timeout=30,
    )
    match = re.search(r"initEmbed\(", resp.text)
    if not match:
        return None
    data, _ = json.JSONDecoder().raw_decode(resp.text[match.end():])

    records = []

    def walk(obj):
        if isinstance(obj, list):
            # A real place record starts with [feature_id, address, [lat, lon], cid].
            if (
                obj
                and isinstance(obj[0], list)
                and len(obj[0]) >= 4
                and isinstance(obj[0][0], str)
                and obj[0][0].startswith("0x")
            ):
                records.append(obj)
            for value in obj:
                walk(value)

    walk(data)
    return max(records, key=len) if records else None


def parse_review_count(text) -> int | None:
    """Parses '22 reviews', '1.080 ulasan', '1,2 rb ulasan' or '1.2K reviews'."""
    if not isinstance(text, str):
        return None
    match = re.match(r"\s*([\d.,]+)\s*(rb|k|jt)?", text.lower())
    if not match:
        return None
    number, suffix = match.group(1), match.group(2)
    try:
        if suffix:  # 'rb'/'k'/'jt' means the number is abbreviated, so it may have decimals
            value = float(number.replace(",", "."))
            return int(value * {"rb": 1000, "k": 1000, "jt": 1_000_000}[suffix])
        return int(number.replace(".", "").replace(",", ""))  # separators are thousands
    except ValueError:
        return None


def extract_hours(record) -> dict | None:
    """Extracts the weekly opening hours and the current open/closed status.

    Day names and status text are localized (e.g. 'Minggu', 'Buka ...'), so we
    detect the hours block by its structure instead of matching English words.
    """
    for element in record:
        if not isinstance(element, list) or len(element) < 2:
            continue
        week_raw, status_container = element[0], element[1]
        if not isinstance(week_raw, list) or len(week_raw) < 7:
            continue
        status = safe_get(status_container, 4, 0)
        if not isinstance(status, str):
            continue
        week = []
        for day in week_raw:
            day_name = safe_get(day, 0)
            if not isinstance(day_name, str):
                break
            times = [
                entry[0]
                for entry in safe_get(day, 3, default=[])
                if isinstance(entry, list) and entry and isinstance(entry[0], str)
            ]
            week.append({"day": day_name, "times": times})
        else:
            return {"status": status, "week": week}
    return None


def extract_details(record) -> dict:
    """Maps the embed place record into a readable details dict."""
    review_text = safe_get(record, 4)
    return {
        "name": safe_get(record, 1),
        "address": safe_get(record, 13),
        "lat": safe_get(record, 0, 2, 0),
        "lon": safe_get(record, 0, 2, 1),
        "rating": safe_get(record, 3),
        "review_count": parse_review_count(review_text),
        "review_count_text": review_text,
        "phone": safe_get(record, 7),
        "website": safe_get(record, 11, 0),
        "category": safe_get(record, 12),
        "place_id": next(
            (v for v in record if isinstance(v, str) and v.startswith("ChIJ")), None
        ),
        "hours": extract_hours(record),
    }


def resolve_record(session, place, proxies=None):
    """Tries progressively simpler queries until the embed record matches the place."""
    address = place.get("address") or ""
    queries = [f"{place['name']}, {address}" if address else place["name"], place["name"]]
    if "Jakarta" in address:
        queries.append(f"{place['name']} Jakarta")

    fallback = None
    for query in dict.fromkeys(queries):
        record = fetch_embed_record(session, query, proxies=proxies)
        if record:
            fallback = record
            if safe_get(record, 0, 0) == place["feature_id"]:
                return record
    return fallback


def run(places=None) -> list[dict]:
    if places is None:
        places = load_json(config.STEP1_OUTPUT)
        print(f"[Step 2] Loaded {len(places)} places from {config.STEP1_OUTPUT}.")
    if config.STEP2_MAX_PLACES:
        places = places[: config.STEP2_MAX_PLACES]

    session = make_session()
    proxies = get_proxies()
    results = []

    for idx, place in enumerate(places, start=1):
        print(f"[Step 2] ({idx}/{len(places)}) Fetching details: {place['name']}...")
        record = resolve_record(session, place, proxies=proxies)
        matched = bool(record) and safe_get(record, 0, 0) == place["feature_id"]
        entry = {
            "feature_id": place["feature_id"],
            "name": place["name"],
            "matched": matched,
            "details": extract_details(record) if matched else None,
        }
        if not matched:
            entry["found_feature_id"] = safe_get(record, 0, 0) if record else None
        results.append(entry)
        polite_sleep()

    matched_count = sum(1 for r in results if r["matched"])
    print(f"[Step 2] Matched details for {matched_count}/{len(results)} places.")
    write_json(config.STEP2_OUTPUT, results)
    return results
