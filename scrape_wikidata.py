#!/usr/bin/env python3
"""
PiKids Wikidata Enricher — Batch-Modus (50 IDs pro Request) mit Retry.
Sammelt Bilder (P18) und Beschreibungen vom Wikidata API.
"""
import os, re, sqlite3, json, time
from pathlib import Path
from urllib.parse import quote
import requests

DB_PATH = Path(__file__).parent / "pikids.db"
HEADERS = {"User-Agent": "PiKidsBot/1.0 (albatros@pikids)"}
BATCH_SIZE = 45

def get_db():
    db = sqlite3.connect(str(DB_PATH))
    db.row_factory = sqlite3.Row
    return db

def fetch_wikidata_batch(qids):
    """Lade bis zu 50 Entities auf einmal."""
    url = "https://www.wikidata.org/w/api.php"
    ids_param = "|".join(qids)
    params = {
        "action": "wbgetentities",
        "ids": ids_param,
        "format": "json",
        "props": "claims|descriptions",
        "languages": "de|en",
        "languagefallback": 1
    }
    for attempt in range(3):
        try:
            r = requests.get(url, params=params, headers=HEADERS, timeout=20)
            r.raise_for_status()
            return r.json().get("entities", {})
        except requests.exceptions.HTTPError as e:
            if r.status_code == 429:
                wait = 5 + attempt * 5
                print(f"   ⏳ 429, warte {wait}s (attempt {attempt+1})")
                time.sleep(wait)
            else:
                print(f"   ⚠ HTTP {r.status_code}: {e}")
                return {}
        except Exception as e:
            print(f"   ⚠ Fehler: {e}")
            return {}
    return {}

def run():
    db = get_db()
    c = db.cursor()

    # Alle Orte mit Wikidata laden
    c.execute("SELECT id, name, tags, description, image_url FROM places WHERE tags LIKE '%\"wikidata%\"%' ORDER BY id")
    rows = [dict(r) for r in c.fetchall()]
    print(f"\n📊 {len(rows)} Orte mit Wikidata\n")

    found_desc = 0
    found_images = 0

    for i in range(0, len(rows), BATCH_SIZE):
        batch = rows[i:i+BATCH_SIZE]
        qids = []
        qid_to_row = {}
        for row in batch:
            tags = json.loads(row["tags"] or "{}")
            qid = tags.get("wikidata", "")
            qids.append(qid)
            qid_to_row[qid] = row

        print(f" ⬇ Batch {i//BATCH_SIZE + 1}: {len(qids)} Wikidata-IDs")
        entities = fetch_wikidata_batch(qids)
        if not entities:
            continue

        for qid, entity in entities.items():
            row = qid_to_row.get(qid)
            if not row:
                continue

            # Beschreibung
            has_good_desc = bool(row.get("description")) and len(str(row.get("description", ""))) > 40
            desc = ""
            for lang in ("de", "en"):
                d = entity.get("descriptions", {}).get(lang, {})
                if d:
                    desc = d.get("value", "")
                    if desc: break

            if desc and not has_good_desc and len(desc.strip()) > 20 and "instance" not in desc.lower():
                c.execute("UPDATE places SET description = ? WHERE id = ?", (desc.strip(), row["id"]))
                found_desc += 1
                print(f"   📝 {row['name']}: {desc[:70]}...")

            # Bilder (P18)
            claims = entity.get("claims", {})
            images = []
            for claim in claims.get("P18", []):
                val = claim.get("mainsnak", {}).get("datavalue", {}).get("value", "")
                if val:
                    fname = val.replace(" ", "_")
                    img_url = f"https://commons.wikimedia.org/wiki/Special:FilePath/{quote(fname)}?width=800"
                    images.append(img_url)

            if images:
                count = 0
                for img in images[:2]:
                    c.execute("SELECT 1 FROM place_images WHERE place_id = ? AND image_url = ?", (row["id"], img))
                    if c.fetchone():
                        continue
                    c.execute("""
                        INSERT INTO place_images (place_id, image_url, alt_text, source)
                        VALUES (?, ?, ?, 'wikidata')
                    """, (row["id"], img, row["name"]))
                    count += 1
                if count:
                    found_images += 1
                    print(f"   🖼  {row['name']}: {count} Wikidata-Bild{'' if count==1 else 'er'}")

        db.commit()
        if i + BATCH_SIZE < len(rows):
            time.sleep(2)

    db.close()
    print(f"\n{'='*50}")
    print(f"✅ Wikidata fertig: {found_desc} Beschreibungen, {found_images} mit neuen Bildern")

if __name__ == "__main__":
    run()
