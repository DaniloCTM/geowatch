"""Build the bundled summary of tap water tests for each Brazilian city.

Usage: python3 scripts/water_tests.py [folder with the downloaded files]

src/water-tests-br.json holds, for each municipality, the day of the last test
for Escherichia coli on record and, for the last 12 months, the samples from
the piped network and how many had the bacterium, the same two counts for other
supplies, and how many of the failed samples have an address and a later test
there. City health departments collect the samples and report them to Sisagua.
The Ministry of Health publishes every one.

Addresses are used only to match samples of the same place. They are compared
in memory and never written, printed or sent anywhere.

Without a folder the script downloads two yearly files, about 200 MB each. Any
answer that looks incomplete stops the build and keeps the previous file. It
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
]
# Piped network. Every other kind is a shared or private supply or a truck.
NETWORK = "SAA"


def plain(text):
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().upper()
    return re.sub(r"[^A-Z0-9]+", " ", text).strip()


def samples(rows):
    """Yield town, network or not, day, whether E. coli was there, and a place key."""
    rows = iter(rows)
    place = {name: i for i, name in enumerate(next(rows))}
    if missing := [name for name in FIELDS if name not in place]:
        raise ValueError(f"columns missing from the file: {missing}")
    town, kind, supply, address, day, what, result = (place[name] for name in FIELDS)
    for row in rows:
        if row[what] != "Escherichia coli":
            continue
        answer = row[result].strip().upper()
        if answer not in ("PRESENTE", "AUSENTE"):
            raise ValueError(f"unknown result: {answer!r}")
        where, number = plain(row[address]), row[supply].strip()
        yield (
            row[town],
            row[kind] == NETWORK,
            date.fromisoformat(row[day][:10].replace("/", "-")),
            answer == "PRESENTE",
            hash((row[town], number, where)) if number and where else None,
        )


def summary(found, codes, today):
    """Count the last 12 months of each city. The keys of codes have six digits."""
    towns, latest, failed = {}, {}, []
    end = date.min
    found = [s for s in found if s[2] <= today]
    for *_, day, _, _ in found:
        end = max(end, day)
    start = end - timedelta(days=364)
    for town, network, day, bad, key in found:
        # The file splits the Federal District into its regions.
        code = codes.get("530010" if town.startswith("53") else town)
        if not code:
            raise ValueError(f"unknown municipality: {town}")
        row = towns.setdefault(code, [day, 0, 0, 0, 0, 0, 0])
        row[0] = max(row[0], day)
        if key is not None:
            latest[key] = max(latest.get(key, day), day)
        if day >= start:
            row[1 if network else 3] += 1
            row[2 if network else 4] += bad
            if bad and key is not None:
                failed.append((code, day, key))
    for code, day, key in failed:
        towns[code][5] += 1
        towns[code][6] += latest[key] > day
    return start, end, {code: [row[0].isoformat(), *row[1:]] for code, row in sorted(towns.items())}


def check(rows, previous):
    """Stop when far fewer cities or samples come than in the previous copy."""
    total = lambda data: sum(row[1] + row[3] for row in data.values())
    if len(rows) < 4000 or total(rows) < 200_000:
        raise ValueError(f"only {len(rows)} cities and {total(rows)} samples")
    if previous and (len(rows) < 0.9 * len(previous) or total(rows) < 0.5 * total(previous)):
        raise ValueError("less than the previous copy")


def main():
    today = date.today()
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp())

    def read(year):
        path = folder / NAME.format(year)
        if not path.exists():
            urllib.request.urlretrieve(SOURCE + path.name, path)
        with zipfile.ZipFile(path) as archive:
            with archive.open(archive.namelist()[0]) as raw:
                text = io.TextIOWrapper(raw, encoding="latin-1", newline="")
                yield from samples(csv.reader(text, delimiter=";"))

    cities = json.loads((SRC / "cities.json").read_text("utf-8"))
    codes = {code[:6]: code for code in cities}
    # In the first weeks of a year its file may not exist yet.
    last = (today - timedelta(days=45)).year
    found = [s for year in (last - 1, last) for s in read(year)]
    start, end, rows = summary(found, codes, today)
    path = SRC / "water-tests-br.json"
    check(rows, json.loads(path.read_text("utf-8"))["rows"] if path.exists() else None)
    result = {"since": last - 1, "from": start.isoformat(), "to": end.isoformat(), "rows": rows}
    path.write_text(json.dumps(result, separators=(",", ":")) + "\n", "utf-8")
    print(start, end, len(rows), "cities,", len(cities) - len(rows), "without any test,",
          *(sum(row[i] for row in rows.values()) for i in range(1, 7)))


if __name__ == "__main__":
    main()
