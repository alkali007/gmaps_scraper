"""Entry point for the cafe scraper.

Usage:
    python main.py              # run step 1 (search), step 2 (details), step 3 (reviews)
    python main.py --step 1     # run step 1 only
    python main.py --step 2     # run step 2 only (reads output/step1_places.json)
    python main.py --step 3     # run step 3 only (reads output/step2_details.json)
"""

import argparse

from handler import step1_search, step2_details, step3_reviews


def main():
    parser = argparse.ArgumentParser(description="Scrape cafes from Google Maps.")
    parser.add_argument(
        "--step",
        choices=["1", "2", "3", "all"],
        default="all",
        help="Which step to run (default: all).",
    )
    args = parser.parse_args()

    places = None
    if args.step in ("1", "all"):
        places = step1_search.run()
    if args.step in ("2", "all"):
        places = step2_details.run(places)
    if args.step in ("3", "all"):
        step3_reviews.run(places)


if __name__ == "__main__":
    main()
