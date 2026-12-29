"""Build the bundled summary of tap water tests for each Brazilian city.

Usage: python3 scripts/water_tests.py [folder with the downloaded files]

src/water-tests-br.json holds, for each municipality, the day of the last test
for Escherichia coli on record and seven counts for the last 12 months: samples
from the piped network and those with the bacterium, the same two for other
supplies, failed samples with an address, how many of these have a later test
there, and in how many the next test was clean. For the whole country it also
holds how often the same place is tested again after a failed sample and after
a clean one, so the page can say whether a later test means anything. City
health departments collect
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
from bisect import bisect_right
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


def repeats(samples):
    """Percent with a later test at the same place, after a failed and after a clean sample.

    Each clean sample stands for the failed ones of its city and kind of supply.
    Otherwise cities that test often would hide the comparison.
    """
    result = {}
    for network in (True, False):
        groups = defaultdict(lambda: [0, 0, 0, 0])  # failed, tested again, clean, tested again
        for code, kind, bad, again in samples:
            if kind == network:
                row = groups[code]
                row[0 if bad else 2] += 1
                row[1 if bad else 3] += again
        both = [row for row in groups.values() if row[0] and row[2]]
        total = sum(row[0] for row in both)
        if not total:
            continue
        failed = 100 * sum(row[1] for row in both) / total
        clean = 100 * sum(row[0] * row[3] / row[2] for row in both) / total
        result["piped" if network else "other"] = [round(failed, 1), round(clean, 1)]
    return result


def summary(found, codes, today):
    """Count the last 12 months of each city. The keys of codes have six digits."""
    found = [s for s in found if s[2] <= today]
    end = max(s[2] for s in found)
    start = end - timedelta(days=364)
    towns, placed = {}, []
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
            if key is not None:
                placed.append((code, network, day, bad, key))
    tests = defaultdict(dict)  # place: {day: whether any sample had the bacterium}
    for _, _, day, bad, key in found:
        if key is not None:
            tests[key][day] = tests[key].get(day, False) or bad
    days = {key: sorted(found_on) for key, found_on in tests.items()}
    again = []
    for code, network, day, bad, key in placed:
        later = bisect_right(days[key], day)
        repeated = later < len(days[key])
        again.append((code, network, bad, repeated))
        if bad:
            towns[code][5] += 1
            towns[code][6] += repeated
            towns[code][7] += repeated and not tests[key][days[key][later]]
    rows = {code: [row[0].isoformat(), *row[1:]] for code, row in sorted(towns.items())}
    return start, end, rows, repeats(again)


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
    start, end, rows, again = summary(found, codes, today)
    path = SRC / "water-tests-br.json"
    previous = json.loads(path.read_text("utf-8")) if path.exists() else None
    check(rows, end.isoformat(), previous)
    result = {
        "since": last - 1,
        "from": start.isoformat(),
        "to": end.isoformat(),
        "again": again,
        "rows": rows,
    }
    path.write_text(json.dumps(result, separators=(",", ":")) + "\n", "utf-8", newline="\n")
    print(start, end, len(rows), "cities,", len(cities) - len(rows), "without a test,",
          *(sum(row[i] for row in rows.values()) for i in range(1, 8)), again)


if __name__ == "__main__":
    main()
