#!/usr/bin/env python3
"""
PiKids Website Scraper
Scrapet Bilder + Beschreibungen von place-Websites und speichert sie lokal.
Erweitert die DB um place_images (Multi-Bild) und populiert descriptions.
"""
import os, re, sqlite3, json, time, hashlib
from pathlib import Path
from urllib.parse import urljoin, urlparse
import requests
from bs4 import BeautifulSoup

DB_PATH = Path(__file__).parent / "pikids.db"
CACHE_DIR = Path.home() / ".cache" / "pikids" / "scrapes"
CACHE_DIR.mkdir(parents=True, exist_ok=True)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux armv7l) AppleWebKit/537.36 (KHTML,like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

TIMEOUT = 8
DELAY = 1.0  # Pi3-Freundlich
MIN_DESC_LEN = 40  # Ignoriere zu kurze Platzhalter

def get_db():
    db = sqlite3.connect(str(DB_PATH))
    db.row_factory = sqlite3.Row
    return db

def fetch_page(url):
    """Fetch HTML mit lokalem Cache."""
    key = hashlib.sha256(url.encode()).hexdigest()[:16]
    cache = CACHE_DIR / f"{key}.html"
    if cache.exists():
        return cache.read_text(encoding="utf-8", errors="ignore")
    try:
        if not url.startswith("http"):
            url = "https://" + url
        resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT, allow_redirects=True)
        resp.raise_for_status()
        html = resp.text
        cache.write_text(html, encoding="utf-8")
        time.sleep(DELAY)
        return html
    except Exception as e:
        print(f" ⚠ Fehler bei {url}: {e}")
        return None

def extract_meta(soup, keys):
    """Verschiedene <meta-Attribut-Kombis ausprobieren"""
    for key in keys:
        for tag in ("property", "name"):
            el = soup.find("meta", attrs={tag: key})
            if el and el.get("content"):
                return el["content"].strip()
    return None

def extract_images(soup, base_url):
    """Sammle Bilder aus og:image, twitter:image, <img> innerhalb article/main."""
    images = []
    seen = set()

    # 1. og + twitter images
    for key in ("og:image", "og:image:url", "og:image:secure_url",
                "twitter:image", "twitter:image:src"):
        for tag in ("property", "name"):
            el = soup.find("meta", attrs={tag: key})
            if el and el.get("content"):
                img = el["content"].strip()
                if img and img not in seen and img.startswith("http"):
                    seen.add(img)
                    images.append({"url": img, "source": "opengraph"})


    # 2. article/main imgs — max 3, dann stop
    for container in soup.select("article, main, .content, #content, .main-content"):
        for img in container.find_all("img"):
            src = img.get("data-src") or img.get("src")
            if not src:
                continue
            src = urljoin(base_url, src)
            parsed = urlparse(src)
            if parsed.path.endswith((".svg", ".gif", ".ico")):
                continue
            if any(s in src.lower() for s in ("logo", "icon", "banner", "avatar", "sprite", "emoji", "placeholder")):
                continue
            if src not in seen and len(images) < 10:
                seen.add(src)
                images.append({"url": src, "source": "page", "alt": img.get("alt", "")})
            if len(images) >= 10:
                break
        if len(images) >= 10:
            break

    return images

def extract_description(soup, default=""):
    """Extrahiere sinnvolle Beschreibung."""
    # A. Meta tags
    desc = extract_meta(soup, ["og:description", "twitter:description", "description"])
    if desc and len(desc) > MIN_DESC_LEN and "keyword" not in desc.lower():
        return desc

    # B. Erster passender Absatz im content
    for container in soup.select("article, main, .content, #content, section"):
        for p in container.find_all("p"):
            text = " ".join(p.get_text().split())
            if len(text) > MIN_DESC_LEN and not any(b in text.lower() for b in (
                "cookie", "datenschutz", "impressum", "" + "navigation", "menü",
                "willkommen", "home", "sitemap",
            )):
                return text

    return default

def is_placeholder(desc):
    if not desc:
        return True
    d = desc.lower()
    return any(p in d for p in (
        "zoo in deutschland", "museum in deutschland", "burgruine in deutschland",
        "schloss in deutschland", "park in deutschland", "garten in deutschland",
        "tierpark mit verschiedenen tieren", "ein museum mit interessanten",
        "museum mit spannenden ausstellungen", "heimatmuseum:", "stadtmuseum:",
        "burgruine in deutschland", "wildpark in bad kissingen")) or len(desc) < 20

def process_place(row):
    """Scrape eine Location. Gibt (description, [images]) zurück."""
    website = row["website"]
    name = row["name"]
    if not website:
        print(f" ⏭ {name}: Keine Website")
        return None, []

    print(f" ⬇ Scraping {name} ({website})")
    html = fetch_page(website)
    if not html:
        return None, []

    soup = BeautifulSoup(html, "html.parser")

    description = extract_description(soup, default="").strip()
    images = extract_images(soup, website)

    # Nur gute descriptions behalten
    if is_placeholder(description):
        description = ""

    if description:
        print(f"   📝 Beschreibung: {description[:80]}...")
    if images:
        print(f"   🖼  {len(images)} Bilder gefunden")

    return description, images

def setup_db():
    """Erweitere DB-Schema um place_images Tabelle."""
    db = get_db()
    c = db.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS place_images (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            place_id INTEGER NOT NULL,
            image_url TEXT NOT NULL,
            alt_text TEXT,
            source TEXT DEFAULT 'page',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (place_id) REFERENCES places(id)
        )
    """)
    # Index
    c.execute("CREATE INDEX IF NOT EXISTS idx_place_images_place_id ON place_images(place_id)")
    db.commit()
    db.close()

def run():
    setup_db()
    db = get_db()
    c = db.cursor()

    # Lade places mit Website aber fehlendem Bild oder Platzhalter-Description
    c.execute("""
        SELECT id, name, website, description, image_url
        FROM places
        WHERE website IS NOT NULL AND website != ''
        ORDER BY id
    """)
    rows = [dict(r) for r in c.fetchall()]
    print(f"\n📊 {len(rows)} Orte haben eine Website\n")

    updated_desc = 0
    updated_images = 0
    skipped = 0

    for row in rows:
        name = row["name"]
        desc, images = process_place(row)

        if not desc and not images:
            skipped += 1
            continue

        # Update description wenn sinnvoll
        if desc and is_placeholder(row["description"]):
            c.execute("UPDATE places SET description = ? WHERE id = ?", (desc, row["id"]))
            updated_desc += 1

        # Speichere Bilder in place_images
        for img in images:
            # Nur wenn noch nicht vorhanden (dedup)
            c.execute(
                "SELECT 1 FROM place_images WHERE place_id = ? AND image_url = ?",
                (row["id"], img["url"])
            )
            if c.fetchone():
                continue
            c.execute(
                "INSERT INTO place_images (place_id, image_url, alt_text, source) VALUES (?, ?, ?, ?)",
                (row["id"], img["url"], img.get("alt", ""), img.get("source", "page"))
            )
            updated_images += 1

        db.commit()

    db.close()
    print(f"\n{'='*50}")
    print(f"✅ Fertig: {updated_desc} Beschreibungen, {updated_images} Bilder")
    print(f"   Übersprungen: {skipped} Orte ohne Ergebnis")

if __name__ == "__main__":
    run()
