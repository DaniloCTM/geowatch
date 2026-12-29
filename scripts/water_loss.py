"""Build the bundled comparison of water loss between neighboring cities.

Usage: python3 scripts/water_loss.py [SINISA_Planilhas_Agua_2025.zip]

src/water-loss-br.json holds, for the seven cities of Greater Vitória, the
yearly volumes that the utility reports to SINISA, the federal sanitation
information system, and two ways of reading the same loss:

- published: the federal indicator IAG2013, loss over all the water that enters
  a city, including water that only passes through to a neighbor;
- stays: the same loss over the water that stays in the city.

A city that reports untreated water in its production is marked, and the page
leaves it out of the order. Without an address the script downloads the file.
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
YEAR, PUBLISHED = 2025, "2026-12-18"
SOURCE = (
    "https://www.gov.br/cidades/pt-br/acesso-a-informacao/acoes-e-programas/"
    "saneamento/sinisa/resultados-sinisa/2026/SINISA_Planilhas_Agua_2025.zip"
)
MESH = (
    "https://servicodados.ibge.gov.br/api/v3/malhas/municipios/{}"
    "?formato=application/vnd.geo%2Bjson&qualidade=intermediaria"
)
CITIES = {
    "3201308": "Cariacica",
    "3202207": "Fundão",
    "3202405": "Guarapari",
    "3205002": "Serra",
    "3205101": "Viana",
    "3205200": "Vila Velha",
    "3205309": "Vitória",
}
# 1,000 m³ a year: produced, produced after treatment, disinfected only, bought,
# passed on, own use of the utility, used by customers.
VOLUMES = ["GTA1001", "GTA1002", "GTA1003", "GTA1009", "GTA1203", "GTA1207", "GTA1211"]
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
    """Read the coded columns of the wanted cities. Stop on anything missing."""
    place, found = None, {}
    for row in rows:
        if place is None:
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
    return found


def city(code, name, volumes, ratios):
    """Compute both percentages and check the first against the published one."""
    number = lambda key: volumes[key] or 0
    if not isinstance(volumes["GTA1211"], float) or not isinstance(ratios["IAG2013"], float):
        raise ValueError(f"{name}: no loss published")
    enters, passes = number("GTA1001") + number("GTA1009"), number("GTA1203")
    if not 0 <= passes < enters:
        raise ValueError(f"{name}: more water passed on than received")
    lost = enters - passes - number("GTA1207") - number("GTA1211")
    if abs(lost / enters * 100 - ratios["IAG2013"]) > 0.02:
        raise ValueError(f"{name}: the volumes do not give the published loss")
    untreated = number("GTA1001") - number("GTA1002") - number("GTA1003")
    return dict(
        id=int(code),
        name=name,
        enters=round(enters),
        passes=round(passes),
        lost=round(lost),
        published=round(lost / enters * 100, 1),
        stays=round(lost / (enters - passes) * 100, 1),
        liters=round(ratios["IAG2015"]),
        untreated=round(untreated) if untreated > 0.01 * enters else 0,
    )


def outline(mesh):
    """Keep the mainland rings, as latitude and longitude, and a point for the label."""
    geometry = mesh["features"][0]["geometry"]
    shapes = geometry["coordinates"]
    if geometry["type"] == "Polygon":
        shapes = [shapes]
    # Vitória also holds Trindade, an island 1,100 km offshore.
    rings = [[(y, x) for x, y in shape[0]] for shape in shapes if shape[0][0][0] < -39]
    largest = max(rings, key=area)
    pairs = list(zip(largest, largest[1:] + largest[:1]))
    total = 6 * area(largest, signed=True)
    middle = [
        round(sum((a[i] + b[i]) * (a[0] * b[1] - b[0] * a[1]) for a, b in pairs) / total, 4)
        for i in (0, 1)
    ]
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

        volumes = table(book("Gestão Técnica de Água"), VOLUMES, CITIES)
        ratios = table(book("Indicadores"), RATIOS, CITIES)
    rows = [
        city(code, name, volumes[code], ratios[code]) | outline(json.loads(read(MESH.format(code))))
        for code, name in CITIES.items()
    ]
    rows.sort(key=lambda row: (row["untreated"] > 0, -row["stays"]))
    result = dict(year=YEAR, published=PUBLISHED, place="Grande Vitória", utility="Cesan", rows=rows)
    path = SRC / "water-loss-br.json"
    path.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n", "utf-8")
    for row in rows:
        print(row["name"], row["published"], row["stays"], row["liters"], row["untreated"])


if __name__ == "__main__":
    main()
