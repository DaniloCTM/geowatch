"""Build the bundled comparison of water loss between neighboring cities.

Usage: python3 scripts/water_loss.py [SINISA_Planilhas_Agua_2025.zip]

src/water-loss-br.json holds, for the cities of each region in REGIONS, the
yearly volumes that the utilities report to SINISA, the federal sanitation
information system, and two ways of reading the same loss:

- published: the federal indicator IAG2013, loss over all the water that enters
  a city, including water that only passes through to a neighbor;
- stays: the same loss over the water that stays in the city.

A city where the water produced exceeds the water treated is marked, and the
page leaves it out of the order. To add a region, add it to REGIONS and run this
again. It stops at a city whose figures are blank or do not add up. Without a file name the script downloads it.
City outlines come from IBGE. It needs only the Python standard library.
"""

import io
import json
import re
import sys
import urllib.request
import zipfile
from pathlib import Path
from xml.etree import ElementTree

SRC = Path(__file__).resolve().parent.parent / "src"
YEAR = 2025
SOURCE = (
    "https://www.gov.br/cidades/pt-br/acesso-a-informacao/acoes-e-programas/"
    "saneamento/sinisa/resultados-sinisa/2026/SINISA_Planilhas_Agua_2025.zip"
)
MESH = (
    "https://servicodados.ibge.gov.br/api/v3/malhas/municipios/{}"
    "?formato=application/vnd.geo%2Bjson&qualidade=intermediaria"
)
# "in" the region, in Portuguese and English, and its cities by utility and IBGE code.
REGIONS = [
    dict(
        place=["na Grande Vitória", "in Greater Vitória"],
        cities={
            "Cesan": {
                "3201308": "Cariacica",
                "3202207": "Fundão",
                "3202405": "Guarapari",
                "3205002": "Serra",
                "3205101": "Viana",
                "3205200": "Vila Velha",
                "3205309": "Vitória",
            },
        },
    ),
    dict(
        place=["no Grande ABC", "in Grande ABC"],
        cities={
            "Sabesp": {
                "3513801": "Diadema",
                "3529401": "Mauá",
                "3543303": "Ribeirão Pires",
                "3544103": "Rio Grande da Serra",
                "3547809": "Santo André",
                "3548708": "São Bernardo do Campo",
            },
            "SAESA": {
                "3548807": "São Caetano do Sul",
            },
        },
    ),
]
# 1,000 m³ a year: produced, treated, disinfected only, bought, passed on,
# authorized but not billed, used by customers. The last one counts connections.
VOLUMES = ["GTA1001", "GTA1002", "GTA1003", "GTA1009", "GTA1203", "GTA1207", "GTA1211", "GTA0003"]
# Percent of the water that enters, and liters per connection per day.
RATIOS = ["IAG2013", "IAG2015"]
SHEET = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def cells(book):
    """Yield the rows of the first sheet as {column letters: text or number}."""
    with zipfile.ZipFile(io.BytesIO(book)) as files:
        shared = [
            "".join(part.text or "" for part in item.iter(SHEET + "t"))
            for item in ElementTree.fromstring(files.read("xl/sharedStrings.xml"))
        ]
        with files.open("xl/worksheets/sheet1.xml") as sheet:
            for _, row in ElementTree.iterparse(sheet):
                if row.tag != SHEET + "row":
                    continue
                values = {}
                for cell in row:
                    value = cell.findtext(SHEET + "v")
                    if value is None:
                        continue
                    kind = cell.get("t")
                    column = re.match("[A-Z]+", cell.get("r"))[0]
                    values[column] = (
                        shared[int(value)].strip()
                        if kind == "s"
                        else value if kind == "str" else float(value)
                    )
                yield values
                row.clear()


def table(rows, codes, cities):
    """Read the publication day and the coded columns of the wanted cities."""
    place, found, day = None, {}, None
    for row in rows:
        if place is None:
            for value in row.values():
                if match := re.match(r"Data de publicação: (\d\d)/(\d\d)/(\d{4})", str(value)):
                    day = "-".join(reversed(match.groups()))
            heads = {str(value): column for column, value in row.items()}
            if codes[0] in heads:
                place = {code: heads[code] for code in codes}
            continue
        city = str(row.get("A", "")).removesuffix(".0")
        if city in cities:
            if city in found:
                raise ValueError(f"{city} appears twice")
            found[city] = {code: row.get(column) for code, column in place.items()}
    if missing := set(cities) - set(found):
        raise ValueError(f"cities missing from the file: {sorted(missing)}")
    if not day:
        raise ValueError("no publication day in the file")
    return day, found


