#!/usr/bin/env python3
"""
PiKids Extended OSM Scraper
Schwimmbäder, Kletterhallen, Segelflugmuseen, Indoor-Spielplätze, Wasserparks, Science-Center.
Radius: 150km um Fulda (50.55, 9.68).
Inkrementell in DB einfügen — Favoriten und Logs bleiben erhalten.
"""

import json, sqlite3, time, math, requests
from pathlib import Path

DB_PATH = Path(__file__).parent / "pikids.db"
HEADERS = {"User-Agent": "PiKidsBot/1.0 (albatros@pikids)"}

FULDA_LAT, FULDA_LON = 50.55, 9.68
RADIUS_M = 150_000

# Tag → interne Kategorie
def map_category(tags):
    t = {k.lower(): v.lower() for k, v in tags.items()}
    if t.get('leisure') == 'swimming_pool' or t.get('amenity') == 'swimming_pool' or t.get('sport') == 'swimming':
        return 'swimming'
    if t.get('leisure') == 'water_park':
        return 'water_park'
    if t.get('sport') == 'climbing':
        return 'climbing'
    if t.get('museum') == 'aviation' or t.get('museum') == 'aircraft' or (t.get('aeroway') == 'aerodrome' and t.get('museum') == 'yes'):
        return 'aviation'
    if t.get('leisure') == 'indoor_play':
        return 'indoor_play'
    if t.get('museum') == 'science':
        return 'science'
    if t.get('amenity') == 'youth_centre' or t.get('community_centre') == 'youth':
        return 'youth_centre'
    return None

OVERPASS_QUERIES = [
    # Schwimmbäder / Bäder
    r'''[out:json];
(
  nwr["leisure"="swimming_pool"](around:{r},{lat},{lon});
  nwr["amenity"="swimming_pool"](around:{r},{lat},{lon});
  nwr["sport"="swimming"](around:{r},{lat},{lon});
);
out center body;''',
    # Wasserparks
    r'''[out:json];
nwr["leisure"="water_park"](around:{r},{lat},{lon});
out center body;''',
    # Klettern / Kletterhalle
    r'''[out:json];
nwr["sport"="climbing"](around:{r},{lat},{lon});
out center body;''',
    # Segelflug / Aviation Museum
    r'''[out:json];
(
  nwr["museum"="aviation"](around:{r},{lat},{lon});
  nwr["museum"="aircraft"](around:{r},{lat},{lon});
  nwr["aeroway"="aerodrome"]["museum"="yes"](around:{r},{lat},{lon});
);
out center body;''',
    # Indoor-Spielplatz
    r'''[out:json];
nwr["leisure"="indoor_play"](around:{r},{lat},{lon});
out center body;''',
    # Science Center
    r'''[out:json];
nwr["museum"="science"](around:{r},{lat},{lon});
out center body;''',
    # Jugendzentren
    r'''[out:json];
(
  nwr["amenity"="youth_centre"](around:{r},{lat},{lon});
  nwr["community_centre"="youth"](around:{r},{lat},{lon});
);
out center body;''',
]

def haversine(lat1, lon1, lat2, lon2):
    R = 6371000
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi/2)**2 + math.cos(phi1)*math.cos(phi2)*math.sin(dlambda/2)**2
    return round(R * 2 * math.atan2(math.sqrt(a), math.sqrt(1-a)))

def fetch_overpass(q):
    url = "https://overpass-api.de/api/interpreter"
    for attempt in range(3):
        try:
            r = requests.post(url, data={"data": q}, headers=HEADERS, timeout=60)
            r.raise_for_status()
            return r.json()
        except Exception as e:
            print(f"   ⚠ Overpass attempt {attempt+1} failed: {e}")
            time.sleep(3 + attempt * 3)
    return None

def get_place_lat_lon(elem):
    """Extrahiere lat/lon aus Node, Way (center) oder Relation (center)."""
    if elem.get('type') == 'node':
        return elem.get('lat'), elem.get('lon')
    if elem.get('center'):
        return elem['center'].get('lat'), elem['center'].get('lon')
    # Fallback: try centroid from geometry
    if elem.get('geometry'):
        pts = elem['geometry']
        if pts:
            lat = sum(float(p.get('lat',0)) for p in pts) / len(pts)
            lon = sum(float(p.get('lon',0)) for p in pts) / len(pts)
            return lat, lon
    return None, None

