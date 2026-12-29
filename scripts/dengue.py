"""Freeze the public weekly dengue counts of six Brazilian capitals with a four-week forecast, and score old forecasts.

Recent weeks are always incomplete, because notifications arrive late. A forecast can only be judged fairly
against the numbers as they stood on the day it was made, so this script keeps one dated copy per week.
It never changes a copy that exists.

Source: InfoDengue (Fiocruz and FGV), https://info.dengue.mat.br/services/api
"""
import argparse
import json
import math
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

API = "https://info.dengue.mat.br/api/alertcity?disease=dengue&format=json&ew_start=1&ew_end=53&ey_start=2012&ey_end={year}&geocode={code}"
CITIES = {"3304557": "Rio de Janeiro", "3550308": "São Paulo", "3106200": "Belo Horizonte",
          "5300108": "Brasília", "2304400": "Fortaleza", "1302603": "Manaus"}
AHEAD = 4
# Weeks this recent can still grow a lot, so the model does not learn from them.
UNSETTLED = 12
KEPT = 60


class Refused(Exception):
    """The answer cannot be trusted, so nothing is written."""


def weeks_of(rows, today):
    """One city's answer as a list of weeks, oldest first. Refuses a short, broken or stale answer."""
    weeks = []
    for row in sorted(rows, key=lambda r: r["data_iniSE"]):
        start = datetime.fromtimestamp(row["data_iniSE"] / 1000, tz=timezone.utc).date()
        if not isinstance(row.get("casos"), int) or row["casos"] < 0:
            raise Refused(f"week {row.get('SE')} has no count")
        estimate = row.get("casos_est")
        if estimate is not None and (not isinstance(estimate, (int, float)) or not math.isfinite(estimate) or estimate < 0):
            raise Refused("invalid case estimate")
        weeks.append({"start": start.isoformat(), "week": row["SE"], "cases": row["casos"],
                      "estimate": float(estimate) if isinstance(estimate, (int, float)) else None})
    if len(weeks) < 500:
        raise Refused(f"only {len(weeks)} weeks")
    for before, after in zip(weeks, weeks[1:]):
        if date.fromisoformat(after["start"]) - date.fromisoformat(before["start"]) != timedelta(days=7):
            raise Refused(f"gap after the week of {before['start']}")
    if today - date.fromisoformat(weeks[-1]["start"]) > timedelta(days=28):
        raise Refused(f"latest week starts on {weeks[-1]['start']}")
    return weeks


def solve(matrix, vector):
    n = len(vector)
    rows = [matrix[i][:] + [vector[i]] for i in range(n)]
    for i in range(n):
        pivot = max(range(i, n), key=lambda r: abs(rows[r][i]))
        rows[i], rows[pivot] = rows[pivot], rows[i]
        for r in range(n):
            if r != i:
                factor = rows[r][i] / rows[i][i]
                rows[r] = [a - factor * b for a, b in zip(rows[r], rows[i])]
    return [rows[i][n] / rows[i][i] for i in range(n)]


def describe(city, codes, counts, start, ahead=AHEAD):
    """What the model sees: the city, the last four counts and the time of year of the week it forecasts.

    Each city has a season of its own, because dengue peaks at another time of year in the north.
    """
    target = date.fromisoformat(start) + timedelta(days=7 * ahead)
    turn = 2 * math.pi * target.timetuple().tm_yday / 365.25
    wave = [math.sin(turn), math.cos(turn), math.sin(2 * turn), math.cos(2 * turn)]
    return ([float(city == code) for code in codes] + [math.log1p(n) for n in counts]
            + [value * float(city == code) for code in codes for value in wave])


def fit(history, ahead=AHEAD):
    """Least squares on the logarithm of the count `ahead` weeks later, one model for every city, settled weeks only."""
    codes = sorted(history)
    width = 5 * len(codes) + 4
    gram, right = [[0.0] * width for _ in range(width)], [0.0] * width
    for city, weeks in history.items():
        settled = weeks[:-UNSETTLED]
        for i in range(3, len(settled) - ahead):
            x = describe(city, codes, [settled[i - k]["cases"] for k in range(4)], settled[i]["start"], ahead)
            y = math.log1p(settled[i + ahead]["cases"])
            for a in range(width):
                right[a] += x[a] * y
                for b in range(a, width):
                    gram[a][b] += x[a] * x[b]
    for a in range(width):
        gram[a][a] += 1e-6
        for b in range(a):
            gram[a][b] = gram[b][a]
    return codes, solve(gram, right)


