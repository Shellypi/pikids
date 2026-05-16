#!/usr/bin/env python3
"""
PiKids Explorer 🦞👶
Kinderfreundliche Ausflugsziele um Fulda (150km Radius).
Museen, Zoos, Gärten, Burgen, Spielplätze und mehr.
Features: Favoriten, Besuchs-Logs, Altersfilter, OpenStreetMap-Karte.

Port: 8100
Route: /pikids/
Created: 2026-05-14
"""

import os
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from flask import Flask, render_template, request, jsonify, redirect, url_for, g

# ─────────────────────────────────────────────────────────────────────────────
# Config
# ─────────────────────────────────────────────────────────────────────────────

PORT = 8100
BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "pikids.db"
OSM_DATA = BASE_DIR / "osm_places.json"

app = Flask(__name__, template_folder=str(BASE_DIR / "templates"))
app.config["SECRET_KEY"] = os.urandom(24)

# ─────────────────────────────────────────────────────────────────────────────
# DB helpers
# ─────────────────────────────────────────────────────────────────────────────

def get_db():
    db = getattr(g, "_database", None)
    if db is None:
        db = g._database = sqlite3.connect(str(DB_PATH))
        db.row_factory = sqlite3.Row
    return db

@app.teardown_appcontext
def close_db(exception):
    db = getattr(g, "_database", None)
    if db is not None:
        db.close()

def init_db():
    """Create tables if they don't exist."""
    db = sqlite3.connect(str(DB_PATH))
    c = db.cursor()

    c.execute("""
        CREATE TABLE IF NOT EXISTS places (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            lat REAL,
            lon REAL,
            distance_m INTEGER,
            description TEXT,
            image_url TEXT,
            website TEXT,
            osm_link TEXT,
            google_maps_link TEXT,
            min_age INTEGER DEFAULT 0,
            max_age INTEGER DEFAULT 99,
            tags TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS favorites (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            place_id INTEGER NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (place_id) REFERENCES places(id)
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS visit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            place_id INTEGER NOT NULL,
            visit_date TEXT,
            rating INTEGER CHECK(rating BETWEEN 1 AND 5),
            notes TEXT,
            kids_age TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (place_id) REFERENCES places(id)
        )
    """)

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
    c.execute("CREATE INDEX IF NOT EXISTS idx_place_images_place_id ON place_images(place_id)")

    c.execute("""
        CREATE TABLE IF NOT EXISTS hidden_places (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            place_id INTEGER NOT NULL UNIQUE,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (place_id) REFERENCES places(id)
        )
    """)

    db.commit()
    db.close()

