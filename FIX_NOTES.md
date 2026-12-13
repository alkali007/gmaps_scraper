# Why `gmaps_scraper.py` now works

This document explains what was broken, what was changed, and why the new version works.

---

## Summary

| # | Problem | Fix |
|---|---------|-----|
| 1 | `curl_cffi` was not installed | Created `.venv` and installed it |
| 2 | Syntax error in an f-string | Escaped the `}` |
| 3 | Hardcoded Google `pb=` payloads are outdated | Fetch Google's current template at runtime |
| 4 | Google moved the results in the JSON response | Read results from the new location (with old fallback) |
| 5 | Google needs `accept-encoding: gzip` | Added the header |
| 6 | The Step 2 details endpoint returns nothing usable | Extract details from the Step 1 data, which already contains them |

Result: `60` unique cafes scraped over 3 pages and saved to `cafes_output.json`.

---

## 0. The environment

**Before:** the script imports `curl_cffi`, but it was not installed for the system Python.

```text
ModuleNotFoundError: No module named 'curl_cffi'
```

**After:** a project-local virtual environment exists in `.venv`.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install curl_cffi
```

Run the script with the venv's interpreter:

```powershell
.\.venv\Scripts\python.exe gmaps_scraper.py
```

---

## 1. Syntax error in `parse_pblite`

**Before:**

```python
raise ValueError(f"Blocked or invalid response (expected )]}', got: {text[:120]!r})")
```

Python's f-string parser treats a single `}` as the end of a replacement field, so this line
does not compile: `SyntaxError: f-string: single '}' is not allowed`.

**After:**

```python
raise ValueError(f"Blocked or invalid response (expected )]}}', got: {text[:120]!r})")
```

In an f-string, `}}` renders as a literal `}`. The message still reads `expected )]}'`.

---

## 2. The `pb=` payload was stale

### What is `pb`?

Google Maps talks to `https://www.google.com/search?tbm=map&pb=...`. The `pb` value is a
long, URL-encoded, protobuf-like blob that describes the query, the map viewport, the zoom
level, pagination, and dozens of feature flags. Google changes its structure from time to
time.

### Before

The script contained a template captured from an old cURL request:

```python
def build_step1_pb(query_lat, query_lon, altitude, offset, limit=20):
    return (
        f"!4m8!1m3!1d{altitude}!2d{query_lon}!3d{query_lat}!3m2!1i1024!2i768!4f13.1"
        f"!7i{limit}!8i{offset}!10b1"
        "!12m58!1m5!18b1!30b1!31m1!1b1!34e1!..."   # long hardcoded template
    )
```

That payload no longer matches what Google expects, so Google answered with valid JSON
that contained **zero places** (`raw[0][1]` had only one metadata entry).

### After

The script loads Google Maps' search page and reads the exact `pb=` Google itself is using
right now:

```python
MAPS_SEARCH_URL = "https://www.google.com/maps/search/{query}/@{lat},{lon},13z?hl={hl}"

def fetch_step1_pb_template(session, proxies=None) -> str:
    url = MAPS_SEARCH_URL.format(query=quote(QUERY), lat=CENTER_LAT, lon=CENTER_LON, hl=HL)
    resp = session.get(url, headers={"accept-language": HEADERS["accept-language"]}, ...)
    match = re.search(r'tbm=map&amp;[^"]*', resp.text)
    query_string = html.unescape(match.group(0))
    return parse_qs(urlparse("/search?" + query_string).query)["pb"][0]


def build_step1_pb(template: str, offset: int, limit: int = 20) -> str:
    pb = re.sub(r"^!1s[^!]*", "!1s" + quote(QUERY, safe=""), template)          # query
    pb = re.sub(r"!1m3!1d[^!]+!2d[^!]+!3d[^!]+",
                f"!1m3!1d{ALTITUDE}!2d{CENTER_LON}!3d{CENTER_LAT}", pb, count=1)  # position
    pagination = f"!7i{limit}!8i{offset}!10b1" if offset else f"!7i{limit}!10b1"
    pb = re.sub(r"!7i\d+(?:!8i\d+)?!10b1", pagination, pb, count=1)             # page
    return pb
```

Key differences in the current template:

