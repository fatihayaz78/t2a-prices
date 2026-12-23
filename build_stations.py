#!/usr/bin/env python3
"""Builds T2A's own station list, one file per country.

For each country in STATION_COUNTRIES (ISO codes, default "TR,TH"), fetches
every charging station from Open Charge Map, leaves out records whose data
provider does not allow republishing, keeps only the fields the app uses and
applies our corrections and additions from station_overrides.json.

stations/stations_<cc>.json changes only when a station changed; its
"generated" is that moment. stations/index.json says when each country was
last checked, so the app downloads a list only when it really is new.

When a list can't be fetched or looks wrong, the published one stays.

Usage: OCM_API_KEY=... python3 build_stations.py [--dry-run] [--out DIR]
--out writes to another folder (the app's build), keeping the lists of other
sources that its index.json names.
"""
import argparse
import collections
import datetime
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
PUBLISHED = os.path.join(ROOT, "stations")
OVERRIDES = os.path.join(ROOT, "station_overrides.json")
MAX = 50000
# A list that lost more than this share of its stations is not believed.
MAX_LOSS = 0.2
TEST_NAME = re.compile(r"\btest\b", re.I)
# Data providers state their licence in words. Only these may be republished
# in an app with ads; anything else (e.g. "NonCommercial") is left out.
FREE_LICENCE = re.compile(r"\bCC[- ]?0\b|\bCC[- ]BY 4\.0\b|\bAttribution 4\.0\b", re.I)


def fetch(key, country):
    q = urllib.parse.urlencode({
        "output": "json", "countrycode": country, "maxresults": MAX,
        "compact": "false", "verbose": "false", "includecomments": "false",
        "key": key,
    })
    req = urllib.request.Request(
        "https://api.openchargemap.io/v3/poi/?" + q,
        headers={"X-API-Key": key, "User-Agent": "T2AMobility-stations/1.0"},
    )
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


def may_republish(p):
    return bool(FREE_LICENCE.search((p.get("DataProvider") or {}).get("License") or ""))


def _title(obj):
    return (obj or {}).get("Title")


def slim(p):
    """Keep only what Station.fromOcm reads (same OCM shape)."""
    a = p.get("AddressInfo") or {}
    status = p.get("StatusType") or {}
    usage = p.get("UsageType") or {}
    if "removed" in (status.get("Title") or "").lower():
        return None
    if a.get("Latitude") is None or a.get("Longitude") is None:
        return None
    # 0,0 is a missing location, not a station in the Gulf of Guinea.
    if abs(a["Latitude"]) < 0.01 and abs(a["Longitude"]) < 0.01:
        return None
    # Records named "test" are operators' trial entries.
    if TEST_NAME.search(a.get("Title") or ""):
        return None
    return {
        "ID": p["ID"],
        "UsageCost": p.get("UsageCost"),
        "NumberOfPoints": p.get("NumberOfPoints"),
        "StatusType": {"IsOperational": status.get("IsOperational")} if status else None,
        "DateLastStatusUpdate": p.get("DateLastStatusUpdate"),
        "DateLastVerified": p.get("DateLastVerified"),
        "UsageType": {k: usage.get(k) for k in (
            "Title", "IsMembershipRequired", "IsPayAtLocation")} if usage else None,
        "OperatorInfo": {
            "Title": _title(p.get("OperatorInfo")),
            "PhonePrimaryContact": (p.get("OperatorInfo") or {}).get("PhonePrimaryContact"),
        } if p.get("OperatorInfo") else None,
        "AddressInfo": {k: a.get(k) for k in (
            "Title", "AddressLine1", "Town", "StateOrProvince",
            "Latitude", "Longitude", "ContactTelephone1", "AccessComments")},
        "Connections": [{
            "ConnectionType": {"Title": _title(c.get("ConnectionType"))},
            "CurrentType": {"Title": _title(c.get("CurrentType"))},
            "PowerKW": c.get("PowerKW"),
            "Quantity": c.get("Quantity"),
        } for c in (p.get("Connections") or [])],
    }


def from_simple(s):
    """Our own simple record (used in overrides) -> OCM shape."""
    return {
        "ID": s["id"],
        "UsageCost": s.get("cost"),
        "NumberOfPoints": s.get("points"),
        "StatusType": {"IsOperational": s.get("operational")},
        "DateLastStatusUpdate": s.get("updated"),
        "OperatorInfo": {"Title": s.get("operator"), "PhonePrimaryContact": None},
        "AddressInfo": {
            "Title": s.get("title"), "AddressLine1": s.get("address"),
            "Town": s.get("town"), "StateOrProvince": None,
            "Latitude": s["lat"], "Longitude": s["lng"],
            "ContactTelephone1": s.get("phone"), "AccessComments": s.get("access"),
        },
        "Connections": [{
            "ConnectionType": {"Title": c.get("type")},
            "CurrentType": {"Title": "DC" if c.get("dc") else "AC"},
            "PowerKW": c.get("kw"), "Quantity": c.get("qty"),
        } for c in s.get("connectors", [])],
    }


PATCH_KEYS = {
    "title": ("AddressInfo", "Title"), "address": ("AddressInfo", "AddressLine1"),
    "town": ("AddressInfo", "Town"), "lat": ("AddressInfo", "Latitude"),
    "lng": ("AddressInfo", "Longitude"), "phone": ("AddressInfo", "ContactTelephone1"),
    "access": ("AddressInfo", "AccessComments"), "operator": ("OperatorInfo", "Title"),
    "operational": ("StatusType", "IsOperational"),
    "cost": (None, "UsageCost"), "points": (None, "NumberOfPoints"),
    "updated": (None, "DateLastStatusUpdate"),
}


