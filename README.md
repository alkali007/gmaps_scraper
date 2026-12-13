# Cafe scraper

Scrapes cafes around a map center from Google Maps in three steps, each writing its own JSON:

| Step | Handler | Output | What it does |
|------|---------|--------|--------------|
| 1 | `handler/step1_search.py` | `output/step1_places.json` | Searches Google Maps and paginates places |
| 2 | `handler/step2_details.py` | `output/step2_details.json` | Fetches details (hours, phone, website, rating) from the Maps embed page |
| 3 | `handler/step3_reviews.py` | `output/step3_reviews.json` | Fetches reviews via `GetLocalBoqProxy` |

`main.py` is the entrance.

## Local setup

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Run

```powershell
.\.venv\Scripts\python.exe main.py            # all steps
.\.venv\Scripts\python.exe main.py --step 1   # search only
.\.venv\Scripts\python.exe main.py --step 2   # details only (reads step 1 output)
.\.venv\Scripts\python.exe main.py --step 3   # reviews only (reads step 2 output)
```

Tune everything in `handler/config.py` (query, center, pages, delays, limits).

## GitHub Actions

The workflow is `.github/workflows/scraper.yml`. It runs on manual dispatch, on push to `main`/`master`, and daily at 01:00 UTC. It uploads `output/*.json` as an artifact and commits them back to the repo.

### Deploy

```powershell
git init
git add .
git commit -m "Cafe scraper"
git branch -M main
git remote add origin https://github.com/alkali007/gmaps_scraper.git
git push -u origin main
```

Then open the repo's **Actions** tab and run the **Cafe scraper** workflow, or wait for the schedule.

### Optional secrets

GitHub Actions runners use datacenter IPs, so Google may block or throttle them. Under **Settings > Secrets and variables > Actions** add:

| Secret | Example | Purpose |
|--------|---------|---------|
| `GMAPS_PROXY_URL` | `http://user:pass@host:port` | Residential proxy |
| `GMAPS_COOKIES` | `{"NID":"...","AEC":"..."}` | Browser cookies as JSON |

Both are optional; the workflow passes them to `handler/config.py` as environment variables.