def freeze(history, now):
    """The copy to keep: recent weeks as published now, and the forecasts made from them."""
    codes, weights = fit(history)
    # A second model never sees the newest week, whose count is the least complete. It forecasts the same
    # week from one week further back.
    _, earlier_weights = fit(history, AHEAD + 1)
    cities = {}
    for city, weeks in history.items():
        # The newest weeks are incomplete. InfoDengue publishes its own estimate of the final count, and the
        # forecast starts from it when it exists.
        known = [w["estimate"] if w["estimate"] is not None else w["cases"] for w in weeks[-5:]][::-1]
        latest = known[:4]
        guess = sum(w * v for w, v in zip(weights, describe(city, codes, latest, weeks[-1]["start"])))
        earlier = sum(w * v for w, v in zip(earlier_weights, describe(city, codes, known[1:], weeks[-2]["start"], AHEAD + 1)))
        target = date.fromisoformat(weeks[-1]["start"]) + timedelta(days=7 * AHEAD)
        lead = (target - now.date()).days
        if lead <= 0:
            raise Refused("forecast target week has already started")
        cities[city] = {"name": CITIES[city], "weeks": weeks[-KEPT:],
                        "forecast": {"from": weeks[-1]["start"], "for": target.isoformat(), "lead_days": lead,
                                     "same_as_now": round(latest[0]), "cases_and_season": max(0, round(math.expm1(guess))),
                                     "without_newest_week": max(0, round(math.expm1(earlier)))}}
    starts = {c["weeks"][-1]["start"] for c in cities.values()}
    if len(starts) != 1:
        raise Refused(f"cities end in different weeks: {sorted(starts)}")
    return {"frozen": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "source": "InfoDengue, https://info.dengue.mat.br/services/api",
            "latest_week": starts.pop(), "weeks_ahead": AHEAD, "cities": cities}


def score(copies):
    """Compare every old forecast with the count of its week in each later copy that has it."""
    rows = []
    copies = sorted(copies, key=lambda copy: copy["frozen"])
    for made in copies:
        for city, kept in made["cities"].items():
            forecast = kept["forecast"]
            # Recompute from the original UTC timestamp, including for older snapshots.
            lead = (date.fromisoformat(forecast["for"]) - date.fromisoformat(made["frozen"][:10])).days
            if lead <= 0:
                continue
            if any(type(forecast.get(key)) is not int or forecast[key] < 0
                   for key in ("same_as_now", "cases_and_season", "without_newest_week")):
                print(f"Skipping invalid forecast for {city} from {made['frozen']}", file=sys.stderr)
                continue
            seen = []
            for later in copies:
                if later["frozen"] <= made["frozen"]:
                    continue
                week = next((w for w in later["cities"].get(city, {"weeks": []})["weeks"] if w["start"] == forecast["for"]), None)
                if week:
                    seen.append({"frozen": later["frozen"], "latest_week": later["latest_week"], "cases": week["cases"], "estimate": week["estimate"]})
            if not seen:
                continue
            first, last = seen[0], seen[-1]
            # A week is settled when the newest copy is UNSETTLED weeks past it. Until then its count is incomplete
            # and would favour the lower forecast, so the forecasts are compared with InfoDengue's estimate.
            settled = date.fromisoformat(last["latest_week"]) - date.fromisoformat(forecast["for"]) >= timedelta(days=7 * UNSETTLED)
            truth = last["cases"] if settled or last["estimate"] is None else last["estimate"]
            miss = lambda guess: round(abs(math.log1p(guess) - math.log1p(truth)), 3)
            rows.append({"issued": made["frozen"], "lead_days": lead, "city": kept["name"], "from": forecast["from"], "for": forecast["for"],
                         "same_as_now": forecast["same_as_now"], "cases_and_season": forecast["cases_and_season"],
                         "without_newest_week": forecast["without_newest_week"],
                         "first_count": first["cases"], "first_estimate": first["estimate"], "first_frozen": first["frozen"],
                         "latest_count": last["cases"], "latest_estimate": last["estimate"], "latest_frozen": last["frozen"],
                         "copies_with_the_week": len(seen), "settled": settled, "compared_with": truth,
                         # The miss is measured on a log scale, where 0.69 means the forecast was off by a factor of two.
                         "miss_same_as_now": miss(forecast["same_as_now"]),
                         "miss_cases_and_season": miss(forecast["cases_and_season"]),
                         "miss_without_newest_week": miss(forecast["without_newest_week"])})
    return rows


def read(code, year, offline):
    if offline:
        return json.loads((offline / f"{code}.json").read_text(encoding="utf-8"))
    request = urllib.request.Request(API.format(year=year, code=code), headers={"User-Agent": "geowatch dengue freeze (https://github.com/Tokens4Humanity/geowatch)"})
    with urllib.request.urlopen(request, timeout=120) as answer:
        return json.load(answer)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--offline", type=Path, help="folder with one saved answer per city, CODE.json")
    args = parser.parse_args()
    folder = args.output / "dengue"
    folder.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    try:
        history = {}
        for code in CITIES:
            history[code] = weeks_of(read(code, now.year + 1, args.offline), now.date())
            if not args.offline:
                time.sleep(2)
        copy = freeze(history, now)
    except (Refused, OSError, ValueError, KeyError) as problem:
        print(f"Nothing written: {problem}", file=sys.stderr)
        return 1
    target = folder / f"{copy['latest_week']}.json"
    if target.exists():
        print("Already frozen:", target.name)
    else:
        target.write_text(json.dumps(copy, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
        print("Frozen:", target.name)
    copies = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.glob("20??-??-??.json"))]
    rows = score(copies)
    (folder / "scores.json").write_text(json.dumps({"scored": len(rows), "forecasts": rows}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("Forecasts scored:", len(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
