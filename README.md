# PiKids Explorer 🦞👶

Kinderfreundliche Ausflugsziele im Umkreis von 150 km um Fulda. Flask-App mit SQLite, Favoriten, Besuchs-Logs, Altersfilter, Karte und Multi-Bild-Galerie.

**Port:** `8100` — **Route:** `/pikids/`

## Quick Start

```bash
cd /home/albatros/pikids
python3 app.py        # startet auf 0.0.0.0:8100
```

Im Browser: `http://<pi-ip>:8100/pikids/`

## Filter

- **Kategorie** — Dropdown (Museum, Zoo, Spielplatz, …)
- **Altersstufe** — Bis 3 / 6 / 12 Jahre
- **Sortierung** — Entfernung oder Name
- **🌐 Website** — Checkbox: nur Orte mit Website
- **🖼 Bilder** — Checkbox: nur Orte mit gescrapten Bildern
- **Ausgeblendete zeigen** — Toggle für versteckte Orte

## Projektstruktur

```
pikids/
├── app.py                  # Flask-App
├── pikids.db               # SQLite-Datenbank
├── osm_places.json         # Rohdaten vom OSM-Import
├── templates/              # Jinja2-Templates
│   ├── base.html
│   ├── index.html          # Listenansicht + Filter
│   ├── detail.html
│   ├── favorites.html
│   └── map.html
├── static/
│   ├── css/
│   └── js/
├── scrape_osm_extended.py  # OSM Overpass Scraper (inkrementell)
├── scrape_images.py        # Website-Bilder + Beschreibungen
├── scrape_images_auto.py   # 🆕 Vollautomatischer Bilder-Scraper (HEAD-Request → größtes = Titelbild)
├── scrape_websites_v2.py   # Fallback wget Scraper
├── scrape_wikidata.py      # Wikidata P18 + Beschreibungen
├── scrape_commons.py       # Wikimedia Commons Bilder
├── scrape_commons_mass.py  # Commons Massen-Suche
├── download_website.py     # (Helper) Einzel-Website download
├── extract_images.py       # (Helper) Bilder aus Cache extrahieren
└── check_duplicates.py     # (Helper) Prüft auf Doppelte in DB
```

## Scraper-Pipeline

1. **OSM-Import** — `scrape_osm_extended.py` füllt `places` mit OSM-Daten.
2. **Website-Scraper** — `scrape_images.py` lädt Websites, cached HTML, extrahiert Bilder und Beschreibungen.
3. **Auto-Scraper** — `scrape_images_auto.py` 🆕 scrapet ALLE bilderlosen POIs mit Website, wählt das größte Bild via HEAD-Request als Titelbild und speichert alle gefundenen Bilder in die Gallery (`place_images`).
   ```bash
   cd /home/albatros/pikids
   python3 scrape_images_auto.py
   ```
   - Zielgruppe: Alle POIs mit `website` aber leerem `image_url` und/oder leerer `place_images`
   - Titelbild-Auswahl: HEAD-Request für Content-Length, größtes Bild gewinnt
   - Gallery: Alle extrahierten Bilder werden in `place_images` dedup-gespeichert
   - Cache: `~/.cache/pikids/scrapes/`
   - Delay: 0.8s pro POI (Pi3-freundlich)
4. **Wikidata** — `scrape_wikidata.py` holt Commons-Bilder (P18) und Beschreibungen.
5. **Commons** — `scrape_commons.py` + `scrape_commons_mass.py` suchen Bilder für Orte ohne Website.

Cache-Verzeichnis: `~/.cache/pikids/scrapes/`

## Helper-Scripts

### Website downloaden
```bash
python3 download_website.py "https://example.de"
```
Speichert gecachtes HTML unter `~/.cache/pikids/scrapes/`.

### Bilder aus Cache extrahieren
```bash
python3 extract_images.py ~/.cache/pikids/scrapes/<hash>.html
```
Listet alle gefundenen Bild-URLs.

### Doppelte prüfen
```bash
python3 check_duplicates.py
```
Prüft die DB auf mehrfache Locations (Name + gerundete Koordinaten). Gibt einen Report, optional mit `--fix` entfernt es die neueren Duplikate.

## Technik

- Python 3.13, Flask, SQLite, BeautifulSoup4
- Leaflet für die Karte
- Dark-Theme UI
:- Bootstrap: keins, reines Custom-CSS (~70 Zeilen)

## Lazy Loading

- **Übersicht** (`index.html`): Card-Bilder nutzen `loading="lazy"` — Browser lädt nur Bilder im Viewport
- **Detail-Galerie** (`detail.html`): Thumbnails nutzen `loading="lazy"` — Hauptbild (`loading="eager"`) lädt sofort
- Kein externes Lazy-Loading-JS nötig — nativer Browser-Support via `loading`-Attribut

## Autor

albatros 🦞 — PiTools Fleet
