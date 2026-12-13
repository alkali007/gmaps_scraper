import html
import json
import re
import time
import random
from urllib.parse import quote, parse_qs, urlparse
from curl_cffi import requests

# ==========================================
# 1. PARAMETERS YOU SHOULD CHANGE
# ==========================================
QUERY = "cafe"
CENTER_LAT = -6.1884174        # Your target latitude (e.g. West Jakarta)
CENTER_LON = 106.72195        # Your target longitude
ALTITUDE = 31732.55004902747   # Zoom distance (~31.7 km camera altitude)
HL = "id"                      # Language ("id" or "en")
GL = "id"                      # Country ("id")
MAX_PAGES = 3                  # 20 results per page (Google caps ~8-9 pages)
DELAY_RANGE = (1.5, 3.0)       # Polite delay between requests (seconds)

# Optional: Only needed if your IP gets blocked/throttled
PROXY_URL = None               # e.g. "http://user:pass@host:port"
COOKIES = {}                   # Leave empty first; paste NID/AEC dict only if needed

HEADERS = {
    "accept": "*/*",
    "accept-language": "en-US,en;q=0.9",
    "accept-encoding": "gzip",
    "referer": "https://www.google.com/",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
}

# ==========================================
# 2. SEARCH pb= PAYLOAD (CURRENT GOOGLE FORMAT)
# ==========================================
MAPS_SEARCH_URL = "https://www.google.com/maps/search/{query}/@{lat},{lon},13z?hl={hl}"


def fetch_step1_pb_template(session, proxies=None) -> str:
    """Loads Google Maps' search page and returns the pb= template it uses.

    Google changes this payload format regularly, so we read the template
    Google itself just used instead of hardcoding a stale one.
    """
    url = MAPS_SEARCH_URL.format(
        query=quote(QUERY), lat=CENTER_LAT, lon=CENTER_LON, hl=HL
    )
    resp = session.get(
        url,
        headers={"accept-language": HEADERS["accept-language"]},
        proxies=proxies,
        timeout=30,
    )
    match = re.search(r'tbm=map&amp;[^"]*', resp.text)
    if not match:
        raise RuntimeError("Could not find the search pb= template in the Google Maps page.")
    query_string = html.unescape(match.group(0))
    return parse_qs(urlparse("/search?" + query_string).query)["pb"][0]


def build_step1_pb(template: str, offset: int, limit: int = 20) -> str:
    """Substitutes query, coordinates, altitude and pagination into the template."""
    pb = re.sub(r"^!1s[^!]*", "!1s" + quote(QUERY, safe=""), template)
    pb = re.sub(
        r"!1m3!1d[^!]+!2d[^!]+!3d[^!]+",
        f"!1m3!1d{ALTITUDE}!2d{CENTER_LON}!3d{CENTER_LAT}",
        pb,
        count=1,
    )
    pagination = f"!7i{limit}!8i{offset}!10b1" if offset else f"!7i{limit}!10b1"
    pb = re.sub(r"!7i\d+(?:!8i\d+)?!10b1", pagination, pb, count=1)
    return pb


# ==========================================
# 3. RESPONSE PARSERS (PBLite JSON)
# ==========================================
def parse_pblite(text: str) -> list:
    """Strips Google's anti-XSSI )]}' prefix and parses JSON."""
    if not text.startswith(")]}'"):
        raise ValueError(f"Blocked or invalid response (expected )]}}', got: {text[:120]!r})")
    clean_json = text.split("\n", 1)[1]
    return json.loads(clean_json)


def safe_get(obj, *path, default=None):
    for key in path:
        if isinstance(obj, list) and isinstance(key, int) and -len(obj) <= key < len(obj):
            obj = obj[key]
        else:
            return default
    return obj


def extract_details_from_place(place_arr: list) -> dict:
    """Extracts enriched place details from a search-result place array."""
    return {
        "name": safe_get(place_arr, 11),
        "full_address": safe_get(place_arr, 18),
        "rating": safe_get(place_arr, 4, 7),
        "review_count": safe_get(place_arr, 4, 8),
        "star_distribution_1_to_5": safe_get(place_arr, 175, 3),  # [1★, 2★, 3★, 4★, 5★]
        "phone": safe_get(place_arr, 178, 0, 0),
        "website": safe_get(place_arr, 7, 0),
        "hours": safe_get(place_arr, 34, 1),
        "price_range": safe_get(place_arr, 4, 2),
    }


def extract_places_from_step1(raw_data: list) -> list[dict]:
    """Extracts core info, details and (feature_id, lat, lon) from the search response."""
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
            "details": extract_details_from_place(place_arr),
        })
    return places


# ==========================================
# 4. MAIN PIPELINE
# ==========================================
def run_scraper():
    session = requests.Session(impersonate="chrome")
    proxies = {"http": PROXY_URL, "https": PROXY_URL} if PROXY_URL else None

    print("[Setup] Fetching current Google Maps pb= template...")
    template = fetch_step1_pb_template(session, proxies=proxies)

    seen_fids = set()
    discovered_places = []

    # --- STEP 1: Search & Paginate ---
    for page in range(MAX_PAGES):
        offset = page * 20
        print(f"[Step 1] Fetching search page {page + 1} (offset={offset})...")
        params = {
            "tbm": "map",
            "authuser": "0",
            "hl": HL,
            "gl": GL,
            "pb": build_step1_pb(template, offset),
            "q": QUERY,
        }
        resp = session.get(
            "https://www.google.com/search",
            params=params,
            headers=HEADERS,
            cookies=COOKIES,
            proxies=proxies,
            timeout=20,
        )
        raw_step1 = parse_pblite(resp.text)
        batch = extract_places_from_step1(raw_step1)

        if not batch:
            print("[Step 1] No more results returned.")
            break

        for p in batch:
            if p["feature_id"] not in seen_fids:
                seen_fids.add(p["feature_id"])
                discovered_places.append(p)

        time.sleep(random.uniform(*DELAY_RANGE))

    print(f"[Step 1] Collected {len(discovered_places)} unique places.\n")

    with open("cafes_output.json", "w", encoding="utf-8") as f:
        json.dump(discovered_places, f, indent=2, ensure_ascii=False)

    print(f"\nDone! Saved {len(discovered_places)} enriched cafes to cafes_output.json")


if __name__ == "__main__":
    run_scraper()
