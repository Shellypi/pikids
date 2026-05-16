#!/usr/bin/env python3
"""
PiKids Commons Scraper — Bilder via Wikimedia Commons fuer Orte ohne Website.
Strategie:
  1. Wikidata P373 (Commons Kategorie) -> cat members
  2. Wikipedia-Link -> Kompatibler Commons-Titel
  3. Name + Kategorie als Commons-Suchbegriff
  4. Max 6 Bilder pro Ort
"""
import sqlite3, json, requests, time
from pathlib import Path
from urllib.parse import quote

DB_PATH = Path(__file__).parent / "pikids.db"
HEADERS = {"User-Agent": "PiKidsBot/1.0 (albatros@pikids)"}
BATCH_WD = 30
DELAY = 1.5

def get_db():
    db = sqlite3.connect(str(DB_PATH))
    db.row_factory = sqlite3.Row
    return db

def fetch_wikidata_batch(qids):
    url = "https://www.wikidata.org/w/api.php"
    params = {
        "action": "wbgetentities",
        "ids": "|".join(qids),
        "format": "json",
        "props": "claims",
    }
    r = requests.get(url, params=params, headers=HEADERS, timeout=20)
    r.raise_for_status()
    return r.json().get("entities", {})

def commons_category_files(category):
    url = "https://commons.wikimedia.org/w/api.php"
    params = {
        "action": "query",
        "list": "categorymembers",
        "cmtitle": f"Category:{category}",
        "cmtype": "file",
        "cmlimit": 10,
        "format": "json",
    }
    r = requests.get(url, params=params, headers=HEADERS, timeout=15)
    r.raise_for_status()
    files = r.json().get("query", {}).get("categorymembers", [])
    images = []
    for f in files:
        title = f["title"].replace("File:", "")
        ext = title.split(".")[-1].lower()
        if ext in ("jpg", "jpeg", "png", "webp"):
            img_url = f"https://commons.wikimedia.org/wiki/Special:FilePath/{quote(title)}?width=800"
            images.append(img_url)
        if len(images) >= 6:
            break
    return images

def commons_search(query):
    url = "https://commons.wikimedia.org/w/api.php"
    params = {
        "action": "query",
        "list": "search",
        "srsearch": query,
        "srnamespace": 6,
        "srlimit": 8,
        "format": "json",
    }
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
        if len(images) >= 6:
            break
    return images

def process_place(row):
    pid = row["id"]
    name = row["name"]
    tags = json.loads(row["tags"] or "{}")
    
    images = []
    source = "unknown"
    
    # 1. Wikidata P373
    qid = tags.get("wikidata", "")
    if qid and not images:
        # lazy: P373 wird vom Wikidata-Scraper bereits in DB gebracht? 
        # Wir machen batch P373 lookup unten
        pass
    
    # 2. Wikipedia-Link -> Commons-Kategorie
    wiki = tags.get("wikipedia", "")
    if wiki and not images:
        wiki_title = wiki.split(":")[-1]  # de:Burg Landeck -> Burg Landeck
        cat = wiki_title.replace(" ", "_")
        images = commons_category_files(cat)
        if images:
            source = "commons:cat"
    
    # 3. Name-Search auf Commons
    if not images:
        search_q = f"{name}"
        images = commons_search(search_q)
        if images:
            source = "commons:search"
    
    # 4. Name + category search
    if not images:
        cat_trans = {"castle":"Burg", "ruins":"Ruine", "museum":"Museum",
                     "zoo":"Zoo", "garden":"Garten", "park":"Park", "playground":"Spielplatz"}
        cat_hint = cat_trans.get(row["category"], "")
        if cat_hint:
            images = commons_search(f"{name} {cat_hint}")
            if images:
                source = "commons:search+"
    
    return images[:6], source

def run():
    db = get_db()
    c = db.cursor()
    
    # Orte ohne Bilder, aber mit Wikidata QID
    c.execute("""
        SELECT id, name, category, tags FROM places
        WHERE id NOT IN (SELECT DISTINCT place_id FROM place_images)
          AND tags LIKE '%"wikidata"%'
        ORDER BY id
    """)
    wd_rows = [dict(r) for r in c.fetchall()]
    
    # Batch fetch P373
    p373_map = {}
    for i in range(0, len(wd_rows), BATCH_WD):
        batch = wd_rows[i:i+BATCH_WD]
        qids = []
        for row in batch:
            tags = json.loads(row["tags"] or "{}")
            qid = tags.get("wikidata", "")
            if qid:
                qids.append(qid)
        if not qids:
            continue
        try:
            entities = fetch_wikidata_batch(qids)
            for qid, entity in entities.items():
                claims = entity.get("claims", {})
                cat = ""
                for claim in claims.get("P373", []):
                    cat = claim.get("mainsnak", {}).get("datavalue", {}).get("value", "")
                    if cat:
                        break
                if cat:
                    p373_map[qid] = cat
            if i + BATCH_WD < len(wd_rows):
                time.sleep(2)
        except Exception as e:
            print(f"  ⚠ Wikidata batch error: {e}")
    
    total_new = 0
    places_done = 0
    
    for row in wd_rows:
        pid = row["id"]
        name = row["name"]
        tags = json.loads(row["tags"] or "{}")
        qid = tags.get("wikidata", "")
        
        images = []
        source = ""
        
        # P373
        cat = p373_map.get(qid, "")
        if cat:
            images = commons_category_files(cat)
            if images:
                source = f"commons:P373:{cat}"
        
        # Wikipedia
        if not images:
            wiki = tags.get("wikipedia", "")
            if wiki:
                wiki_title = wiki.split(":")[-1]
                cat = wiki_title.replace(" ", "_")
                images = commons_category_files(cat)
                if images:
                    source = f"commons:wp:{cat}"
        
        # Search name only
        if not images:
            images = commons_search(name)
            if images:
                source = "commons:search"
        
        # Search name + category
        if not images:
            cat_trans = {"castle":"Burg", "ruins":"Ruine", "museum":"Museum",
                         "zoo":"Zoo", "garden":"Garten", "park":"Park", "playground":"Spielplatz"}
            hint = cat_trans.get(row["category"], "")
            if hint:
                images = commons_search(f"{name} {hint}")
                if images:
                    source = "commons:search+"
        
        if images:
            for img in images:
                c.execute("INSERT INTO place_images (place_id, image_url, alt_text, source) VALUES (?, ?, ?, ?)",
                          (pid, img, name, source))
            db.commit()
            total_new += len(images)
            places_done += 1
            print(f"✅ [{pid}] {name}: {len(images)} Bilder via {source}")
        else:
            print(f"❌ [{pid}] {name}: Keine Bilder gefunden")
        
        time.sleep(DELAY)
    
    db.close()
    print(f"\n{'='*50}")
    print(f"✅ Fertig: {total_new} Bilder für {places_done} Orte")

if __name__ == "__main__":
    run()