def import_osm_data():
    """Import OSM places into DB if empty."""
    db = sqlite3.connect(str(DB_PATH))
    c = db.cursor()
    c.execute("SELECT COUNT(*) FROM places")
    if c.fetchone()[0] > 0:
        db.close()
        return 0

    if not OSM_DATA.exists():
        db.close()
        return 0

    places = json.loads(OSM_DATA.read_text(encoding="utf-8"))
    count = 0
    for p in places:
        name = p.get("name", "").strip()
        if not name:
            continue
        cat = p.get("category", "other")
        lat = p.get("lat")
        lon = p.get("lon")
        dist = p.get("distance_m", 0)
        tags = p.get("tags", {})
        osm_type = p.get("osm_type", "")
        osm_id = p.get("osm_id", "")

        # Build links
        osm_link = f"https://www.openstreetmap.org/{osm_type}/{osm_id}" if osm_id else ""
        gmaps = f"https://www.google.com/maps/search/?api=1&query={lat},{lon}" if lat and lon else ""
        website = tags.get("website", "")
        wikidata = tags.get("wikidata", "")
        wikipedia = tags.get("wikipedia", "")
        phone = tags.get("phone", "")
        opening = tags.get("opening_hours", "")

        # Age heuristics
        min_age = 0
        max_age = 99
        if cat == "zoo":
            min_age, max_age = 0, 99
        elif cat == "museum":
            min_age, max_age = 3, 99
        elif cat == "playground":
            min_age, max_age = 0, 12
        elif cat == "castle":
            min_age, max_age = 3, 99
        elif cat == "park":
            min_age, max_age = 0, 99
        elif cat == "ruins":
            min_age, max_age = 5, 99
        elif cat == "garden":
            min_age, max_age = 0, 99

        description = ""
        if opening:
            description += f"Öffnungszeiten: {opening}\n"
        if phone:
            description += f"Telefon: {phone}\n"
        if wikipedia:
            description += f"Wikipedia: {wikipedia}\n"

        c.execute("""
            INSERT INTO places (name, category, lat, lon, distance_m, description,
                image_url, website, osm_link, google_maps_link, min_age, max_age, tags)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (name, cat, lat, lon, dist, description.strip(), "", website,
              osm_link, gmaps, min_age, max_age, json.dumps(tags, ensure_ascii=False)))
        count += 1

    db.commit()
    db.close()
    return count

# ─────────────────────────────────────────────────────────────────────────────
# Routes
# ─────────────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    db = get_db()
    category = request.args.get("category", "")
    min_age = request.args.get("min_age", "")
    max_age = request.args.get("max_age", "")
    search = request.args.get("q", "").strip()
    sort = request.args.get("sort", "distance")
    has_website = request.args.get("has_website", "") == "1"
    has_images = request.args.get("has_images", "") == "1"

    query = "SELECT * FROM places WHERE 1=1"
    params = []
    if category:
        query += " AND category = ?"
        params.append(category)
    if min_age != "":
        query += " AND max_age >= ?"
        params.append(int(min_age))
    if max_age != "":
        query += " AND min_age <= ?"
        params.append(int(max_age))
    if search:
        query += " AND (name LIKE ? OR description LIKE ?)"
        params.extend([f"%{search}%", f"%{search}%"])
    if has_website:
        query += " AND website IS NOT NULL AND website != ''"
    if has_images:
        query += " AND id IN (SELECT DISTINCT place_id FROM place_images)"

    if sort == "distance":
        query += " ORDER BY distance_m ASC"
    elif sort == "name":
        query += " ORDER BY name ASC"
    else:
        query += " ORDER BY distance_m ASC"

    places = db.execute(query, params).fetchall()

    # Get favorite IDs
    fav_rows = db.execute("SELECT place_id FROM favorites").fetchall()
    fav_ids = {r["place_id"] for r in fav_rows}

    # Categories count
    cats = db.execute("SELECT category, COUNT(*) as cnt FROM places GROUP BY category").fetchall()

    hidden_flags = db.execute("SELECT place_id FROM hidden_places").fetchall()
    hidden_ids = {r["place_id"] for r in hidden_flags}

    # Filter hidden from places if user doesn't want to show them
    show_hidden = request.args.get("show_hidden", "") == "1"
    if not show_hidden:
        places = [p for p in places if p["id"] not in hidden_ids]

    return render_template("index.html",
        places=places, fav_ids=fav_ids, categories=cats,
        selected_category=category, min_age=min_age, max_age=max_age,
        search=search, sort=sort, total=len(places),
        hidden_ids=hidden_ids, show_hidden=show_hidden,
        has_website=has_website, has_images=has_images)

@app.route("/place/<int:place_id>")
def place_detail(place_id):
    db = get_db()
    place = db.execute("SELECT * FROM places WHERE id = ?", (place_id,)).fetchone()
    if not place:
        return "Nicht gefunden", 404

    is_fav = db.execute("SELECT 1 FROM favorites WHERE place_id = ?", (place_id,)).fetchone() is not None
    logs = db.execute("""
        SELECT * FROM visit_logs WHERE place_id = ? ORDER BY visit_date DESC
    """, (place_id,)).fetchall()

    # Additional scraper images
    images = db.execute("""
        SELECT image_url, alt_text FROM place_images WHERE place_id = ? ORDER BY id ASC
    """, (place_id,)).fetchall()

    # Fallback: if no scraper images but place.image_url is set, treat as first
    all_images = []
    if place["image_url"]:
        all_images.append({"url": place["image_url"], "alt": place["name"]})
    for img in images:
        if img["image_url"] and img["image_url"] != place["image_url"]:
            all_images.append({"url": img["image_url"], "alt": img["alt_text"] or place["name"]})

    # Nearby places
    nearby = db.execute("""
        SELECT * FROM places WHERE id != ? ORDER BY distance_m ASC LIMIT 5
    """, (place_id,)).fetchall()

    return render_template("detail.html", place=place, images=all_images, is_fav=is_fav, logs=logs, nearby=nearby)

@app.route("/map")
def map_view():
    db = get_db()
    category = request.args.get("category", "")
    query = "SELECT * FROM places"
    params = []
    if category:
        query += " WHERE category = ?"
        params.append(category)
    query += " ORDER BY distance_m ASC"
    places = db.execute(query, params).fetchall()
    cats = db.execute("SELECT DISTINCT category FROM places").fetchall()
    return render_template("map.html", places=places, categories=[c["category"] for c in cats],
                           selected_category=category)

@app.route("/favorites")
def favorites():
    db = get_db()
    favs = db.execute("""
        SELECT p.* FROM places p
        JOIN favorites f ON p.id = f.place_id
        ORDER BY p.distance_m ASC
    """).fetchall()
    return render_template("favorites.html", places=favs)

@app.route("/add-favorite/<int:place_id>", methods=["POST"])
def add_favorite(place_id):
    db = get_db()
    try:
        db.execute("INSERT INTO favorites (place_id) VALUES (?)", (place_id,))
        db.commit()
    except sqlite3.IntegrityError:
        pass
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return jsonify({"status":"ok","fav":True})
    return redirect(request.referrer or url_for("index"))

@app.route("/remove-favorite/<int:place_id>", methods=["POST"])
def remove_favorite(place_id):
    db = get_db()
    db.execute("DELETE FROM favorites WHERE place_id = ?", (place_id,))
    db.commit()
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return jsonify({"status":"ok","fav":False})
    return redirect(request.referrer or url_for("index"))

@app.route("/add-log/<int:place_id>", methods=["POST"])
def add_log(place_id):
    db = get_db()
    visit_date = request.form.get("visit_date", "")
    rating = request.form.get("rating", "")
    notes = request.form.get("notes", "")
    kids_age = request.form.get("kids_age", "")

    db.execute("""
        INSERT INTO visit_logs (place_id, visit_date, rating, notes, kids_age)
        VALUES (?, ?, ?, ?, ?)
    """, (place_id, visit_date or None, int(rating) if rating else None, notes, kids_age))
    db.commit()
    return redirect(url_for("place_detail", place_id=place_id))

@app.route("/delete-log/<int:log_id>", methods=["POST"])
def delete_log(log_id):
    db = get_db()
    db.execute("DELETE FROM visit_logs WHERE id = ?", (log_id,))
    db.commit()
    return redirect(request.referrer or url_for("index"))

@app.route("/toggle-hide/<int:place_id>", methods=["POST"])
def toggle_hide(place_id):
    db = get_db()
    row = db.execute("SELECT 1 FROM hidden_places WHERE place_id = ?", (place_id,)).fetchone()
    if row:
        db.execute("DELETE FROM hidden_places WHERE place_id = ?", (place_id,))
        hidden = False
    else:
        db.execute("INSERT INTO hidden_places (place_id) VALUES (?)", (place_id,))
        hidden = True
    db.commit()
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return jsonify({"status":"ok","hidden":hidden})
    return redirect(request.referrer or url_for("index"))

@app.route("/set-cover/<int:place_id>", methods=["POST"])
def set_cover(place_id):
    """Setzt ein Galerie-Bild als neues Titelbild."""
    db = get_db()
    url = request.form.get("url", "").strip()
    if not url:
        return jsonify({"error": "Keine URL"}), 400
    # Verify image belongs to this place
    row = db.execute(
        "SELECT 1 FROM place_images WHERE place_id = ? AND image_url = ?",
        (place_id, url)
    ).fetchone()
    if not row:
        # Allow current image_url as fallback
        place = db.execute("SELECT image_url FROM places WHERE id = ?", (place_id,)).fetchone()
        if not place or place["image_url"] != url:
            return jsonify({"error": "Bild gehört nicht zu diesem Ort"}), 403
    db.execute("UPDATE places SET image_url = ? WHERE id = ?", (url, place_id))
    db.commit()
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return jsonify({"status": "ok", "url": url})
    return redirect(url_for("place_detail", place_id=place_id))

@app.route("/hidden-ids")
def hidden_ids():
    db = get_db()
    rows = db.execute("SELECT place_id FROM hidden_places").fetchall()
    return jsonify([r["place_id"] for r in rows])

# ─────────────────────────────────────────────────────────────────────────────
# API Routes
# ─────────────────────────────────────────────────────────────────────────────

@app.route("/api/places")
def api_places():
    db = get_db()
    category = request.args.get("category", "")
    query = "SELECT id, name, category, lat, lon, distance_m, min_age, max_age FROM places"
    params = []
    if category:
        query += " WHERE category = ?"
        params.append(category)
    query += " ORDER BY distance_m ASC"
    rows = db.execute(query, params).fetchall()
    return jsonify([dict(r) for r in rows])

@app.route("/api/places/<int:place_id>")
def api_place(place_id):
    db = get_db()
    row = db.execute("SELECT * FROM places WHERE id = ?", (place_id,)).fetchone()
    if not row:
        return jsonify({"error": "Not found"}), 404
    return jsonify(dict(row))

# ─────────────────────────────────────────────────────────────────────────────
# Static assets
# ─────────────────────────────────────────────────────────────────────────────

@app.route("/static/<path:path>")
def static_files(path):
    from flask import send_from_directory
    return send_from_directory(str(BASE_DIR / "static"), path)

# ─────────────────────────────────────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    init_db()
    imported = import_osm_data()
    if imported:
        print(f"Imported {imported} places from OSM")
    app.run(host="0.0.0.0", port=PORT, debug=False)
