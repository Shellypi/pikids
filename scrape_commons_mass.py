#!/usr/bin/env python3
"""
PiKids Commons Mass Scraper — systematische Suche fuer ALLE bildlosen Orte.
Strategie: Name, dann Name+Kategorie-Hint, max 3 Bilder pro Ort.
"""
import sqlite3, requests, time
from pathlib import Path
from urllib.parse import quote

DB_PATH = Path(__file__).parent / "pikids.db"
HEADERS = {"User-Agent": "PiKidsBot/1.0 (albatros@pikids)"}
DELAY = 2.0

def get_db():
    db = sqlite3.connect(str(DB_PATH))
    db.row_factory = sqlite3.Row
    return db

def commons_search(query, limit=6):
    url = "https://commons.wikimedia.org/w/api.php"
    params = {
        "action": "query",
        "list": "search",
        "srsearch": query,
        "srnamespace": 6,
        "srlimit": limit,
        "format": "json",
    }
    try:
        r = requests.get(url, params=params, headers=HEADERS, timeout=15)
        r.raise_for_status()
        results = r.json().get("query", {}).get("search", [])
        images = []
        for item in results:
            title = item["title"].replace("File:", "")
            ext = title.split(".")[-1].lower()
            if ext in ("jpg", "jpeg", "png", "webp"):
                img_url = f"https://commons.wikimedia.org/wiki/Special:FilePath/{quote(title)}?width=800"
                images.append(img_url)
            if len(images) >= 3:
                break
        return images
    except Exception as e:
        print(f"     ⚠ Search error: {e}")
        return []

def run():
    db = get_db()
    c = db.cursor()
    
    # ALLE bildlosen Orte ohne Website und ohne Wikidata
    c.execute("""
        SELECT id, name, category FROM places
        WHERE id NOT IN (SELECT DISTINCT place_id FROM place_images)
          AND (website IS NULL OR website = '')
        ORDER BY id
    """)
    rows = [dict(r) for r in c.fetchall()]
    print(f"📊 {len(rows)} bildlose Orte zu versorgen\n")
    
    total_new = 0
    places_done = 0
    
    cat_hints = {
        "castle": {"de": "Burg", "hint": "Burg"},
        "ruins": {"de": "Ruine", "hint": "Ruine"},
        "museum": {"de": "Museum", "hint": "Museum"},
        "zoo": {"de": "Tierpark", "hint": "Tierpark"},
        "garden": {"de": "Garten", "hint": "Garten"},
        "park": {"de": "Park", "hint": "Park"},
        "playground": {"de": "Spielplatz", "hint": "Spielplatz"},
    }
    
    for row in rows:
        pid = row["id"]
        name = row["name"]
        cat = row["category"]
        
        images = []
        used_query = ""
        
        # 1. Exakte Namenssuche (nur wenn Name > 4 chars)
        if len(name) > 4:
            images = commons_search(name)
            if images:
                used_query = name
        
        # 2. Name + Kategorie-Hint
        if not images:
            hint = cat_hints.get(cat, {}).get("hint", "")
            if hint and len(name) > 3:
                q = f"{name} {hint}"
                images = commons_search(q)
                if images:
                    used_query = q
        
        # 3. Generische Kategorie-Suche für sehr generische Namen (nur wenn bisher nix)
        if not images and len(name) <= 6:
            # Für Dinge wie "Wildpark", "Tierpark", etc. suchen wir Name + "Deutschland"
            q = f"{name} Deutschland"
            images = commons_search(q, limit=3)
            if images:
                used_query = q
        
        if images:
            for img in images:
                c.execute(
                    "INSERT INTO place_images (place_id, image_url, alt_text, source) VALUES (?, ?, ?, ?)",
                    (pid, img, name, f"commons:{used_query}")
                )
            db.commit()
            total_new += len(images)
            places_done += 1
            print(f"✅ [{pid}] {name}: {len(images)} Bild via '{used_query}'")
        else:
            print(f"❌ [{pid}] {name}: Nichts gefunden")
        
        time.sleep(DELAY)
    
    db.close()
    print(f"\n{'='*50}")
    print(f"✅ Fertig: {total_new} Bilder für {places_done} Orte")

if __name__ == "__main__":
    run()
