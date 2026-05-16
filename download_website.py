#!/usr/bin/env python3
"""
PiKids Website Downloader
Lädt eine einzelne Website herunter und cached sie lokal.
Usage: python3 download_website.py <URL>
"""
import sys, hashlib, time
from pathlib import Path
import requests

CACHE_DIR = Path.home() / ".cache" / "pikids" / "scrapes"
CACHE_DIR.mkdir(parents=True, exist_ok=True)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux armv7l) AppleWebKit/537.36 (KHTML,like Gecko) Chrome/120.0.0.0 Safari/537.36"
}
TIMEOUT = 15

def download(url):
    if not url.startswith("http"):
        url = "https://" + url
    key = hashlib.sha256(url.encode()).hexdigest()[:16]
    cache = CACHE_DIR / f"{key}.html"

    if cache.exists():
        print(f"✅ Cache-Hit: {cache}")
        return cache.read_text(encoding="utf-8", errors="ignore")

    print(f"⬇ Downloading {url} ...")
    try:
        resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT, allow_redirects=True)
        resp.raise_for_status()
        html = resp.text
        cache.write_text(html, encoding="utf-8")
        print(f"✅ Gespeichert: {cache} ({len(html)} Bytes)")
        return html
    except requests.RequestException as e:
        print(f"❌ Fehler: {e}")
        sys.exit(1)

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python3 download_website.py <URL>")
        sys.exit(1)
    download(sys.argv[1])
