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
CENTER_LON = 106.72195         # Your target longitude
ALTITUDE = 31732.55004902747   # Zoom distance (~31.7 km camera altitude)
HL = "id"                      # Language ("id" or "en")
GL = "id"                      # Country ("id")
MAX_PAGES = 3                  # 20 results per page (Google caps ~8-9 pages)
DELAY_RANGE = (1.5, 3.0)       # Polite delay between requests (seconds)

# Step 2 Controls
ENABLE_STEP2 = True            # Set False to run Step 1 only
STEP2_MAX_PLACES = 10          # Limit for testing (set None to enrich ALL Step 1 cafes)
DEBUG_SAVE_STEP2_SAMPLE = True # Saves 1st cafe's raw darray[6] so you can inspect extra indices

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
# 2. LIVE pb= TEMPLATE FETCHERS (STEP 1 & 2)
# ==========================================
MAPS_SEARCH_URL = "https://www.google.com/maps/search/{query}/@{lat},{lon},13z?hl={hl}"
MAPS_CID_URL = "https://www.google.com/maps?cid={cid}&hl={hl}&gl={gl}"

# Cleaned fallback from your 2nd cURL (!1m21 -> !1m14 with Eskopi-specific tokens removed)
FALLBACK_STEP2_PB = (
    "!1m14!1s0x2e69f781599d42ad%3A0xbf206b024e0e902b"
    "!3m9!1m3!1d26485.498551546574!2d106.7423304!3d-6.1806631!2m0!3m2!1i1024!2i768!4f13.1"
    "!4m2!3d-6.1806631!4d106.7423304"
    "!12m4!2m3!1i360!2i120!4i8"
    "!13m57!2m2!1i203!2i100!3m2!2i4!5b1!6m6!1m2!1i86!2i86!1m2!1i408!2i240"
    "!7m33!1m3!1e1!2b0!3e3!1m3!1e2!2b1!3e2!1m3!1e2!2b0!3e3!1m3!1e8!2b0!3e3"
    "!1m3!1e10!2b0!3e3!1m3!1e10!2b1!3e2!1m3!1e10!2b0!3e4!1m3!1e9!2b1!3e2!2b1!9b0"
    "!15m8!1m7!1m2!1m1!1e2!2m2!1i195!2i195!3i20"
    "!15m112!1m29!4e2!13m9!2b1!3b1!4b1!6i1!8b1!9b1!14b1!20b1!25b1"
    "!18m17!3b1!4b1!5b1!6b1!9b1!13b1!14b1!17b1!20b1!21b1!22b1!30b1!32b1!33m1!1b1!34b1!36e2"
    "!10m1!8e3!11m1!3e1!17b1!20m2!1e3!1e6!24b1!25b1!26b1!27b1!29b1!30m1!2b1!36b1!37b1"
    "!39m3!2m2!2i1!3i1!43b1!52b1!54m1!1b1!55b1!56m1!1b1!61m2!1m1!1e1!65m5!3m4!1m3!1m2!1i224!2i298"
    "!72m22!1m8!2b1!5b1!7b1!12m4!1b1!2b1!4m1!1e1!4b1"
    "!8m10!1m6!4m1!1e1!4m1!1e3!4m1!1e4!3sother_user_google_review_posts__and__hotel_and_vr_partner_review_posts!6m1!1e1!9b1"
    "!89b1!90m2!1m1!1e2!98m4!1b1!2b1!3b1!6b0!103b1!113b1!114m3!1b1!2m1!1b1!117b1!122m1!1b1!126b1!127b1!128m1!1b1"
    "!21m0!22m2!1e81!8e4!29m0!30m6!3b1!6m1!2b1!7m1!2b1!9b1!34m3!7b1!10b1!14b1!37i807"
)


def fetch_step1_pb_template(session, proxies=None) -> str:
    """Loads Google Maps' search page and returns the live Step 1 pb= template."""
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


def fetch_step2_pb_template(session, feature_id: str, proxies=None) -> str:
    """Loads a single place page by CID to grab Google's live /maps/preview/place pb= template."""
    try:
        cid = int(feature_id.split(":")[1], 16)
        url = MAPS_CID_URL.format(cid=cid, hl=HL, gl=GL)
        resp = session.get(
            url,
            headers={"accept-language": HEADERS["accept-language"]},
            proxies=proxies,
            timeout=30,
        )
        match = re.search(r'/maps/preview/place\?[^"]*', resp.text)
        if match:
            raw_url = match.group(0).replace("\\u0026", "&").replace("\\u0021", "!")
            query_string = html.unescape(raw_url)
            pb_vals = parse_qs(urlparse(query_string).query).get("pb")
            if pb_vals:
                print("[Setup] Extracted live Step 2 pb= template from Maps CID page.")
                return pb_vals[0]
    except Exception as exc:
        print(f"[Setup] Live Step 2 template fetch failed ({exc}); using fallback pb=.")

    print("[Setup] Using fallback Step 2 pb= template from captured cURL.")
    return FALLBACK_STEP2_PB


def build_step1_pb(template: str, offset: int, limit: int = 20) -> str:
    """Substitutes query, coordinates, altitude and pagination into Step 1 template."""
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


def build_step2_pb(template: str, feature_id: str, lat: float, lon: float) -> str:
    """Substitutes feature_id and coordinates from Step 1 into Step 2 template."""
    fid_encoded = quote(feature_id, safe="")
    # Replace the template's original feature_id everywhere it appears
    fid_match = re.search(r"!1s(0x[0-9a-fA-F]+(?:%3A|:)0x[0-9a-fA-F]+)", template)
    if fid_match:
        old_fid_raw = fid_match.group(1)
        pb = template.replace(old_fid_raw, fid_encoded)
    else:
        pb = re.sub(r"!1s[^!]+", f"!1s{fid_encoded}", template, count=1)

    pb = re.sub(
        r"!1m3!1d[^!]+!2d[^!]+!3d[^!]+",
        f"!1m3!1d26485.498551546574!2d{lon}!3d{lat}",
        pb,
        count=1,
    )
    pb = re.sub(
        r"!4m2!3d[^!]+!4d[^!]+",
        f"!4m2!3d{lat}!4d{lon}",
        pb,
        count=1,
    )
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


