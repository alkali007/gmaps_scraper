"""Helpers shared by the step handlers."""

import json
import random
import time

from curl_cffi import requests

from handler import config


def make_session():
    return requests.Session(impersonate="chrome")


def get_proxies():
    if config.PROXY_URL:
        return {"http": config.PROXY_URL, "https": config.PROXY_URL}
    return None


def polite_sleep():
    time.sleep(random.uniform(*config.DELAY_RANGE))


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


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    print(f"         -> Saved {len(data)} records to {path}")
    return path


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)
