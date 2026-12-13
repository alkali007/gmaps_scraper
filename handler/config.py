"""Shared configuration for every handler."""

import json
import os
from pathlib import Path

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

# Step 2 controls
STEP2_MAX_PLACES = None       # None = enrich ALL step 1 places; set an int for testing

# Step 3 controls (reviews)
STEP3_MAX_PLACES = 5         # None = scrape reviews for ALL places; int for testing
STEP3_REVIEW_SORT = 1        # 1=Relevant, 2=Newest, 3=Highest rating, 4=Lowest rating
STEP3_MAX_REVIEW_PAGES = 5   # 10 reviews/page -> 5 pages = up to 50 reviews per place
STEP3_DEBUG_SAMPLE = True    # Save 1st raw BOQ response to output/ for inspection

# Optional: Only needed if your IP gets blocked/throttled.
# Locally you can hardcode them; in GitHub Actions they come from repository secrets.
PROXY_URL = os.getenv("GMAPS_PROXY_URL") or None  # e.g. "http://user:pass@host:port"
COOKIES = json.loads(os.getenv("GMAPS_COOKIES") or "{}")  # e.g. {"NID": "...", "AEC": "..."}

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
# 2. ENDPOINTS
# ==========================================
MAPS_SEARCH_URL = "https://www.google.com/maps/search/{query}/@{lat},{lon},13z?hl={hl}"
MAPS_EMBED_URL = "https://www.google.com/maps?q={query}&output=embed&hl={hl}"

# ==========================================
# 3. OUTPUT FILES (one per step)
# ==========================================
BASE_DIR = Path(__file__).resolve().parent.parent
OUTPUT_DIR = BASE_DIR / "output"
STEP1_OUTPUT = OUTPUT_DIR / "step1_places.json"
STEP2_OUTPUT = OUTPUT_DIR / "step2_details.json"
STEP3_OUTPUT = OUTPUT_DIR / "step3_reviews.json"
STEP3_DEBUG_SAMPLE_FILE = OUTPUT_DIR / "sample_boq_response.txt"