def extract_places_from_step1(raw_data: list) -> list[dict]:
    """Extracts core info and (feature_id, lat, lon) needed to drive Step 2."""
    places = []
    fid_pattern = re.compile(r"^0x[0-9a-fA-F]+:0x[0-9a-fA-F]+$")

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


def extract_amenities(darray: list) -> list[dict]:
    """Extracts amenity groups (e.g., Wi-Fi, Atmosphere, Offerings) from darray[100][1]."""
    groups = []
    raw_groups = safe_get(darray, 100, 1, default=[])
    if not isinstance(raw_groups, list):
        return groups

    for group in raw_groups:
        group_name = safe_get(group, 1)
        items = []
        for item in safe_get(group, 2, default=[]):
            label = safe_get(item, 1)
            available = safe_get(item, 2, 1, 0, 0)
            if label:
                items.append({"label": label, "available": available == 1})
        if group_name and items:
            groups.append({"group": group_name, "items": items})
    return groups


def extract_top_reviews(darray: list) -> list[dict]:
    """Extracts top preview reviews returned inside /maps/preview/place."""
    reviews = []
    # Google places preview reviews under [175][9][0][0] or [52][0] depending on variant
    candidates = safe_get(darray, 175, 9, 0, 0) or safe_get(darray, 52, 0) or []
    if not isinstance(candidates, list):
        return reviews

    for r in candidates:
        # Handle both legacy [author, text...] and newer nested [[review_id, ...]] layouts
        author = safe_get(r, 0, 1, 4, 5, 0) or safe_get(r, 0, 1)
        rating = safe_get(r, 0, 2, 0, 0) or safe_get(r, 4)
        text = safe_get(r, 0, 2, 15, 0, 0) or safe_get(r, 3)
        relative_time = safe_get(r, 0, 1, 6) or safe_get(r, 1)
        if text or rating:
            reviews.append({
                "author": author,
                "rating": rating,
                "time": relative_time,
                "text": text,
            })
    return reviews


def extract_details_from_step2(raw_data: list) -> dict:
    """Extracts enriched place details from /maps/preview/place (root index [6])."""
    d = safe_get(raw_data, 6, default=[])
    if not d:
        return {}

    # Format weekly hours cleanly if present
    raw_hours = safe_get(d, 34, 1, default=[])
    hours = [
        {"day": safe_get(h, 0), "times": safe_get(h, 1, default=[])}
        for h in raw_hours
        if isinstance(h, list) and safe_get(h, 0)
    ]

    return {
        "full_address": safe_get(d, 18),
        "rating": safe_get(d, 4, 7),
        "review_count": safe_get(d, 4, 8),
        "price_range": safe_get(d, 4, 2) or safe_get(d, 4, 10),
        "star_distribution_1_to_5": safe_get(d, 175, 3) or safe_get(d, 52, 3),
        "phone": safe_get(d, 178, 0, 0),
        "website": safe_get(d, 7, 0),
        "hours": hours or None,
        "amenities": extract_amenities(d),
        "top_reviews": extract_top_reviews(d),
    }


# ==========================================
# 4. MAIN PIPELINE (STEP 1 -> STEP 2)
# ==========================================
def run_scraper():
    session = requests.Session(impersonate="chrome")
    proxies = {"http": PROXY_URL, "https": PROXY_URL} if PROXY_URL else None

    print("[Setup] Fetching current Google Maps Step 1 pb= template...")
    step1_template = fetch_step1_pb_template(session, proxies=proxies)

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
            "pb": build_step1_pb(step1_template, offset),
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

    # --- STEP 2: Enrich via /maps/preview/place ---
    if ENABLE_STEP2 and discovered_places:
        step2_template = fetch_step2_pb_template(
            session, discovered_places[0]["feature_id"], proxies=proxies
        )
        targets = discovered_places[:STEP2_MAX_PLACES] if STEP2_MAX_PLACES else discovered_places

        for idx, place in enumerate(targets, start=1):
            print(f"[Step 2] ({idx}/{len(targets)}) Enriching: {place['name']}...")
            params = {
                "authuser": "0",
                "hl": HL,
                "gl": GL,
                "pb": build_step2_pb(step2_template, place["feature_id"], place["lat"], place["lon"]),
            }
            resp = session.get(
                "https://www.google.com/maps/preview/place",
                params=params,
                headers=HEADERS,
                cookies=COOKIES,
                proxies=proxies,
                timeout=20,
            )
            raw_step2 = parse_pblite(resp.text)

            if DEBUG_SAVE_STEP2_SAMPLE and idx == 1:
                with open("sample_step2_darray.json", "w", encoding="utf-8") as sf:
                    json.dump(safe_get(raw_step2, 6), sf, indent=2, ensure_ascii=False)
                print("         -> Saved 1st cafe raw darray to sample_step2_darray.json")

            place["details"] = extract_details_from_step2(raw_step2)
            time.sleep(random.uniform(*DELAY_RANGE))

    with open("cafes_output.json", "w", encoding="utf-8") as f:
        json.dump(discovered_places, f, indent=2, ensure_ascii=False)

    print(f"\nDone! Saved {len(discovered_places)} cafes to cafes_output.json")


if __name__ == "__main__":
    run_scraper()