#!/usr/bin/env python3
"""Reads operators' tariff pages and updates prices.json.

Plain page reading with one pattern per price, no AI. A page is read only if
its robots.txt allows it. Whenever something is unclear (page unreachable,
pattern not found, implausible change) the operator's last price stays with
its old date, and the operator is listed in status.md.

  python3 update_prices.py [--dry-run]
"""

import argparse
import datetime
import html
import http.client
import json
import re
import time
import urllib.error
import urllib.request
import urllib.robotparser
from pathlib import Path
from urllib.parse import urlsplit

PRICES = Path(__file__).resolve().parent / "prices.json"
STATUS = PRICES.with_name("status.md")
USER_AGENT = "T2APriceBot/1.0"
TIMEOUT = 30

# A larger change than this is reported instead of published.
MAX_CHANGE = 0.35
# Prices kept by hand are reported once they are older than this.
MANUAL_MAX_AGE_DAYS = 90

NUM = r"(\d{1,2}[.,]\d{1,2})"
CUR = r"(?:₺|TL)"
# "9,90 TL" or "7,92 – 9,90 TL" / "12,00 TL - 14,98 TL"
PRICE = rf"(?:₺\s*)?{NUM}(?:\s*{CUR})?(?:\s*/\s*kWh)?(?:\s*[-–]\s*{NUM})?\s*{CUR}?"

# Operator id in prices.json -> pattern for each price on its `source` page.
# Operators not listed here are kept by hand (see README.md).
PATTERNS = {
    "otopriz": {
        "ac": rf"Tüm AC Type 2 Soketler FİYAT/BİRİM {PRICE}\s*/kWh",
        "dc": rf"Tüm DC CCS Soketler FİYAT/BİRİM {PRICE}\s*/kWh",
    },
    "trugo": {
        "ac": rf"AC cihazlar için 1 kWh ücreti {PRICE}",
        "dc": rf"DC cihazlar için 1 kWh ücreti {PRICE}",
    },
    "zes": {
        "ac": rf"Fiyatlandırma AC {PRICE}\s*/ kWh",
        "dc": rf"DC-1 DC-2 {PRICE}\s*/ kWh",
    },
    "powersarj": {
        "ac": rf"AC Şarj Tarifesi Tip 2 Soketler {PRICE}\s*kWh",
        "dc": rf"DC Şarj Tarifesi CCS/SAE Soketler {PRICE}\s*kWh",
    },
    "wat": {
        "ac": rf"AC Tarife AC: {PRICE}\s*/kWh",
        "dc": rf"DC Tarife DC: {PRICE}\s*/kWh",
    },
    "tora": {
        "ac": rf"AC Soket Tarifesi {PRICE}\s*/kWh",
        "dc": rf"DC Soket Tarifesi {PRICE}\s*/kWh",
    },
    "fixcharge": {
        "ac": rf"AC Soket (?:(?!DC Soket).)*?işgaliye ücreti yansıtılır\. {PRICE}\s*/kWh",
        "dc": rf"DC (?:(?!AC Soket).)*?işgaliye ücreti yansıtılır\. {PRICE}\s*/kWh",
    },
    "enyakit": {"dc": rf"ağımızda, {PRICE}\s*/kWh fiyatla"},
    "lumicle": {
        "ac": rf"AC Şarj Tarifesi {PRICE}\s*/kWh",
        "dc": rf"DC Şarj Tarifesi {PRICE}\s*/kWh",
    },
    "otojet": {
        "ac": rf"AC Tarife {PRICE}\s*/kWh",
        "dc": rf"DC Tarife {PRICE}\s*/kWh",
    },
    "rst": {
        "ac": rf"AC Şarj \(\d+kW\) {PRICE}\s*/ kWh",
        "dc": rf"DC Hızlı Şarj \(\d+kW\) {PRICE}\s*/ kWh",
    },
}


class Unclear(Exception):
    """The price could not be read with certainty; the text says why."""


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in (1, 2):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as res:
                return res.read(5_000_000).decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            # A refusal is an answer; only a server fault is worth a retry.
            if attempt == 2 or e.code < 500:
                raise
        except OSError:
            if attempt == 2:
                raise
        time.sleep(10)


def check_robots(url):
    """A missing robots.txt allows reading, an unreadable one does not."""
    parts = urlsplit(url)
    try:
        body = get(f"{parts.scheme}://{parts.netloc}/robots.txt")
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            return
        raise Unclear(f"robots.txt okunamadı (HTTP {e.code})") from e
    robots = urllib.robotparser.RobotFileParser()
    robots.parse(body.splitlines())
    if not robots.can_fetch(USER_AGENT, url):
        raise Unclear("site otomatik okumaya izin vermiyor (robots.txt)")


