#!/usr/bin/env python3
"""
PiKids WGET Image Scraper — Qualitätsstufe: HARD
Lädt Website-HTML, parsed Bild-URLs, filtert Junk,
versucht Thumbnail-→Original-Deresolution,
prüft echte Pixel mit Pillow, max 6 Bilder pro Ort.

Usage:
  python3 scrape_wget.py             # Alle Orte mit Website
  python3 scrape_wget.py --dry-run   # Report only
  python3 scrape_wget.py --id 6      # Einzelner Ort
"""
import os, re, sqlite3, json, time, hashlib, subprocess, sys, shutil
from pathlib import Path
from urllib.parse import urlparse, urljoin
from PIL import Image

DB_PATH = Path(__file__).parent / "pikids.db"
CACHE_BASE = Path.home() / ".cache" / "pikids" / "wget_images"
CACHE_BASE.mkdir(parents=True, exist_ok=True)

HEADERS = "Mozilla/5.0 (X11; Linux armv7l) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"

# --- Filters ---
JUNK_KEYWORDS = [
    "logo", "icon", "wappen", "award", "badge", "sponsor", "partner",
    "sprite", "emoji", "placeholder", "inline",
    "whatsapp", "facebook", "instagram", "twitter", "youtube", "tiktok",
    "digamus", "dig-amus", "nav", "menu", "button",
    "loading", "spinner", "overlay", "bg-", "texture", "pattern",
    "favicon", "apple-touch", "mask-icon", "mstile",
    "cookie", "gdpr", "dsgvo", "popup", "modal", "newsletter",
    "paypal", "pixel", "tracking",
]

THUMB_SUFFIXES = ["_kl", "_thumb", "_small", "_icon", "_mini", "_tiny", "_preview", "_gr", "_full", "_lg", "_original"]

MIN_SIZE = 15_000
MAX_SIZE = 5_000_000
MIN_WIDTH = 300
MIN_HEIGHT = 200
MIN_ASPECT = 0.15    # 1:6 — extrem schmale Panoramas erlauben
MAX_ASPECT = 15.0    # 15:1 — breite Website-Header erlauben
MAX_PER_PLACE = 6
def get_db():
    db = sqlite3.connect(str(DB_PATH))
    db.row_factory = sqlite3.Row
    return db

def is_junk(url):
    p = url.lower()
    for kw in JUNK_KEYWORDS:
        if kw in p:
            return True
    return False

def try_original(url):
    """Entfernt bekannte Thumbnail-Suffixe und /thumb/ Prefixe."""
    u = url
    # CMS suffixes
    for suffix in THUMB_SUFFIXES:
        for ext in (".jpg", ".jpeg", ".png", ".webp"):
            if f"{suffix}{ext}" in u:
                u = u.replace(f"{suffix}{ext}", ext)
    # Wikimedia
    u = u.replace("/thumb/", "/")
    # width/height params
    u = re.sub(r'[?\u0026]width=\d+', '', u)
    u = re.sub(r'[?\u0026]height=\d+', '', u)
    return u

def check_dims(path):
    try:
        with Image.open(path) as img:
            w, h = img.size
            area = w * h
            # Hard reject: both dimensions tiny
            if w < 150 and h < 150:
                return False, (w, h)
            # Soft reject: both dimensions small AND low area
            if w < 300 and h < 300 and area < 80_000:
                return False, (w, h)
            aspect = w / h if h > 0 else 999
            if aspect < MIN_ASPECT or aspect > MAX_ASPECT:
                return False, (w, h)
            return True, (w, h)
    except Exception:
        return False, (0, 0)

def fetch_html(url, cache_dir):
    html_path = cache_dir / "index.html"
    cmd = ["wget", "--timeout=12", "--tries=1", "--user-agent", HEADERS,
           "--no-check-certificate", "-O", str(html_path), url]
    try:
        subprocess.run(cmd, capture_output=True, timeout=30)
    except Exception as e:
        print(f"   ⚠ wget HTML error: {e}")
        return None
    if not html_path.exists() or html_path.stat().st_size < 500:
        return None
    return html_path.read_text(encoding="utf-8", errors="ignore")

def extract_image_urls(html, base_url):
    """Sammelt Bild-URLs aus HTML — <img> src/data-src und og:image."""
    urls = set()

    # 1. <img> tags — src, data-src, data-lazy-src
    for m in re.finditer(r'<img[^\u003e]*?>', html, re.IGNORECASE):
        tag = m.group(0)
        for attr in ("data-src", "data-lazy-src", "src"):
            mv = re.search(rf'{attr}=["\']([^"\']+)["\']', tag, re.IGNORECASE)
            if mv:
                u = urljoin(base_url, mv.group(1))
                if u.startswith("http"):
                    urls.add(u)
                break

    # 2. og:image / twitter:image meta
    for m in re.finditer(r'<meta[^\u003e]*?\u003e', html, re.IGNORECASE):
        tag = m.group(0)
        if "image" in tag.lower():
            mv = re.search(r'content=["\']([^"\']+)["\']', tag, re.IGNORECASE)
            if mv:
                u = urljoin(base_url, mv.group(1))
                if u.startswith("http"):
                    urls.add(u)

    # 3. Figure / gallery links (href mit Bild-Endung)
    for m in re.finditer(r'<a[^\u003e]*href=["\']([^"\']+\.(?:jpg|jpeg|png|webp))["\'][^\u003e]*\u003e', html, re.IGNORECASE):
        u = urljoin(base_url, m.group(1))
        if u.startswith("http"):
            urls.add(u)

    return list(urls)