def existing_names_coords(db):
    """Liefert vorhandene (name, lat_rounded, lon_rounded) als Set."""
    c = db.cursor()
    c.execute("SELECT name, lat, lon FROM places")
    seen = set()
    for row in c.fetchall():
        n = (row[0] or "").strip().lower()
        lat = round(row[1], 4) if row[1] is not None else None
        lon = round(row[2], 4) if row[2] is not None else None
        seen.add((n, lat, lon))
    return seen

def run():
    db = sqlite3.connect(str(DB_PATH))
    db.row_factory = sqlite3.Row
    c = db.cursor()

    existing = existing_names_coords(db)
    added = 0
    skipped = 0
    seen_ids = set()

    for i, qtmpl in enumerate(OVERPASS_QUERIES):
        query = qtmpl.format(r=RADIUS_M, lat=FULDA_LAT, lon=FULDA_LON)
        print(f"\n📡 Query {i+1}/{len(OVERPASS_QUERIES)} …")
        data = fetch_overpass(query)
        if data is None:
            print("   ❌ Overpass failed")
            continue

        elems = data.get('elements', [])
        print(f"   🔎 {len(elems)} Elemente")

        for elem in elems:
            tags = elem.get('tags', {})
            name = tags.get('name', '').strip()
            if not name:
                continue
            cat = map_category(tags)
            if not cat:
                continue

            lat, lon = get_place_lat_lon(elem)
            if lat is None or lon is None:
                continue

            oid = (elem.get('type'), elem.get('id'))
            if oid in seen_ids:
                continue
            seen_ids.add(oid)

            dist = haversine(FULDA_LAT, FULDA_LON, lat, lon)
            if dist > RADIUS_M:
                continue

            # Duplicate check
            key = (name.lower(), round(lat, 4), round(lon, 4))
            if key in existing:
                skipped += 1
                continue

            existing.add(key)

            osm_type = elem.get('type', '')
            osm_id = str(elem.get('id', ''))
            osm_link = f"https://www.openstreetmap.org/{osm_type}/{osm_id}" if osm_id else ""
            gmaps = f"https://www.google.com/maps/search/?api=1&query={lat},{lon}"
            website = tags.get('website', '') or tags.get('contact:website', '') or ''
            phone = tags.get('phone', '') or tags.get('contact:phone', '') or ''
            opening = tags.get('opening_hours', '') or ''

            # Min/max age heuristics
            min_age, max_age = 0, 99
            if cat == 'swimming':
                min_age, max_age = 0, 99
            elif cat == 'water_park':
                min_age, max_age = 0, 99
            elif cat == 'climbing':
                min_age, max_age = 5, 99
            elif cat == 'aviation':
                min_age, max_age = 5, 99
            elif cat == 'indoor_play':
                min_age, max_age = 1, 12
            elif cat == 'science':
                min_age, max_age = 5, 99
            elif cat == 'youth_centre':
                min_age, max_age = 8, 18

            description = ""
            if opening:
                description += f"Öffnungszeiten: {opening}\n"
            if phone:
                description += f"Telefon: {phone}\n"
            if tags.get('wikipedia', ''):
                description += f"Wikipedia: {tags['wikipedia']}\n"

            c.execute("""
                INSERT INTO places (name, category, lat, lon, distance_m, description,
                    image_url, website, osm_link, google_maps_link, min_age, max_age, tags)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (name, cat, lat, lon, dist, description.strip(), "", website,
                  osm_link, gmaps, min_age, max_age, json.dumps(tags, ensure_ascii=False)))
            added += 1
            print(f"   ✅ {name} ({cat}, {dist/1000:.1f} km)")

        if i < len(OVERPASS_QUERIES) - 1:
            time.sleep(4)

    db.commit()
    db.close()
    print(f"\n{'='*50}")
    print(f"✅ {added} neue Orte hinzugefügt, {skipped} Duplikate übersprungen")

if __name__ == "__main__":
    run()