def apply_overrides(stations, ov, country):
    remove = set(ov.get("remove", []))
    out = [s for s in stations if s["ID"] not in remove]
    by_id = {s["ID"]: s for s in out}
    for sid, fields in (ov.get("patch") or {}).items():
        s = by_id.get(int(sid))
        if not s:
            continue  # belongs to another country (or is gone from OCM)
        for k, v in fields.items():
            if k not in PATCH_KEYS:
                print(f"warning: unknown patch key {k}", file=sys.stderr)
                continue
            group, field = PATCH_KEYS[k]
            if group is None:
                s[field] = v
            else:
                s[group] = s.get(group) or {}
                s[group][field] = v
    for rec in ov.get("add", []):
        if rec.get("country", "TR").upper() == country:
            out.append(from_simple(rec))
    return out


def build(raw, ov, country):
    """The country's stations, by id, so that a change is a small diff."""
    stations = [x for x in (slim(p) for p in raw if may_republish(p)) if x]
    return sorted(apply_overrides(stations, ov, country), key=lambda s: s["ID"])


def providers(raw):
    """Who the republished records come from, to credit them."""
    n = collections.Counter(
        (p["DataProvider"].get("Title"), p["DataProvider"]["License"])
        for p in raw if may_republish(p))
    return [{"title": t, "license": lic, "count": c} for (t, lic), c in n.most_common()]


def bbox(stations):
    lats = [s["AddressInfo"]["Latitude"] for s in stations]
    lngs = [s["AddressInfo"]["Longitude"] for s in stations]
    return [min(lats), min(lngs), max(lats), max(lngs)]


def problem(stations, previous):
    """Why this list must not replace the previous one, or None."""
    if not stations:
        return "no stations"
    if len(stations) < len(previous) * (1 - MAX_LOSS):
        return f"only {len(stations)} stations, there were {len(previous)}"
    return None


def dump(data):
    """JSON with one station per line, for small diffs in git."""
    head = json.dumps({k: v for k, v in data.items() if k != "stations"}, ensure_ascii=False)
    lines = ",\n".join(json.dumps(s, ensure_ascii=False, separators=(",", ":"))
                       for s in data["stations"])
    return f'{head[:-1]}, "stations": [\n{lines}\n]}}\n'


def load(path, fallback):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return fallback


def reason(e):
    """An error without its URL, which holds the key."""
    return f"HTTP {e.code}" if isinstance(e, urllib.error.HTTPError) else type(e).__name__


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--dry-run", action="store_true")
    args.add_argument("--out", default=PUBLISHED)
    args = args.parse_args()
    key = os.environ.get("OCM_API_KEY", "")
    countries = [c.strip().upper() for c in
                 os.environ.get("STATION_COUNTRIES", "TR,TH").split(",") if c.strip()]
    with open(OVERRIDES, encoding="utf-8") as f:
        ov = json.load(f)
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    known = {c["code"]: c for c in load(os.path.join(PUBLISHED, "index.json"), {}).get("countries", [])}
    out_index = os.path.join(args.out, "index.json")
    # Lists from other sources (e.g. OpenStreetMap) stay as they are.
    others = [c for c in load(out_index, {}).get("countries", []) if c.get("source", "ocm") != "ocm"]
    entries, files = [], {}
    for cc in countries:
        name = f"stations_{cc.lower()}.json"
        data = load(os.path.join(PUBLISHED, name), {"stations": []})
        entry = known.get(cc)
        why = None
        if not key:
            why = "OCM_API_KEY is not set"
        else:
            try:
                raw = fetch(key, cc)
                stations = build(raw, ov, cc)
                why = problem(stations, data["stations"])
            except Exception as e:
                why = reason(e)
        if why:
            print(f"{cc}: kept the previous list ({why})")
        else:
            if len(raw) >= MAX:
                print(f"{cc}: hit maxresults={MAX}, the list may be incomplete")
            changed = stations != data["stations"]
            if changed:
                data = {
                    "generated": now,
                    "country": cc,
                    "source": "Open Charge Map contributors (CC BY 4.0) + T2A corrections",
                    "count": len(stations),
                    "stations": stations,
                }
            entry = {"code": cc, "file": name, "source": "ocm", "count": len(stations),
                     "generated": data["generated"], "checked": now,
                     "bbox": bbox(stations), "providers": providers(raw)}
            skipped = sum(not may_republish(p) for p in raw)
            print(f"{cc}: {len(stations)} stations, {'changed' if changed else 'unchanged'}, "
                  f"{skipped} left out for their licence; "
                  + ", ".join(f"{p['title']} {p['count']}" for p in entry["providers"]))
        if entry and data["stations"]:
            entries.append(entry)
            files[name] = data
    if args.dry_run or not entries:
        return
    os.makedirs(args.out, exist_ok=True)
    for name, data in files.items():
        with open(os.path.join(args.out, name), "w", encoding="utf-8") as f:
            f.write(dump(data))
    with open(out_index, "w", encoding="utf-8") as f:
        json.dump({"countries": entries + others}, f, ensure_ascii=False, indent=1)
        f.write("\n")


if __name__ == "__main__":
    main()
