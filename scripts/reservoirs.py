"""Join daily ONS reservoir readings to Brazilian hydro plants."""
import math
import re
from collections import defaultdict
from datetime import datetime, timedelta

DAYS = 14
# Accumulation reservoirs. ONS also reports a usable storage percentage for
# run-of-river sites and pumping basins, where it can fall far outside 0-100%.
STORAGE = {"RCU", "RES"}
MEASURES = (10, 12, 13, 17)  # Upstream level, usable storage, inflow, outflow.


def recent_files(resources):
    """Return the two latest years as (year, address), oldest first.

    The catalog does not list its files by year. In December 2026 the last ones
    were 1958 and 1959. Two years keep the history whole in early January.
    """
    years = {}
    for item in resources:
        found = re.fullmatch(r"https://ons-aws-prod-opendata\.s3\.amazonaws\.com/.+_(\d{4})\.csv",
                             item["url"])
        if found:
            years[int(found[1])] = item["url"]
    if not years:
        raise ValueError("No yearly reservoir files")
    return sorted(years.items())[-2:]


def reservoirs(plants, registry, daily, ceg, number, today):
    """Return readings for the last days, by reservoir, and the plants they serve.

    A plant matches only through the CEG number in the ONS reservoir registry,
    never by name or distance. A reading that is missing or fails the storage
    limits stays null, and nothing is carried over from the day before. A row
    dated after today is a mistake and would push the real days out.
    """
    served = defaultdict(set)
    for row in registry:
        key, site = ceg(row[5]), row[23].strip()
        if key in plants and site:
            served[site].add(key)
    readings = defaultdict(dict)
    for row in daily:
        site, day = row[5].strip(), row[9][:10]
        values = [number(row[i]) for i in MEASURES]
        values = [v if v is not None and math.isfinite(v) else None for v in values]
        if site not in served or day > today:
            continue
        stores = row[2].strip() in STORAGE
        if not stores or values[1] is None or not 0 <= values[1] <= 110:
            values[1] = None
        # A discarded storage value cannot make a silent day look current.
        if all(v is None for v in values):
            continue
        readings[site][day] = row[6].strip(), stores, values
    if not readings:
        raise ValueError("No reservoir reading matched a plant")
    last = datetime.strptime(max(max(dated) for dated in readings.values()), "%Y-%m-%d")
    days = [f"{last - timedelta(days=n):%Y-%m-%d}" for n in reversed(range(DAYS))]
    sites, plant_sites = {}, defaultdict(list)
    for site, dated in sorted(readings.items()):
        if not any(day in dated for day in days):
            continue
        name, stores, _ = dated[max(dated)]
        sites[site] = [name, stores, *(
            [dated[day][2][i] if day in dated else None for day in days]
            for i in range(len(MEASURES)))]
        for key in served[site]:
            plant_sites[key].append(site)
    return dict(days=days, sites=sites, plants=dict(sorted(plant_sites.items())))


def refuse_loss(new, old):
    """Return the new readings, unless they lost ground against the last good ones.

    A file cut on the way, or one with only a header, still parses. It would
    bring back an older year or leave a few reservoirs, without any error. A
    smaller list that lasts is real: it is accepted once the last good readings
    are older than all the days shown.
    """
    if not old:
        return new
    last, good = new["days"][-1], old["days"][-1]
    if last < good:
        raise ValueError(f"Readings end on {last}, before the last good ones on {good}")
    if good >= new["days"][0] and len(new["sites"]) < 0.9 * len(old["sites"]):
        raise ValueError(f"Only {len(new['sites'])} of {len(old['sites'])} reservoirs left")
    return new
