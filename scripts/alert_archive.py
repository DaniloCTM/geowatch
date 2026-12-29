"""Keep Brazilian Civil Defense alerts after they leave the public feed.

Usage: python3 scripts/alert_archive.py --output DIRECTORY

The feed drops a message about 12 hours after it was sent. This script reads the
feed and adds what is new to DIRECTORY/alerts, one file for each day of sending
in Brasilia time. Times, words and codes stay as published. Outlines are reduced,
because half a day of them takes more than 15 MB. See docs/SOURCES.md.

An answer that is not the feed stops the run and leaves the files as they were.
A message that cannot be read is reported and does not hold back the others.

It needs only the Python standard library.
"""

import argparse
import http.client
import json
import math
import sys
import time
import urllib.request
import xml.etree.ElementTree as ElementTree
from datetime import datetime, timedelta, timezone
from pathlib import Path

FEED = "https://idapfile.mdr.gov.br/idap/api/rss/cap"
ATOM = "{http://www.w3.org/2005/Atom}"
CAP = "{urn:oasis:names:tc:emergency:cap:1.2}"
BRASILIA = timezone(timedelta(hours=-3))
# In readings every 10 minutes, every message left the feed 12.0 to 12.3 hours after it was sent.
STAY = timedelta(hours=11, minutes=45)
STALE = timedelta(hours=2)
# A reduced outline moves by at most 1% of the size of the area, never more than 0.01 degree.
FINE, COARSE = 0.001, 0.01
SLIVER = 0.03


def fetch(attempts=3):
    request = urllib.request.Request(FEED, headers={"User-Agent": "geowatch"})
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                return response.read()
        except (OSError, http.client.HTTPException):
            if attempt == attempts:
                raise
            time.sleep(20 * attempt)


def size(ring):
    return max(max(axis) - min(axis) for axis in zip(*ring))


def reduce(ring, tolerance):
    """Drop points closer than a quarter of the tolerance, then Douglas-Peucker with the rest of it."""
    scale = math.cos(math.radians(ring[0][0]))
    points = [ring[0]]
    for lat, lng in ring[1:-1]:
        if math.hypot(lat - points[-1][0], (lng - points[-1][1]) * scale) > tolerance / 4:
            points.append((lat, lng))
    points.append(ring[-1])
    flat = [(lat, lng * scale) for lat, lng in points]
    far = max(range(len(flat)), key=lambda i: math.dist(flat[i], flat[0]))
    keep, parts = {0, far, len(flat) - 1}, [(0, far), (far, len(flat) - 1)]
    while parts:
        start, end = parts.pop()
        (x, y), (dx, dy) = flat[start], (flat[end][0] - flat[start][0], flat[end][1] - flat[start][1])
        length = dx * dx + dy * dy
        worst, where = tolerance * 3 / 4, None
        for i in range(start + 1, end):
            px, py = flat[i][0] - x, flat[i][1] - y
            along = max(0, min(1, (px * dx + py * dy) / length)) if length else 0
            distance = math.hypot(px - along * dx, py - along * dy)
            if distance > worst:
                worst, where = distance, i
        if where:
            keep.add(where)
            parts += [(start, where), (where, end)]
    return [points[i] for i in sorted(keep)]


def encode(ring):
    """The encoded polyline that app.js reads with decodeLine, with three decimals."""
    text, last = "", (0, 0)
    for point in ring:
        now = tuple(round(value * 1000) * 100 for value in point)
        for value in (now[0] - last[0], now[1] - last[1]):
            value = ~(value << 1) if value < 0 else value << 1
            while value >= 32:
                text += chr((32 | value & 31) + 63)
                value >>= 5
            text += chr(value + 63)
        last = now
    return text


def outlines(polygons):
    """The reduced outlines, and as published any polygon that cannot be read."""
    rings, unread = [], []
    for text in polygons:
        try:
            ring = [(float(lat), float(lng)) for lat, lng in (pair.split(",") for pair in text.split())]
            encode(ring)
            size(ring)
            rings += [ring] if len(ring) >= 4 else []
        except (ValueError, OverflowError):
            unread.append(text)
    largest = max(map(size, rings), default=0)
    tolerance = min(COARSE, max(FINE, largest / 100))
    return [encode(reduce(ring, tolerance)) for ring in rings if size(ring) >= SLIVER * largest], unread


def message(alert, read):
    get = lambda parent, name: (parent.findtext(CAP + name) or "").strip()
    info = alert.find(CAP + "info")
    if info is None:
        info = ElementTree.Element("info")
    row = {"id": get(alert, "identifier"), "type": get(alert, "msgType"), "sent": get(alert, "sent")}
    order(row)
    if datetime.fromisoformat(row["sent"]).utcoffset() is None:
        raise ValueError("time without a zone")
    for name, usual in (("status", "Actual"), ("references", ""), ("note", "")):
        if get(alert, name) != usual:
            row[name] = get(alert, name)
    for name in ("onset", "expires", "event", "severity", "urgency", "certainty"):
        row[name] = get(info, name)
    areas = info.findall(CAP + "area")
    row["source"] = get(info, "senderName")
    row["place"] = "; ".join(filter(None, (get(area, "areaDesc") for area in areas)))
    row["ibge"] = [
        get(code, "value")
        for area in areas
        for code in area.findall(CAP + "geocode")
        if get(code, "valueName") == "IBGE"
    ]
    # The headline is the short text for phones. The description often says something else.
    for name in ("headline", "description", "instruction"):
        row[name] = get(info, name)
    shapes = lambda name: [shape.text or "" for area in areas for shape in area.findall(CAP + name)]
    row["outlines"], unread = outlines(shapes("polygon"))
    if unread:
        row["unread_polygons"] = unread
    if shapes("circle"):
        row["circles"] = shapes("circle")
    row["read"] = read
    return row