def download_image(url, cache_dir):
    """Lädt ein einzelnes Bild, gibt (path, size, dims) zurück oder None."""
    if is_junk(url):
        return None

    ext = Path(urlparse(url).path).suffix or ".jpg"
    if ext.lower() not in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
        return None

    fname = hashlib.sha256(url.encode()).hexdigest()[:12] + ext
    out = cache_dir / fname

    if out.exists() and out.stat().st_size > MIN_SIZE:
        ok, dims = check_dims(out)
        if ok:
            return {"path": str(out), "size": out.stat().st_size, "url": url, "dims": dims}

    try:
        cmd = ["wget", "--timeout=10", "--tries=1", "--user-agent", HEADERS,
               "--no-check-certificate", "-O", str(out), url]
        subprocess.run(cmd, capture_output=True, timeout=25)
    except Exception:
        return None

    if not out.exists() or out.stat().st_size < MIN_SIZE or out.stat().st_size > MAX_SIZE:
        return None

    ok, dims = check_dims(out)
    if not ok:
        return None

    return {"path": str(out), "size": out.stat().st_size, "url": url, "dims": dims}

def process_place(row, dry_run=False):
    pid = row["id"]
    name = row["name"]
    url = row["website"]
    if not url:
        return None, []
    if not url.startswith("http"):
        url = "https://" + url

    print(f"\n🏴‍☠️ [{pid}] {name}")

    key = f"{pid}_{hashlib.sha256(url.encode()).hexdigest()[:8]}"
    cache_dir = CACHE_BASE / key
    if cache_dir.exists():
        shutil.rmtree(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)

    html = fetch_html(url, cache_dir)
    if not html:
        print(f"   ❌ Kein HTML geladen")
        return None, []

    raw_urls = extract_image_urls(html, url)
    if not raw_urls:
        print(f"   ❌ Keine Bild-URLs im HTML gefunden")
        return None, []

    # Expand thumbnail URLs to originals
    expanded = set()
    for u in raw_urls:
        expanded.add(u)
        orig = try_original(u)
        if orig != u:
            expanded.add(orig)

    # Filter junk and dedup
    candidates = []
    seen = set()
    for u in expanded:
        if is_junk(u):
            continue
        if u in seen:
            continue
        seen.add(u)
        candidates.append(u)

    print(f"   🔎 {len(candidates)} Kandidaten")

    # Download + dimension-check
    good = []
    for cu in candidates:
        img = download_image(cu, cache_dir)
        if img:
            good.append(img)
            print(f"   🖼 {img['dims'][0]}x{img['dims'][1]} | {img['size']//1024}KB | {cu.split('/')[-1][:45]}")
        if len(good) >= MAX_PER_PLACE:
            break
        time.sleep(0.3)

    if not good:
        print(f"   ❌ Keine brauchbaren Bilder nach Qualitätsprüfung")
        return None, []

    # Sort by pixel count descending
    good.sort(key=lambda x: x["dims"][0] * x["dims"][1], reverse=True)

    cover = good[0]["url"]
    gallery = [g["url"] for g in good[1:MAX_PER_PLACE]]

    if dry_run:
        print(f"   📝 Dry-Run: Cover + {len(gallery)} Galerie-Bilder")
        return cover, gallery

    db = get_db()
    c = db.cursor()
    c.execute("UPDATE places SET image_url = ? WHERE id = ?", (cover, pid))
    for gurl in gallery:
        c.execute("SELECT 1 FROM place_images WHERE place_id = ? AND image_url = ?", (pid, gurl))
        if not c.fetchone():
            c.execute(
                "INSERT INTO place_images (place_id, image_url, alt_text, source) VALUES (?, ?, ?, 'wget')",
                (pid, gurl, name)
            )
    db.commit()
    db.close()
    print(f"   ✅ Cover + {len(gallery)} Galerie-Bilder gespeichert")
    return cover, gallery

def run(target_id=None, dry_run=False):
    db = get_db()
    c = db.cursor()
    if target_id:
        c.execute("SELECT id, name, website, image_url FROM places WHERE id = ?", (target_id,))
    else:
        c.execute("""
            SELECT id, name, website, image_url FROM places
            WHERE website IS NOT NULL AND website != ''
            ORDER BY id
        """)
    rows = [dict(r) for r in c.fetchall()]
    db.close()

    print(f"\n📊 {len(rows)} Orte zu verarbeiten\n")
    updated = 0
    skipped = 0
    for row in rows:
        cover, gallery = process_place(row, dry_run=dry_run)
        if cover:
            updated += 1
        else:
            skipped += 1
        time.sleep(0.5)

    print(f"\n{'='*50}")
    print(f"✅ Fertig: {updated} Orte aktualisiert, {skipped} übersprungen")

if __name__ == "__main__":
    target_id = None
    dry_run = "--dry-run" in sys.argv
    for i, arg in enumerate(sys.argv):
        if arg == "--id" and i + 1 < len(sys.argv):
            target_id = int(sys.argv[i + 1])
    run(target_id=target_id, dry_run=dry_run)