def to_text(page):
    page = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", page)
    page = re.sub(r"(?s)<!--.*?-->|<[^>]+>", " ", page)
    return re.sub(r"\s+", " ", html.unescape(page)).strip()


def find_price(text, pattern, kind):
    """(min, max) if the page gives exactly one answer."""
    found = set()
    for m in re.finditer(pattern, text):
        low = float(m[1].replace(",", "."))
        high = float(m[2].replace(",", ".")) if m[2] else low
        found.add((low, high))
    if not found:
        raise Unclear(f"{kind} fiyatı sayfada bulunamadı (sayfa değişmiş olabilir)")
    if len(found) > 1:
        raise Unclear(f"sayfada birden fazla {kind} fiyatı var")
    low, high = found.pop()
    if low <= 0 or high < low:
        raise Unclear(f"{kind} fiyatı anlaşılamadı: {low}–{high}")
    return low, high


def read_prices(op, text):
    """New ac/dc bands of one operator, checked against its last ones."""
    new = {}
    for kind, pattern in PATTERNS[op["id"]].items():
        low, high = find_price(text, pattern, kind.upper())
        for old_band in op.get(kind, []):
            for old, now in ((old_band["min"], low), (old_band["max"], high)):
                if abs(now - old) / old > MAX_CHANGE:
                    raise Unclear(
                        f"{kind.upper()} fiyatı çok değişti: {old:g} yerine {now:g}"
                    )
        new[kind] = [{"min": low, "max": high}]
    return new


def show(op):
    parts = []
    for kind in ("ac", "dc"):
        if bands := op.get(kind):
            low, high = min(b["min"] for b in bands), max(b["max"] for b in bands)
            price = f"{low:.2f}" if low == high else f"{low:.2f}–{high:.2f}"
            parts.append(f"{kind.upper()} {price} {op['currency']}")
    return ", ".join(parts)


def keep_previous(op, new, today):
    """Notes the price that `new` replaces, with the date we saw the change.
    The app shows it as an up or down mark next to the price."""
    for kind, bands in new.items():
        old = op.get(kind)
        if old and old != bands:
            op.setdefault("previous", {})[kind] = {
                "min": min(b["min"] for b in old),
                "max": max(b["max"] for b in old),
                "until": today.isoformat(),
            }


def update(data, today, fetch_text):
    """Updates `data` in place; returns (read, changes, problems):
    the names of the operators read, and two lists of text lines."""
    read, changes, problems = [], [], []
    for op in data["operators"]:
        def problem(why):
            problems.append(
                f"- **{op['name']}**: {why}. Son bilinen fiyat: {show(op)} "
                f"({op['checked']}). [Tarife sayfası]({op['source']})"
            )

        if op["id"] not in PATTERNS:
            age = (today - datetime.date.fromisoformat(op["checked"])).days
            if age > MANUAL_MAX_AGE_DAYS:
                problem(f"elle güncellenen fiyat {age} günlük, yeniden bakılmalı")
            continue
        try:
            new = read_prices(op, fetch_text(op["source"]))
        except Unclear as e:
            problem(str(e))
        except urllib.error.HTTPError as e:
            problem(f"sayfa açılmadı (HTTP {e.code})")
        except (OSError, http.client.HTTPException):
            problem("sayfaya ulaşılamadı")
        else:
            read.append(op["name"])
            before = show(op)
            keep_previous(op, new, today)
            op.update(new)
            op["checked"] = today.isoformat()
            data["updated"] = today.isoformat()
            if show(op) != before:
                op.pop("validFrom", None)
                changes.append(f"{op['name']}: {before} -> {show(op)}")
    return read, changes, problems


def fetch_text(url):
    check_robots(url)
    return to_text(get(url))


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--dry-run", action="store_true")
    args = args.parse_args()

    data = json.loads(PRICES.read_text("utf-8"))
    read, changes, problems = update(data, datetime.date.today(), fetch_text)
    if not args.dry_run:
        PRICES.write_text(
            json.dumps(data, ensure_ascii=False, indent=1) + "\n", "utf-8"
        )
    summary = f"{len(read)}/{len(PATTERNS)} operatör okundu"
    if not args.dry_run:
        STATUS.write_text(
            f"# Son kontrol: {datetime.date.today()}\n\n{summary}.\n\n"
            + ("\n".join(problems) or "Sorun yok.")
            + "\n",
            "utf-8",
        )
    print(summary)
    print("\n".join(["Değişen fiyatlar:", *changes] if changes else ["Fiyat değişmedi"]))
    if problems:
        print("\n".join(["Sorunlar:", *problems]))


if __name__ == "__main__":
    main()
