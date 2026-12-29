"""Build the bundled summary of tap water tests for each Brazilian city.

Usage: python3 scripts/water_tests.py [folder with the downloaded files]

src/water-tests-br.json holds, for each municipality, the day of the last test
for Escherichia coli on record and seven counts for the last 12 months: samples
from the piped network and those with the bacterium, the same two for other
supplies, failed samples with an address, how many of these have a later test
there, and in how many the next test was clean. City health departments collect
the samples and report them to Sisagua. The Ministry of Health publishes them.

Water of the piped network collected before treatment is left out, because
nobody drinks it. Addresses are used only to match samples of the same place.
They are compared in memory and never copied to the result or printed.

Without a folder the script downloads two yearly files, about 200 MB each, and
deletes them at the end. It stops, and keeps the previous file, on an unknown
result or municipality, or when cities or samples of any state are missing. It
needs only the Python standard library.
"""

import csv
import io
import json
import re
import sys
import tempfile
import unicodedata
import urllib.request
import zipfile
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
SOURCE = "https://s3.sa-east-1.amazonaws.com/ckan.saude.gov.br/SISAGUA/"
NAME = "vigilancia_parametros_basicos_{}_csv.zip"
FIELDS = [
    "CO_MUNICIPIO_IBGE",
    "TP_ABASTECIMENTO",
    "NU_SOLUCAO_ABASTECIMENTO",
    "DS_LOCAL",
    "DT_COLETA",
    "PARAMETRO",
    "RESULTADO",
    "TP_PROCEDENCIA_COLETA",
    "TP_PONTO_COLETA",
]
# Piped network. Every other kind is a shared or private supply or a truck.
NETWORK = "SAA"
STATES = 27


def plain(text):
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().upper()
    return re.sub(r"[^A-Z0-9]+", " ", text).strip()


def untreated(origin, point):
    """Water at the intake or before disinfection."""
    return plain(origin).startswith("PONTO DE CAPTACAO") or "PRE DESINFECCAO" in plain(point)


def samples(rows):
    """Yield town, network or not, day, whether E. coli was there, and a place key."""
    rows = iter(rows)
    place = {name: i for i, name in enumerate(next(rows))}
    if missing := [name for name in FIELDS if name not in place]:
        raise ValueError(f"columns missing from the file: {missing}")
    town, kind, supply, address, day, what, result, origin, point = (place[name] for name in FIELDS)
    for row in rows:
        if row[what] != "Escherichia coli":
            continue
        answer = row[result].strip().upper()
        if answer not in ("PRESENTE", "AUSENTE"):
            raise ValueError(f"unknown result: {answer!r}")
        network = row[kind] == NETWORK
        if network and untreated(row[origin], row[point]):
            continue
        where, number = plain(row[address]), row[supply].strip()
        yield (
            row[town],
            network,
            date.fromisoformat(row[day][:10].replace("/", "-")),
            answer == "PRESENTE",
            hash((row[town], number, where)) if number and where else None,
        )


def summary(found, codes, today):
    """Count the last 12 months of each city. The keys of codes have six digits."""
    found = [s for s in found if s[2] <= today]
    end = max(s[2] for s in found)
    start = end - timedelta(days=364)
    towns, failed = {}, []
    for town, network, day, bad, key in found:
        # The file splits the Federal District into its regions.
        code = codes.get("530010" if town.startswith("53") else town)
        if not code:
            raise ValueError(f"unknown municipality: {town}")
        row = towns.setdefault(code, [day, 0, 0, 0, 0, 0, 0, 0])
        row[0] = max(row[0], day)
        if day >= start:
            row[1 if network else 3] += 1
            row[2 if network else 4] += bad
            if bad and key is not None:
                failed.append((code, day, key))
    places = {key for _, _, key in failed}
    tests = defaultdict(dict)  # place: {day: whether any sample had the bacterium}
    for _, _, day, bad, key in found:
        if key in places:
            tests[key][day] = tests[key].get(day, False) or bad
    for code, day, key in failed:
        later = [d for d in tests[key] if d > day]
        towns[code][5] += 1
        towns[code][6] += bool(later)
        towns[code][7] += bool(later) and not tests[key][min(later)]
    return start, end, {code: [row[0].isoformat(), *row[1:]] for code, row in sorted(towns.items())}


def check(rows, end, previous=None):
    """Stop when a state is missing, or has far fewer cities or samples than before."""

    def states(data):
        cities, total = Counter(), Counter()
        for code, row in data.items():
            cities[code[:2]] += 1
            total[code[:2]] += row[1] + row[3]
        return cities, total

    cities, total = states(rows)
    if len(cities) < STATES or min(total.values()) == 0:
        raise ValueError(f"only {len(cities)} states, fewest samples {min(total.values(), default=0)}")
    if not previous:
        return
    if end < previous["to"]:
        raise ValueError(f"the files end on {end}, before the previous copy")
    before, samples_before = states(previous["rows"])
    for state in before:
        if cities[state] < 0.8 * before[state] or total[state] < 0.5 * samples_before[state]:
            raise ValueError(f"state {state}: far less than in the previous copy")


def read(folder, year):
    path = folder / NAME.format(year)
    if not path.exists():
        urllib.request.urlretrieve(SOURCE + path.name, path)
    with zipfile.ZipFile(path) as archive:
        with archive.open(archive.namelist()[0]) as raw:
            text = io.TextIOWrapper(raw, encoding="latin-1", newline="")
            yield from samples(csv.reader(text, delimiter=";"))


def main():
    today = date.today()
    cities = json.loads((SRC / "cities.json").read_text("utf-8"))
    codes = {code[:6]: code for code in cities}
    # In the first weeks of a year its file may not exist yet.
    last = (today - timedelta(days=45)).year
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(sys.argv[1] if len(sys.argv) > 1 else temporary)
        found = [s for year in (last - 1, last) for s in read(folder, year)]
    start, end, rows = summary(found, codes, today)
    path = SRC / "water-tests-br.json"
    previous = json.loads(path.read_text("utf-8")) if path.exists() else None
    check(rows, end.isoformat(), previous)
    result = {"since": last - 1, "from": start.isoformat(), "to": end.isoformat(), "rows": rows}
    path.write_text(json.dumps(result, separators=(",", ":")) + "\n", "utf-8", newline="\n")
    print(start, end, len(rows), "cities,", len(cities) - len(rows), "without a test,",
          *(sum(row[i] for row in rows.values()) for i in range(1, 8)))


if __name__ == "__main__":
    main()