- It starts with `!1s{query}` (the query is embedded in `pb`, not only in `q=`).
- Many internal counters changed (for example `!12m58`, `!6m28`, `!20m57`).
- It contains session tokens (the `!22m5!1s...` block). Removing that block made Google
  return an HTML block page, so it must be kept. Fetching the template in the same session
  guarantees the tokens belong to that session.
- Pagination is done by inserting `!8i{offset}` after `!7i20`.

**Why it works now:** the payload is no longer a stale snapshot. It is always the format
Google itself currently uses, with only the query, coordinates, altitude, and offset swapped.

---

## 3. Google moved the results in the JSON response

### Before

The parser assumed the place list was at `raw[0][1]` and each place array at `entry[14]`:

```python
entries = safe_get(raw_data, 0, 1, default=[])
for entry in entries[1:]:
    place_arr = safe_get(entry, 14)
```

In the current response, `raw[0][1]` contains only one metadata entry, so this found 0 places
even when Google returned 20.

### After

A recursive scan of the response for feature-id strings (`0x...:0x...`) showed the places
now live at `raw[64]`, and each place array at `entry[1]`:

```python
entries = safe_get(raw_data, 64)
if isinstance(entries, list):
    place_arrays = (safe_get(entry, 1) for entry in entries)
else:                                     # fallback for the old layout
    entries = safe_get(raw_data, 0, 1, default=[])
    place_arrays = (safe_get(entry, 14) for entry in entries[1:])
```

**Why it works now:** it reads the current location first and still supports the old layout.

---

## 4. Missing `accept-encoding` header

**Before:**

```python
HEADERS = {
    "accept": "*/*",
    "accept-language": "en-US,en;q=0.9",
    ...
}
```

Without an explicit encoding, responses were sometimes tiny, and sometimes came back as
undecodable binary.

**After:**

```python
HEADERS = {
    "accept": "*/*",
    "accept-language": "en-US,en;q=0.9",
    "accept-encoding": "gzip",
    ...
}
```

With `gzip`, the same request returned a full ~226 KB JSON response containing all 20 places.

---

## 5. Step 2 (`/maps/preview/place`) no longer returns details

### Before

The script made a second request per place:

```python
raw_step2 = parse_pblite(resp.text)
details = extract_details_from_step2(raw_step2)   # reads root index [6]
```

With the old payload, the endpoint now returns only a viewport and config data. Root index
`[6]` holds two short strings, not a place. Every detail came back `None`:

```python
{'name': None, 'full_address': None, 'rating': None, 'phone': None, 'website': None, ...}
```

### After

The Step 1 search results already contain those fields inside each place array, so the
script extracts them from there and skips the second request entirely:

```python
def extract_details_from_place(place_arr: list) -> dict:
    return {
        "name": safe_get(place_arr, 11),
        "full_address": safe_get(place_arr, 18),
        "rating": safe_get(place_arr, 4, 7),
        "review_count": safe_get(place_arr, 4, 8),
        "star_distribution_1_to_5": safe_get(place_arr, 175, 3),
        "phone": safe_get(place_arr, 178, 0, 0),
        "website": safe_get(place_arr, 7, 0),
        "hours": safe_get(place_arr, 34, 1),
        "price_range": safe_get(place_arr, 4, 2),
    }
```

Field coverage in the last run (60 places):

| Field | Filled |
|-------|--------|
| rating | 59 |
| review_count | 59 |
| phone | 48 |
| website | 26 |
| hours | 0 |
| price_range | 0 |

`hours` and `price_range` are empty because Google's search results do not include them;
they only appear on the full place page. Everything else the old Step 2 tried to fetch is
available.

**Why it works now:** it uses data that is already in the response instead of a fragile
second endpoint whose payload format is unknown.

---

## Final flow

```text
1. Load Google Maps search page  ->  extract current pb template
2. For each page (offset 0, 20, 40):
     build pb with query/coords/offset
     GET google.com/search?tbm=map&pb=...
     parse )]}' JSON
     read places from root[64]
     extract core fields + details
     dedupe by feature_id
3. Save everything to cafes_output.json
```

## Verify the output

```powershell
.\.venv\Scripts\python.exe -c "import json; d = json.load(open('cafes_output.json', encoding='utf-8')); print(len(d), 'places'); print(d[0]['name'], '|', d[0]['details']['phone'], '|', d[0]['details']['website'])"
```
