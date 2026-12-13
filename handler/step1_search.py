"""Step 1 - search Google Maps and collect places.

Writes output/step1_places.json and returns the list of places.
"""

import html
import re
from urllib.parse import quote, parse_qs, urlparse

from handler import config
from handler.common import (
    get_proxies,
    make_session,
    parse_pblite,
    polite_sleep,
    safe_get,
    write_json,
)


def fetch_pb_template(session, proxies=None) -> str:
    """Loads Google Maps' search page and returns the pb= template it uses.

    Google changes this payload format regularly, so we read the template
    Google itself just used instead of hardcoding a stale one.
    """
    url = config.MAPS_SEARCH_URL.format(
        query=quote(config.QUERY), lat=config.CENTER_LAT, lon=config.CENTER_LON, hl=config.HL
    )
    resp = session.get(
        url,
        headers={"accept-language": config.HEADERS["accept-language"]},
        proxies=proxies,
        timeout=30,
    )
    match = re.search(r'tbm=map&amp;[^"]*', resp.text)
    if not match:
        raise RuntimeError("Could not find the search pb= template in the Google Maps page.")
    query_string = html.unescape(match.group(0))
    return parse_qs(urlparse("/search?" + query_string).query)["pb"][0]


def build_pb(template: str, offset: int, limit: int = 20) -> str:
    """Substitutes query, coordinates, altitude and pagination into the template."""
    pb = re.sub(r"^!1s[^!]*", "!1s" + quote(config.QUERY, safe=""), template)
    pb = re.sub(
        r"!1m3!1d[^!]+!2d[^!]+!3d[^!]+",
        f"!1m3!1d{config.ALTITUDE}!2d{config.CENTER_LON}!3d{config.CENTER_LAT}",
        pb,
        count=1,
    )
    pagination = f"!7i{limit}!8i{offset}!10b1" if offset else f"!7i{limit}!10b1"
    pb = re.sub(r"!7i\d+(?:!8i\d+)?!10b1", pagination, pb, count=1)
    return pb


def extract_places(raw_data: list) -> list[dict]:
    """Extracts core info and (feature_id, lat, lon) from a search response."""
    places = []
    fid_pattern = re.compile(r"^0x[0-9a-fA-F]+:0x[0-9a-fA-F]+$")

    # Current responses keep results at root[64]; older ones at root[0][1][1:].
    entries = safe_get(raw_data, 64)
    if isinstance(entries, list):
        place_arrays = (safe_get(entry, 1) for entry in entries)
    else:
        entries = safe_get(raw_data, 0, 1, default=[])
        place_arrays = (safe_get(entry, 14) for entry in entries[1:])

    for place_arr in place_arrays:
        if not isinstance(place_arr, list):
            continue

        feature_id = safe_get(place_arr, 10)
        # Fallback regex scan inside place_arr if Google shifts index 10
        if not (isinstance(feature_id, str) and fid_pattern.match(feature_id)):
            feature_id = next(
                (v for v in place_arr if isinstance(v, str) and fid_pattern.match(v)),
                None,
            )

        lat = safe_get(place_arr, 9, 2)
        lon = safe_get(place_arr, 9, 3)
        if not feature_id or lat is None or lon is None:
            continue

        places.append({
            "feature_id": feature_id,
            "place_id": safe_get(place_arr, 78),
            "name": safe_get(place_arr, 11),
            "address": safe_get(place_arr, 39) or safe_get(place_arr, 18),
            "lat": lat,
            "lon": lon,
            "rating": safe_get(place_arr, 4, 7),
            "review_count": safe_get(place_arr, 4, 8),
            "categories": safe_get(place_arr, 13, default=[]),
            "phone": safe_get(place_arr, 178, 0, 0),
            "website": safe_get(place_arr, 7, 0),
        })
    return places


def run() -> list[dict]:
    session = make_session()
    proxies = get_proxies()

    print("[Step 1] Fetching current Google Maps pb= template...")
    template = fetch_pb_template(session, proxies=proxies)

    seen_fids = set()
    discovered_places = []

    for page in range(config.MAX_PAGES):
        offset = page * 20
        print(f"[Step 1] Fetching search page {page + 1} (offset={offset})...")
        params = {
            "tbm": "map",
            "authuser": "0",
            "hl": config.HL,
            "gl": config.GL,
            "pb": build_pb(template, offset),
            "q": config.QUERY,
        }
        resp = session.get(
            "https://www.google.com/search",
            params=params,
            headers=config.HEADERS,
            cookies=config.COOKIES,
            proxies=proxies,
            timeout=20,
        )
        raw = parse_pblite(resp.text)
        batch = extract_places(raw)

        if not batch:
            print("[Step 1] No more results returned.")
            break

        for place in batch:
            if place["feature_id"] not in seen_fids:
                seen_fids.add(place["feature_id"])
                discovered_places.append(place)

        polite_sleep()

    print(f"[Step 1] Collected {len(discovered_places)} unique places.")
    write_json(config.STEP1_OUTPUT, discovered_places)
    return discovered_places
