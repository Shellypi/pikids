#!/usr/bin/env python3
"""
PiKids Duplicate Checker
Prüft die pikids.db auf doppelte Locations (Name + gerundete Koordinaten).
Usage:
  python3 check_duplicates.py        # Report only
  python3 check_duplicates.py --fix  # Entfernt neuere Duplikate
"""
import sys, sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "pikids.db"

def get_db():
    db = sqlite3.connect(str(DB_PATH))
    db.row_factory = sqlite3.Row
    return db

def find_duplicates():
    db = get_db()
    c = db.cursor()
    c.execute("""
        SELECT id, name, category, lat, lon, distance_m,
               website, image_url, created_at
        FROM places
        ORDER BY id ASC
    """)
    rows = c.fetchall()

    seen = {}
    dups = []

    for row in rows:
        name = (row["name"] or "").strip().lower()
        lat = round(row["lat"], 4) if row["lat"] is not None else None
        lon = round(row["lon"], 4) if row["lon"] is not None else None
        key = (name, lat, lon)
        if key in seen:
            dups.append((seen[key], row))  # (original, duplicate)
        else:
            seen[key] = row

    db.close()
    return dups

def report(dups):
    if not dups:
        print("✅ Keine Duplikate gefunden.")
        return
    print(f"⚠ {len(dups)} Duplikat(e) gefunden:\n")
    for orig, dup in dups:
        print(f"  Original  #{orig['id']}: {orig['name']} ({orig['category']}, {orig['distance_m']}m)")
        print(f"  Duplikat  #{dup['id']}: {dup['name']} ({dup['category']}, {dup['distance_m']}m)")
        # Show diffs
        if orig["website"] != dup["website"]:
            print(f"    Website: orig='{orig['website']}' dup='{dup['website']}'")
        if orig["image_url"] != dup["image_url"]:
            print(f"    Image:   orig='{orig['image_url']}' dup='{dup['image_url']}'")
        print()

def fix(dups):
    db = get_db()
    c = db.cursor()
    removed = 0
    for orig, dup in dups:
        pid = dup["id"]
        # Remove related records first
        c.execute("DELETE FROM favorites WHERE place_id = ?", (pid,))
        c.execute("DELETE FROM visit_logs WHERE place_id = ?", (pid,))
        c.execute("DELETE FROM place_images WHERE place_id = ?", (pid,))
        c.execute("DELETE FROM hidden_places WHERE place_id = ?", (pid,))
        # Remove place
        c.execute("DELETE FROM places WHERE id = ?", (pid,))
        removed += 1
        print(f"  🗑 Entfernt: #{pid} {dup['name']}")
    db.commit()
    db.close()
    print(f"\n✅ {removed} Duplikat(e) entfernt.")

if __name__ == "__main__":
    dups = find_duplicates()
    report(dups)
    if "--fix" in sys.argv and dups:
        print("⚠ --fix aktiv. Entferne neuere Duplikate...\n")
        fix(dups)
    elif "--fix" in sys.argv:
        print("✅ Nichts zu tun.")