def parse(body, now):
    """Only explicit public messages can enter the archive, its index or diagnostics."""
    feed = ElementTree.fromstring(body)
    if feed.tag != ATOM + "feed":
        raise ValueError("Not the alert feed")
    updated = datetime.fromisoformat(feed.findtext(ATOM + "updated").replace("Z", "+00:00"))
    if now - updated > STALE:
        raise ValueError(f"The feed stopped at {updated.isoformat()}")
    rows, listed, problems = [], set(), []
    skipped = 0
    for alert in feed.iter(CAP + "alert"):
        scopes = alert.findall(CAP + "scope")
        if len(scopes) != 1 or len(scopes[0]) or (scopes[0].text or "").strip() != "Public":
            skipped += 1
            continue
        listed.add((alert.findtext(CAP + "identifier") or "").strip())
        try:
            rows.append(message(alert, now.strftime("%Y-%m-%dT%H:%MZ")))
        except ValueError as error:
            problems.append(f"Not saved: {alert.findtext(CAP + 'identifier')}, {error}")
    if skipped:
        print(f"Skipped {skipped} messages without an unambiguous Public scope")
    return rows, listed, problems


def order(row):
    number, year = row["id"].split("/")
    return int(year), int(number)


def day(row):
    return datetime.fromisoformat(row["sent"]).astimezone(BRASILIA).date().isoformat()


def load(path, default, problems):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        path.replace(path.with_suffix(".damaged"))
        problems.append(f"Damaged file set aside: {path.name}")
        return default


def save(path, rows):
    lines = ",\n".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) for row in rows)
    draft = path.with_suffix(".tmp")
    draft.write_text(f"[\n{lines}\n]\n", encoding="utf-8", newline="\n")
    draft.replace(path)


def content(row):
    return {name: value for name, value in row.items() if name not in ("read", "left")}


def merge(days, rows, listed, now):
    """Add new messages, and note the ones that left the feed too early. Returns the changed days."""
    changed = set()
    known = {row["id"]: row for saved in days.values() for row in saved}
    for row in rows:
        old = known.get(row["id"])
        if old is None or content(old) != content(row):
            days.setdefault(day(row), []).append(row)
            changed.add(day(row))
            known[row["id"]] = row
        elif old.pop("left", None):
            changed.add(day(old))
    # An empty feed is more likely a fault than every message withdrawn at once.
    for row in known.values() if listed else ():
        age = now - datetime.fromisoformat(row["sent"])
        if row["id"] not in listed and "left" not in row and age < STAY:
            row["left"] = now.strftime("%Y-%m-%dT%H:%MZ")
            changed.add(day(row))
    for name in changed:
        days[name].sort(key=lambda row: (order(row), row["read"]))
    return changed


def missing(index, rows):
    """Messages are numbered in sequence, so a hole in the numbers is a message that was not saved."""
    last, holes = dict(index.get("last", {})), set(index.get("missing", []))
    for year, number in sorted(map(order, rows)):
        # A new year may continue the numbers or start again.
        before = last.get(str(year), last.get(str(year - 1), number))
        holes.update(f"{n}/{year}" for n in range(before + 1, number))
        holes -= {f"{number}/{year}", f"{number}/{year + 1}"}
        last[str(year)] = max(number, last.get(str(year), 0))
    return {"last": last, "missing": sorted(holes, key=lambda name: order({"id": name}))}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    folder = parser.parse_args().output / "alerts"
    now = datetime.now(timezone.utc)
    rows, listed, problems = parse(fetch(), now)
    folder.mkdir(parents=True, exist_ok=True)
    recent = {(now.astimezone(BRASILIA) - timedelta(days=n)).date().isoformat() for n in range(3)}
    names = recent | {day(row) for row in rows}
    days = {name: load(folder / f"{name}.json", [], problems) for name in sorted(names)}
    before = sum(map(len, days.values()))
    changed = merge(days, rows, listed, now)
    index = missing(load(folder / "index.json", {}, problems), rows)
    for name in sorted(changed):
        save(folder / f"{name}.json", days[name])
    if changed:
        (folder / "index.json").write_text(json.dumps(index) + "\n", encoding="utf-8", newline="\n")
    added = sum(map(len, days.values())) - before
    print(f"{len(rows)} in the feed, {added} new, {len(index['missing'])} not saved")
    if problems:
        sys.exit("\n".join(problems))


if __name__ == "__main__":
    main()
