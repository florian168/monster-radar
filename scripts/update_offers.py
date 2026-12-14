#!/usr/bin/env python3
"""Holt aktuelle Monster-Energy-Angebote rund um eine PLZ von marktguru.de
und schreibt sie nach offers.json. Läuft täglich per GitHub Action.

Nutzt die interne (nicht offizielle) Schnittstelle der Marktguru-Webseite.
Bricht mit Fehler ab, ohne offers.json anzufassen, wenn etwas nicht klappt.
"""
import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

ZIP = "73527"  # Schwäbisch Gmünd-Herlikofen
QUERY = "monster energy"
BASE = "https://www.marktguru.de"
API = "https://api.marktguru.de/api/v1"
TZ = ZoneInfo("Europe/Berlin")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36")
OUT = "offers.json"


def get(url, headers=None, timeout=20):
    req = urllib.request.Request(url, headers={"user-agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8", "replace")


def candidates(text):
    found = []
    for rx in (r"x-apikey\s*['\"]?\s*[:=]\s*['\"]([^'\"]{10,})['\"]",
               r"apiKey\s*[:=]\s*['\"]([^'\"]{10,})['\"]"):
        found += re.findall(rx, text, re.I)
    for m in re.findall(r"[A-Za-z0-9+/]{40,80}={0,2}", text):
        if 40 <= len(m) <= 60 and "=" in m:
            found.append(m)
    return list(dict.fromkeys(found))


def search(key, q, limit=60):
    params = urllib.parse.urlencode({"as": "web", "q": q, "limit": limit, "offset": 0, "zipCode": ZIP})
    _, body = get(f"{API}/offers/search?{params}", {"x-apikey": key, "accept": "application/json"})
    return json.loads(body)


def find_key():
    html = ""
    for path in ("/", "/search?q=test", "/suche?q=test"):
        try:
            _, html = get(BASE + path, {"accept": "text/html"})
            break
        except Exception:
            continue
    if not html:
        raise SystemExit("Marktguru-Startseite nicht erreichbar")
    cands = candidates(html)
    scripts = []
    for src in re.findall(r"<script[^>]+src=[\"']([^\"']+)[\"']", html, re.I):
        if src.startswith("//"):
            src = "https:" + src
        elif src.startswith("/"):
            src = BASE + src
        if src.startswith("http"):
            scripts.append(src)
    for src in scripts[:20]:
        try:
            cands += candidates(get(src)[1])
        except Exception:
            pass
    for key in dict.fromkeys(cands):
        try:
            search(key, "test", 1)
            return key
        except Exception:
            continue
    raise SystemExit("Kein gültiger Marktguru-Schlüssel gefunden")


def local_date(iso):
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(TZ).date().isoformat()


def is_monster(o):
    text = " ".join(filter(None, [
        (o.get("brand") or {}).get("name"),
        (o.get("product") or {}).get("name"),
        o.get("description"),
    ])).lower()
    return "monster" in text and ("energy" in text or (o.get("brand") or {}).get("name", "").lower().startswith("monster"))


def to_deal(o):
    shop = ", ".join(a.get("name", "") for a in o.get("advertisers") or []) or "Unbekannt"
    dates = o.get("validityDates") or []
    if not dates:
        return None
    price = float(o.get("price") or 0)
    ref = o.get("referencePrice")  # meist €/l
    unit = ((o.get("unit") or {}).get("shortName") or "").lower()
    per_can, pack = price, False
    if ref and unit in ("l", "liter") and ref * 0.5 < price * 0.9:
        per_can, pack = round(ref * 0.5, 2), True
    name = (o.get("product") or {}).get("name") or "Monster Energy"
    info = name
    if pack:
        info += f" · Pack für {price:.2f} € ({ref:.2f} €/l)".replace(".", ",")
    old = o.get("oldPrice")
    if old and old > price:
        info += f" · statt {old:.2f} €".replace(".", ",")
    return {
        "shop": shop,
        "price": round(per_can, 2),
        "from": local_date(dates[0]["from"]),
        "to": local_date(dates[0]["to"]),
        "info": info,
        "pack": pack,
    }


def main():
    key = find_key()
    data = search(key, QUERY)
    deals, seen = [], set()
    for o in data.get("results", []):
        if not is_monster(o):
            continue
        d = to_deal(o)
        if not d:
            continue
        sig = (d["shop"], d["price"], d["from"], d["to"])
        if sig in seen:
            continue
        seen.add(sig)
        deals.append(d)
    deals.sort(key=lambda x: x["price"])
    out = {
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "zip": ZIP,
        "source": "marktguru.de",
        "deals": deals,
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"{len(deals)} Monster-Angebote gespeichert")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        print(f"Fehler: {e}", file=sys.stderr)
        sys.exit(1)