def city(code, name, utility, volumes, ratios):
    """Compute both percentages and check the loss against the published figures."""
    if volumes["GTA1001"] == 0:
        # A city that buys all its water leaves the treated volumes blank.
        volumes = {k: 0.0 if v is None and k in ("GTA1002", "GTA1003") else v for k, v in volumes.items()}
    if blank := [k for k, v in (volumes | ratios).items() if not isinstance(v, float) or v < 0]:
        raise ValueError(f"{name}: blank or negative figures: {blank}")
    enters, passes = volumes["GTA1001"] + volumes["GTA1009"], volumes["GTA1203"]
    if not passes < enters:
        raise ValueError(f"{name}: more water passed on than received")
    lost = enters - passes - volumes["GTA1207"] - volumes["GTA1211"]
    if lost < 0 or abs(lost / enters * 100 - ratios["IAG2013"]) > 0.02:
        raise ValueError(f"{name}: the volumes do not give the published loss")
    # A ratio cannot tell m³ from 1,000 m³. The liters per connection can.
    liters = lost * 1e6 / 365 / volumes["GTA0003"] if volumes["GTA0003"] else 0
    if abs(liters - ratios["IAG2015"]) > 0.01 * ratios["IAG2015"]:
        raise ValueError(f"{name}: the volumes do not give the published liters per connection")
    untreated = volumes["GTA1001"] - volumes["GTA1002"] - volumes["GTA1003"]
    return dict(
        id=int(code),
        name=name,
        utility=utility,
        enters=round(enters),
        passes=round(passes),
        lost=round(lost),
        published=round(lost / enters * 100, 1),
        stays=round(lost / (enters - passes) * 100, 1),
        liters=round(ratios["IAG2015"]),
        untreated=round(untreated) if untreated > 0.01 * enters else 0,
    )


def inside_ring(point, ring):
    lat, lng = point
    odd = False
    for (y, x), (v, u) in zip(ring, ring[-1:] + ring[:-1]):
        if (y > lat) != (v > lat) and lng < (u - x) * (lat - y) / (v - y) + x:
            odd = not odd
    return odd


def edge_distance(point, ring):
    py, px = point
    best = float("inf")
    for (ay, ax), (by, bx) in zip(ring, ring[1:] + ring[:1]):
        dy, dx = by - ay, bx - ax
        span = dy * dy + dx * dx
        t = max(0.0, min(1.0, ((py - ay) * dy + (px - ax) * dx) / span)) if span else 0.0
        dist = (py - (ay + t * dy)) ** 2 + (px - (ax + t * dx)) ** 2
        if dist < best:
            best = dist
    return best


def interior_point(ring):
    ys = [p[0] for p in ring]
    xs = [p[1] for p in ring]
    y0, y1, x0, x1 = min(ys), max(ys), min(xs), max(xs)
    best = None
    for iy in range(1, 26):
        y = y0 + (y1 - y0) * iy / 26
        for ix in range(1, 26):
            x = x0 + (x1 - x0) * ix / 26
            pt = (y, x)
            if inside_ring(pt, ring):
                score = edge_distance(pt, ring)
                if best is None or score > best[0]:
                    best = (score, pt)
    if best is None:
        raise ValueError("no interior label point found")
    return [round(best[1][0], 4), round(best[1][1], 4)]


def outline(mesh):
    """Keep the mainland rings, as latitude and longitude, and a point for the label."""
    geometry = mesh["features"][0]["geometry"]
    shapes = geometry["coordinates"]
    if geometry["type"] == "Polygon":
        shapes = [shapes]
    rings = [[(y, x) for x, y in shape[0]] for shape in shapes]
    largest = max(rings, key=area)
    # Vitória also holds an island 1,100 km offshore. Keep what is within a degree.
    rings = [ring for ring in rings if max(abs(a - b) for a, b in zip(ring[0], largest[0])) < 1]
    pairs = list(zip(largest, largest[1:] + largest[:1]))
    total = 6 * area(largest, signed=True)
    middle = [
        round(sum((a[i] + b[i]) * (a[0] * b[1] - b[0] * a[1]) for a, b in pairs) / total, 4)
        for i in (0, 1)
    ]
    if not inside_ring(middle, largest):
        # A crescent-shaped city (such as Santo André) can have its centroid in a neighbor.
        middle = interior_point(largest)
    return dict(at=middle, rings=[[[round(y, 4), round(x, 4)] for y, x in ring] for ring in rings])


def area(ring, signed=False):
    total = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1])) / 2
    return total if signed else abs(total)


def read(url):
    request = urllib.request.Request(url, headers={"User-Agent": "geowatch-build"})
    with urllib.request.urlopen(request, timeout=120) as response:
        return response.read()


def main():
    data = Path(sys.argv[1]).read_bytes() if len(sys.argv) > 1 else read(SOURCE)
    with zipfile.ZipFile(io.BytesIO(data)) as files:

        def book(ending):
            names = [n for n in files.namelist() if n.endswith(f"{ending}_Base Municipal_{YEAR}.xlsx")]
            if len(names) != 1:
                raise ValueError(f"expected one workbook for {ending}, found {len(names)}")
            return cells(files.read(names[0]))

        wanted = {code for region in REGIONS for group in region["cities"].values() for code in group}
        published, volumes = table(book("Gestão Técnica de Água"), VOLUMES, wanted)
        _, ratios = table(book("Indicadores"), RATIOS, wanted)
    regions = []
    for region in REGIONS:
        rows = [
            city(code, name, utility, volumes[code], ratios[code])
            | outline(json.loads(read(MESH.format(code))))
            for utility, group in region["cities"].items()
            for code, name in group.items()
        ]
        rows.sort(key=lambda row: (row["untreated"] > 0, -row["stays"]))
        regions.append(dict(place=region["place"], rows=rows))
        for row in rows:
            print(row["name"], row["published"], row["stays"], row["liters"], row["untreated"])
    result = dict(year=YEAR, published=published, regions=regions)
    path = SRC / "water-loss-br.json"
    path.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n", "utf-8")


if __name__ == "__main__":
    main()
