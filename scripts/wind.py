"""USWTDB turbine points, separately cached from monthly EIA plant totals."""
import csv
import io
import json
import math
import re
import zipfile
from collections import defaultdict
from datetime import datetime
from statistics import median

SOURCE = "https://energy.usgs.gov/uswtdb/assets/data/uswtdbCSV.zip"


def plant_key(code, prime):
    # A hybrid site can have both thermal and wind prime movers. Never combine
    # their MW, MWh or outage reports. Preserve existing thermal URLs.
    return ("w" if prime in {"WT", "WS"} else "") + str(code)


def compact(records, date):
    specs, cells, seen = {}, defaultdict(list), set()
    for r in records:
        lat, lon = float(r["ylat"]), float(r["xlong"])
        case = int(r["case_id"])
        loc, attr = int(r["t_conf_loc"]), int(r["t_conf_atr"])
        if (case in seen or not (-90 <= lat <= 90 and -180 <= lon <= 180)
                or loc not in (1, 2, 3) or attr not in (1, 2, 3)):
            raise ValueError("Invalid USWTDB point")
        seen.add(case)
        def value(field):
            raw = r[field].strip()
            return float(raw) if raw else None

        spec = (r["p_name"], int(r["eia_id"] or 0), r["t_state"], r["t_county"],
                r["t_manu"], r["t_model"], value("t_cap"), value("t_hh"),
                value("t_rd"), value("p_year"), int(r["t_offshore"] or 0))
        index = specs.setdefault(spec, len(specs))
        cells[f"{math.floor(lat)},{math.floor(lon)}"].append(
            [lat, lon, case, index, loc, attr])
    return dict(date=date, count=len(seen), specs=list(specs), cells=cells)


def build_turbines(fetch, target):
    with zipfile.ZipFile(fetch("wind.zip", SOURCE)) as archive:
        name = next(n for n in archive.namelist() if n.lower().endswith(".csv"))
        stamp = re.search(r"(\d{8})\.csv$", name, re.I)[1]
        date = datetime.strptime(stamp, "%Y%m%d").date().isoformat()
        with archive.open(name) as stream:
            data = compact(csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig")), date)
    if data["count"] < 70000:
        raise ValueError("Incomplete USWTDB download")
    if target.exists():
        old = json.loads(target.read_bytes())
        if old["date"] > date or data["count"] < old["count"] * .95:
            raise ValueError("Refusing older or truncated USWTDB release")
    stage = target.with_suffix(".tmp")
    stage.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")))
    stage.replace(target)
    return data


def attach_turbines(data, turbines):
    # Match only federal plant IDs. A nearby turbine may be a different project.
    groups = defaultdict(list)
    for points in turbines["cells"].values():
        for lat, lon, _, index, quality, _ in points:
            code = turbines["specs"][index][1]
            if code and quality == 3:
                groups[plant_key(code, "WT")].append((lat, lon))
    farms = {}
    for row in data["rows"]:
        points = groups.get(row[0])
        if row[2] != "wind" or not points:
            continue
        # Focus on a real turbine near the middle, even for scattered projects.
        y, x = map(median, zip(*points))
        lat, lon = min(points, key=lambda p: (p[0]-y)**2 + (p[1]-x)**2)
        farms[row[0]] = [len(points), lat, lon]
    data["wind"] = dict(date=turbines["date"], count=turbines["count"], farms=farms)
