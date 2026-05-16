#!/usr/bin/env python3
import sqlite3, subprocess, time
from pathlib import Path
from bs4 import BeautifulSoup
from urllib.parse import urljoin

DB = Path(__file__).parent / "pikids.db"
db = sqlite3.connect(str(DB))
db.row_factory = sqlite3.Row
c = db.cursor()

# 6 Orte mit Website aber noch ohne Bilder
c.execute("""
    SELECT id, name, website FROM places
    WHERE website IS NOT NULL AND website != ''
      AND id NOT IN (SELECT DISTINCT place_id FROM place_images)
    ORDER BY id
""")
rows = c.fetchall()

CACHE_DIR = Path.home() / '.cache' / 'pikids' / 'scrapes'
CACHE_DIR.mkdir(parents=True, exist_ok=True)

for row in rows:
    pid = row['id']
    name = row['name']
    url = row['website']
    if not url.startswith('http'):
        url = 'https://' + url
    
    print(f"\n🏴‍☠️ [{pid}] {name}")
    print(f"     {url}")
    
    out_path = CACHE_DIR / f"wget_fix_{pid}.html"
    cmd = ['wget', '--timeout=12', '--tries=1',
           '--user-agent=Mozilla/5.0 (X11; Linux armv7l) AppleWebKit/537.36',
           '-O', str(out_path), url]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=20)
    except Exception as e:
        print(f"   ❌ wget error: {e}")
        continue
    
    if r.returncode != 0 or not out_path.exists() or out_path.stat().st_size < 200:
        print(f"   ❌ wget failed (size={out_path.stat().st_size if out_path.exists() else 0})")
        continue
    
    try:
        html = out_path.read_text(encoding='utf-8', errors='ignore')
    except Exception as e:
        print(f"   ❌ read error: {e}")
        continue
    
    soup = BeautifulSoup(html, 'html.parser')
    
    images = []
    seen = set()
    
    # og/twitter
    for meta in soup.find_all('meta'):
        prop = meta.get('property','') + meta.get('name','')
        if 'image' in prop.lower():
            val = meta.get('content','')
            if val and val.startswith('http') and val not in seen:
                seen.add(val)
                images.append(val)
    
    # All images
    for img in soup.find_all('img'):
        src = img.get('data-src') or img.get('src')
        if src:
            src = urljoin(url, src)
            if src.startswith('http') and src not in seen:
                if any(b in src.lower() for b in ('logo','icon','banner','avatar','sprite','emoji','placeholder')):
                    continue
                seen.add(src)
                images.append(src)
        if len(images) >= 8:
            break
    
    print(f"   🖼  {len(images)} Bilder gefunden")
    for img in images[:6]:
        print(f"   - {img[:100]}")
        c.execute("INSERT INTO place_images (place_id, image_url, alt_text, source) VALUES (?, ?, ?, 'wget')",
                  (pid, img, name))
    db.commit()
    time.sleep(0.5)

db.close()
print("\n✅ Website-scrape fertig!")
