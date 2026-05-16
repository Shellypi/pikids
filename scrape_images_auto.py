#!/usr/bin/env python3
"""
PiKids Auto Image Scraper 🦞🖼
Vollautomatisiert: Scrapet Bilder für ALLE POIs mit Website,
wählt das größte Bild als Titelbild (via HEAD-Request),
speichert alle Bilder in die Gallery (place_images).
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
HEAD_TIMEOUT = 5
DELAY = 0.8
MIN_DESC_LEN = 40

def get_db():
    db = sqlite3.connect(str(DB_PATH))
    db.row_factory = sqlite3.Row
    return db

def fetch_page(url):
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
        print(f"  ⚠ Fetch-Fehler {url}: {e}")
        return None

def get_image_size(url):
    """HEAD request to get image size. Returns bytes or 0."""
    try:
        if not url.startswith("http"):
            return 0
        r = requests.head(url, headers=HEADERS, timeout=HEAD_TIMEOUT, allow_redirects=True)
        if r.status_code == 200:
            cl = r.headers.get("Content-Length")
            if cl:
                return int(cl)
        # Fallback: GET but only first chunk to check
        r2 = requests.get(url, headers=HEADERS, timeout=HEAD_TIMEOUT, stream=True)
        if r2.status_code == 200:
            cl = r2.headers.get("Content-Length")
            if cl:
                return int(cl)
            # Try reading a bit to estimate
            data = b""
            for chunk in r2.iter_content(chunk_size=8192):
                data += chunk
                if len(data) > 8192:
                    break
            return len(data)
    except Exception:
        pass
    return 0

def extract_meta(soup, keys):
    for key in keys:
        for tag in ("property", "name"):
            el = soup.find("meta", attrs={tag: key})
            if el and el.get("content"):
                return el["content"].strip()
    return None

def is_trash_url(url):
    """Filtert Layout-Icons, Social-Media-Logos und Navigations-Grafiken."""
    return any(s in url.lower() for s in (
        "logo", "icon", "banner", "avatar", "sprite", "emoji", "placeholder",
        "widget", "tracking", "pixel",
        "/kontakt", "/kontakte", "kontaktfeld",
        "/buecher", "/bücher", "/buch",
        "/karriere", "/jobs", "/stellen",
        "/kalender", "/calendar", "/termin", "/termine",
        "/social", "/share", "/sharing",
        "/layoutbild", "/layout/", "/layoutbilder/",
        "person.svg", "person_", "person-",
        "/pdf", ".pdf",
        "/download",
        "facebook", "instagram", "twitter", "youtube", "whatsapp",
        "xing", "linkedin", "pinterest", "tiktok",
    ))

def extract_images(soup, base_url):
    images = []
    seen = set()

    # 1. og + twitter images (highest priority)
    for key in ("og:image:secure_url", "og:image:url", "og:image",
                "twitter:image:src", "twitter:image"):
        for tag in ("property", "name"):
            el = soup.find("meta", attrs={tag: key})
            if el and el.get("content"):
                img = el["content"].strip()
                if img and img not in seen and img.startswith("http"):
                    seen.add(img)
                    images.append({"url": img, "source": "opengraph", "priority": 10})

    # 2. Schema.org image
    for el in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(el.string)
            if isinstance(data, dict) and "image" in data:
                imgs = data["image"]
                if isinstance(imgs, str):
                    imgs = [imgs]
                for img in imgs:
                    if isinstance(img, str) and img.startswith("http") and img not in seen:
                        seen.add(img)
                        images.append({"url": img, "source": "schema", "priority": 9})
        except Exception:
            pass

    # 3. article/main imgs
    for container in soup.select("article, main, .content, #content, .main-content"):
        for img in container.find_all("img"):
            src = img.get("data-src") or img.get("data-lazy-src") or img.get("src")
            if not src:
                continue
            src = urljoin(base_url, src)
            parsed = urlparse(src)
            if any(s in src.lower() for s in (".svg", ".gif", ".ico")):
                continue
            if is_trash_url(src):
                continue
            if src not in seen and len(images) < 12:
                seen.add(src)
                images.append({"url": src, "source": "page", "alt": img.get("alt", ""), "priority": 5})
            if len(images) >= 12:
                break
        if len(images) >= 12:
            break

    # 4. Fallback: any img with reasonable size hint
    if not images:
        for img in soup.find_all("img"):
            src = img.get("data-src") or img.get("src")
            if not src:
                continue
            src = urljoin(base_url, src)
            if any(s in src.lower() for s in (".svg", ".gif", ".ico")):
                continue
            if is_trash_url(src):
                continue
            w = img.get("width")
            h = img.get("height")
            try:
                if w and int(w) < 200:
                    continue
                if h and int(h) < 150:
                    continue
            except ValueError:
                pass
            seen.add(src)
            images.append({"url": src, "source": "fallback", "alt": img.get("alt", ""), "priority": 3})
            if len(images) >= 5:
                break

    return images

def extract_description(soup, default=""):
    desc = extract_meta(soup, ["og:description", "twitter:description", "description"])
    if desc and len(desc) > MIN_DESC_LEN and "keyword" not in desc.lower():
        return desc
    for container in soup.select("article, main, .content, #content, section"):
        for p in container.find_all("p"):
            text = " ".join(p.get_text().split())
            if len(text) > MIN_DESC_LEN and not any(b in text.lower() for b in (
                "cookie", "datenschutz", "impressum", "navigation", "menü",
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

def pick_best_image(images):
    """Return the largest image by Content-Length via HEAD requests."""
    if not images:
        return None
    # Fast path: if only 1-2 images, skip HEAD
    if len(images) <= 2:
        return images[0]

    sizes = []
    print(f"    📏 Prüfe {len(images)} Bilder via HEAD...")
    for img in images:
        size = get_image_size(img["url"])
        sizes.append((size, img))
        if size > 0:
            print(f"      → {size//1024}KB: {img['url'][:60]}...")
        time.sleep(0.2)

    sizes.sort(key=lambda x: (x[0], x[1].get("priority", 0)), reverse=True)
    best = sizes[0][1]
    if sizes[0][0] == 0:
        # All failed HEAD, pick highest priority
        best = max(images, key=lambda x: x.get("priority", 0))
    print(f"    ✅ Titelbild: {best['url'][:60]}... ({sizes[0][0]//1024 if sizes[0][0] else '?' }KB)")
    return best

def process_place(row):
    website = row["website"]
    name = row["name"]
    if not website:
        return None, []

    print(f"\n⬇ {name}")
    print(f"   URL: {website}")
    html = fetch_page(website)
    if not html:
        return None, []

    soup = BeautifulSoup(html, "html.parser")
    description = extract_description(soup, default="").strip()
    images = extract_images(soup, website)

    if is_placeholder(description):
        description = ""

    if images:
        print(f"   🖼 {len(images)} Bilder gefunden")
    else:
        print(f"   ⚠ Keine Bilder")

    return description, images

def run():
    db = get_db()
    c = db.cursor()

    # Target: ALL places with a website that have NO images at all
    c.execute("""
        SELECT id, name, website, description, image_url
        FROM places
        WHERE website IS NOT NULL AND website != ''
          AND id NOT IN (SELECT DISTINCT place_id FROM place_images)
          AND (image_url IS NULL OR image_url = '')
        ORDER BY id
    """)
    rows = [dict(r) for r in c.fetchall()]
    print(f"🎯 {len(rows)} Orte komplett bilderlos (Website vorhanden)")

    # Also get places that have images but no title image
    c.execute("""
        SELECT id, name, website, description, image_url
        FROM places
        WHERE website IS NOT NULL AND website != ''
          AND id IN (SELECT DISTINCT place_id FROM place_images)
          AND (image_url IS NULL OR image_url = '')
        ORDER BY id
    """)
    rows2 = [dict(r) for r in c.fetchall()]
    print(f"🎯 {len(rows2)} Orte haben Gallery-Bilder aber kein Titelbild")

    all_rows = rows + rows2
    print(f"\n📊 TOTAL: {len(all_rows)} Orte zu scrapen\n")

    updated_desc = 0
    updated_images = 0
    updated_cover = 0
    skipped = 0

    for row in all_rows:
        desc, images = process_place(row)

        if not desc and not images:
            skipped += 1
            continue

        # Update description
        if desc and is_placeholder(row["description"]):
            c.execute("UPDATE places SET description = ? WHERE id = ?", (desc, row["id"]))
            updated_desc += 1

        # Store all images in place_images
        for img in images:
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

        # Pick best image as cover (largest by HEAD request)
        if images:
            best = pick_best_image(images)
            if best:
                c.execute(
                    "UPDATE places SET image_url = ? WHERE id = ?",
                    (best["url"], row["id"])
                )
                updated_cover += 1

        db.commit()
        time.sleep(DELAY)

    db.close()
    print(f"\n{'='*60}")
    print(f"✅ FERTIG!")
    print(f"   📝 Beschreibungen aktualisiert: {updated_desc}")
    print(f"   🖼  Neue Gallery-Bilder:          {updated_images}")
    print(f"   🏆 Neue Titelbilder:             {updated_cover}")
    print(f"   ⏭ Übersprungen:                 {skipped}")
    print(f"{'='*60}")

if __name__ == "__main__":
    run()
