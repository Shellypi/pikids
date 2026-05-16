#!/usr/bin/env python3
"""
PiKids Image Extractor
Extrahiert alle Bild-URLs aus einer gecachten HTML-Datei.
Usage: python3 extract_images.py <cache_file.html>
"""
import sys
from pathlib import Path
from urllib.parse import urljoin
from bs4 import BeautifulSoup

def extract(html_path):
    path = Path(html_path)
    if not path.exists():
        # Try cache dir
        path = Path.home() / ".cache" / "pikids" / "scrapes" / html_path
        if not path.exists():
            print(f"❌ Datei nicht gefunden: {html_path}")
            sys.exit(1)

    html = path.read_text(encoding="utf-8", errors="ignore")
    soup = BeautifulSoup(html, "html.parser")

    # Extract base URL from meta or title etc — simplistic: use filename hash
    # Better: try to infer from og:url or canonical
    base = ""
    og_url = None
    for tag in soup.find_all("meta", property="og:url"):
        og_url = tag.get("content")
    if not og_url:
        for tag in soup.find_all("link", rel="canonical"):
            og_url = tag.get("href")
    if og_url:
        base = og_url

    images = []
    seen = set()

    # 1. OpenGraph / Twitter
    for meta in soup.find_all("meta"):
        prop = (meta.get("property", "") + meta.get("name", "")).lower()
        if "image" in prop:
            val = meta.get("content", "")
            if val and val.startswith("http") and val not in seen:
                seen.add(val)
                images.append(("og/twitter", val))

    # 2. <img> tags in article/main/content
    for container in soup.select("article, main, .content, #content"):
        for img in container.find_all("img"):
            src = img.get("data-src") or img.get("src")
            if not src:
                continue
            src = urljoin(base or "", src)
            if src.startswith("data:"):
                continue
            if any(b in src.lower() for b in ("logo", "icon", "banner", "avatar", "sprite", "emoji", "placeholder")):
                continue
            if src not in seen:
                seen.add(src)
                images.append(("page", src))

    if not images:
        # Fallback: any <img>
        for img in soup.find_all("img"):
            src = img.get("data-src") or img.get("src")
            if src:
                src = urljoin(base or "", src)
                if src not in seen and not src.startswith("data:"):
                    seen.add(src)
                    images.append(("fallback", src))

    print(f"\n🖼  {len(images)} Bilder gefunden:\n")
    for src_type, url in images[:20]:
        print(f"  [{src_type:12s}] {url[:120]}")
    if len(images) > 20:
        print(f"  ... und {len(images) - 20} weitere")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python3 extract_images.py <cache_file.html>")
        sys.exit(1)
    extract(sys.argv[1])
