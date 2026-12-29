import json
import math
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import dengue

FIRST = date(2015, 1, 4)


def answer(weeks=620, shift=0, drop=None, last_cases=None):
    """A made-up city: one outbreak a year, and the three newest weeks only partly notified.

    The estimate is never equal to the final count: 12 above it while the week is new and 7 above it later.
    """
    rows = []
    for n in range(weeks):
        start = FIRST + timedelta(days=7 * n)
        full = round(200 + 150 * math.sin(2 * math.pi * n / 52.18) + shift)
        late = weeks - 1 - n
        cases = round(full * (0.4, 0.7, 0.9)[late]) if late < 3 else full
        rows.append({"data_iniSE": int(datetime(start.year, start.month, start.day, tzinfo=timezone.utc).timestamp() * 1000),
                     "SE": start.year * 100 + n % 52 + 1, "casos": cases, "casos_est": float(full + (12 if late < 3 else 7))})
    if last_cases is not None:
        rows[-1]["casos"] = last_cases
    if drop is not None:
        del rows[drop]
    return rows


def history(weeks=620):
    today = FIRST + timedelta(days=7 * weeks + 3)
    return {code: dengue.weeks_of(answer(weeks, shift=10 * i), today) for i, code in enumerate(dengue.CITIES)}, today


class Reading(unittest.TestCase):
    def test_a_missing_week_is_refused(self):
        with self.assertRaisesRegex(dengue.Refused, "gap"):
            dengue.weeks_of(answer(drop=300), FIRST + timedelta(days=7 * 620))

    def test_a_short_answer_is_refused(self):
        with self.assertRaisesRegex(dengue.Refused, "only 40 weeks"):
            dengue.weeks_of(answer(40), FIRST + timedelta(days=7 * 40))

    def test_an_answer_that_stopped_five_weeks_ago_is_refused(self):
        with self.assertRaisesRegex(dengue.Refused, "latest week"):
            dengue.weeks_of(answer(), FIRST + timedelta(days=7 * 619 + 29))

    def test_a_week_without_a_count_is_refused(self):
        rows = answer()
        rows[5]["casos"] = None
        with self.assertRaisesRegex(dengue.Refused, "no count"):
            dengue.weeks_of(rows, FIRST + timedelta(days=7 * 620))


class Freezing(unittest.TestCase):
    def test_the_forecast_starts_from_the_estimate_and_not_from_the_partial_count(self):
        weeks, today = history()
        copy = dengue.freeze(weeks, datetime(today.year, today.month, today.day, tzinfo=timezone.utc))
        rio = copy["cities"]["3304557"]
        newest = rio["weeks"][-1]
        self.assertLess(newest["cases"], newest["estimate"] * 0.5)
        self.assertEqual(rio["forecast"]["same_as_now"], round(newest["estimate"]))
        self.assertEqual(rio["forecast"]["for"], (date.fromisoformat(newest["start"]) + timedelta(days=28)).isoformat())

    def test_the_model_follows_the_season_of_the_made_up_city(self):
        weeks, today = history()
        copy = dengue.freeze(weeks, datetime(today.year, today.month, today.day, tzinfo=timezone.utc))
        rio = copy["cities"]["3304557"]
        n = 619 + dengue.AHEAD
        truth = round(200 + 150 * math.sin(2 * math.pi * n / 52.18))
        self.assertLess(abs(rio["forecast"]["cases_and_season"] - truth), 0.15 * truth)
        self.assertGreater(abs(rio["forecast"]["same_as_now"] - truth), abs(rio["forecast"]["cases_and_season"] - truth))

    def test_the_model_learns_the_count_four_weeks_ahead_and_no_other_week(self):
        # Counts repeat every five weeks, so the week four ahead equals the week before this one.
        # A model trained three or five weeks ahead would repeat another week.
        cycle = [10, 100, 1000, 10000, 100000]
        today = FIRST + timedelta(days=7 * 620 + 3)
        weeks = {}
        for code in dengue.CITIES:
            rows = answer()
            for n, row in enumerate(rows):
                row["casos"], row["casos_est"] = cycle[n % 5], float(cycle[n % 5])
            weeks[code] = dengue.weeks_of(rows, today)
        copy = dengue.freeze(weeks, datetime(today.year, today.month, today.day, tzinfo=timezone.utc))
        truth = cycle[(619 + dengue.AHEAD) % 5]
        for name in ("cases_and_season", "without_newest_week"):
            guess = copy["cities"]["3304557"]["forecast"][name]
            self.assertLess(abs(guess - truth), 0.02 * truth, name)

    def test_the_third_forecast_is_for_the_same_week_seen_from_one_week_earlier(self):
        weeks, today = history()
        with mock.patch.object(dengue, "describe", wraps=dengue.describe) as seen:
            dengue.freeze({"3304557": weeks["3304557"]}, datetime(today.year, today.month, today.day, tzinfo=timezone.utc))
        newest, earlier = weeks["3304557"][-1]["start"], weeks["3304557"][-2]["start"]
        used = [call.args[3:] for call in seen.call_args_list[-2:]]
        self.assertEqual(used, [(newest,), (earlier, dengue.AHEAD + 1)])

    def test_the_third_forecast_never_sees_the_newest_week(self):
        weeks, today = history()
        now = datetime(today.year, today.month, today.day, tzinfo=timezone.utc)
        before = dengue.freeze(weeks, now)["cities"]["3304557"]["forecast"]
        for city in weeks.values():
            city[-1]["cases"], city[-1]["estimate"] = 5000, 9000.0
        after = dengue.freeze(weeks, now)["cities"]["3304557"]["forecast"]
        self.assertEqual(after["without_newest_week"], before["without_newest_week"])
        self.assertNotEqual(after["cases_and_season"], before["cases_and_season"])
        self.assertEqual(after["same_as_now"], 9000)
        # A week before the newest one does move it.
        for city in weeks.values():
            city[-2]["estimate"] = 9000.0
        self.assertNotEqual(dengue.freeze(weeks, now)["cities"]["3304557"]["forecast"]["without_newest_week"], before["without_newest_week"])

    def test_the_season_is_the_one_of_the_week_forecast_and_belongs_to_one_city(self):
        codes = sorted(dengue.CITIES)
        start = date(2026, 12, 13)
        seen = dengue.describe(codes[2], codes, [1, 1, 1, 1], start.isoformat())
        turn = 2 * math.pi * (start + timedelta(days=28)).timetuple().tm_yday / 365.25
        season = seen[len(codes) + 4:]
        self.assertEqual(season[8:12], [math.sin(turn), math.cos(turn), math.sin(2 * turn), math.cos(2 * turn)])
        self.assertEqual(sum(v != 0 for v in season), 4)

    def test_the_newest_weeks_do_not_teach_the_model(self):
        weeks, today = history()
        before = dengue.fit(weeks)[1]
        for city in weeks.values():
            for week in city[-dengue.UNSETTLED:]:
                week["cases"] = 99999
        self.assertEqual(before, dengue.fit(weeks)[1])

    def test_cities_that_end_in_different_weeks_are_refused(self):
        weeks, today = history()
        weeks["1302603"] = weeks["1302603"][:-1]
        with self.assertRaisesRegex(dengue.Refused, "different weeks"):
            dengue.freeze(weeks, datetime(today.year, today.month, today.day, tzinfo=timezone.utc))


class Scoring(unittest.TestCase):
    def copies(self):
        made = []
        for size in (620, 622, 624, 628):
            weeks, today = history(size)
            made.append(dengue.freeze(weeks, datetime(today.year, today.month, today.day, tzinfo=timezone.utc)))
        return made

    def test_forecast_lead_uses_the_publication_day_and_only_later_observations(self):
        copies = self.copies()[:3]
        issue = copies[0]
        self.assertEqual(issue["cities"]["3304557"]["forecast"]["lead_days"], 18)
        self.assertEqual(dengue.score(copies[::-1])[0]["lead_days"], 18)
        issue["frozen"] = copies[2]["frozen"]
        self.assertEqual(dengue.score(copies), [])
        weeks, today = history()
        with self.assertRaisesRegex(dengue.Refused, "already started"):
            dengue.freeze(weeks, datetime.combine(today + timedelta(days=18), datetime.min.time(), timezone.utc))

    def test_zero_counts_never_produce_a_negative_prediction(self):
        def snapshot(n):
            start = datetime(2016, 1, 3, tzinfo=timezone.utc)
            rows = [{"data_iniSE": (start + timedelta(weeks=i)).timestamp() * 1000, "SE": i,
                     "casos": 0 if 551 <= i < 555 else round(math.expm1(3 + 2 * math.cos(2 * math.pi * i / 24)))}
                    for i in range(n)]
            now = start + timedelta(weeks=n - 1, days=12)
            return dengue.freeze({"3304557": dengue.weeks_of(rows, now.date())}, now)
        copies = [snapshot(555), snapshot(559)]
        self.assertEqual(dengue.score(copies)[0]["without_newest_week"], 0)
        copies[0]["cities"]["3304557"]["forecast"]["without_newest_week"] = -1
        self.assertEqual(dengue.score(copies), [])

    def test_invalid_estimates_are_refused(self):
        for value in [-1, float("nan"), float("inf")]:
            rows = answer()
            rows[-1]["casos_est"] = value
            with self.assertRaisesRegex(dengue.Refused, "invalid case estimate"):
                dengue.weeks_of(rows, FIRST + timedelta(weeks=620))

    def test_a_forecast_waits_for_a_copy_that_has_its_week(self):
        rows = dengue.score(self.copies()[:2])
        self.assertEqual(rows, [])

    def test_a_copy_that_no_longer_holds_the_week_does_not_judge_it(self):
        made = []
        for size in (620, 700):
            weeks, today = history(size)
            made.append(dengue.freeze(weeks, datetime(today.year, today.month, today.day, tzinfo=timezone.utc)))
        self.assertGreater(made[1]["cities"]["3304557"]["weeks"][0]["start"], made[0]["cities"]["3304557"]["forecast"]["for"])
        self.assertEqual(dengue.score(made), [])

    def test_the_first_and_the_latest_count_of_the_week_are_kept_apart(self):
        rows = [r for r in dengue.score(self.copies()) if r["city"] == "Rio de Janeiro"]
        first = next(r for r in rows if r["from"] == (FIRST + timedelta(days=7 * 619)).isoformat())
        # The week four weeks ahead is the newest week of the third copy, where 40% of it was notified,
        # and a settled week of the fourth.
        self.assertEqual(first["copies_with_the_week"], 2)
        self.assertLess(first["first_count"], 0.5 * first["latest_count"])
        self.assertEqual(first["first_estimate"], first["latest_estimate"] + 5)
        self.assertEqual(first["latest_estimate"], first["latest_count"] + 7)

    def test_an_unsettled_week_is_compared_with_the_estimate_and_a_settled_one_with_the_count(self):
        copies = self.copies()
        origin = (FIRST + timedelta(days=7 * 619)).isoformat()
        rio = lambda made: next(r for r in dengue.score(made) if r["city"] == "Rio de Janeiro" and r["from"] == origin)
        # In the third copy the week is the newest one: 40% notified, and an estimate 12 above the final count.
        early = rio(copies[:3])
        self.assertFalse(early["settled"])
        self.assertLess(early["latest_count"], 0.5 * early["latest_estimate"])
        self.assertEqual(early["compared_with"], early["latest_estimate"])
        self.assertEqual(early["miss_same_as_now"], round(abs(math.log1p(early["same_as_now"]) - math.log1p(early["latest_estimate"])), 3))
        # The forecast is for week 623. A copy whose newest week is 634 is 11 weeks past it, and 635 is 12.
        for size, settled in ((635, False), (636, True)):
            weeks, today = history(size)
            row = rio(copies + [dengue.freeze(weeks, datetime(today.year, today.month, today.day, tzinfo=timezone.utc))])
            self.assertEqual(row["settled"], settled)
            self.assertEqual(row["latest_estimate"], row["latest_count"] + 7)
            self.assertEqual(row["compared_with"], row["latest_count"] if settled else row["latest_estimate"])
        for name in ("same_as_now", "cases_and_season", "without_newest_week"):
            self.assertEqual(row["miss_" + name], round(abs(math.log1p(row[name]) - math.log1p(row["latest_count"])), 3))
        self.assertNotEqual(row["miss_same_as_now"], row["miss_cases_and_season"])

    def test_an_unsettled_week_without_an_estimate_is_compared_with_its_count(self):
        copies = self.copies()[:3]
        for city in copies[2]["cities"].values():
            city["weeks"][-1]["estimate"] = None
        row = next(r for r in dengue.score(copies) if r["city"] == "Rio de Janeiro")
        self.assertFalse(row["settled"])
        self.assertEqual(row["compared_with"], row["latest_count"])

    def test_a_forecast_is_scored_only_against_its_own_week(self):
        copies = self.copies()
        for row in dengue.score(copies):
            self.assertEqual(date.fromisoformat(row["for"]) - date.fromisoformat(row["from"]), timedelta(days=28))
            copy = next(c for c in copies if c["frozen"] == row["latest_frozen"])
            week = next(w for w in next(v for v in copy["cities"].values() if v["name"] == row["city"])["weeks"] if w["start"] == row["for"])
            self.assertEqual(week["cases"], row["latest_count"])


class Running(unittest.TestCase):
    def run_once(self, folder, saved, today):
        class Now(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(today.year, today.month, today.day, 12, tzinfo=timezone.utc)

        with mock.patch.object(dengue, "datetime", Now), mock.patch("sys.argv", ["dengue.py", "--output", str(folder), "--offline", str(saved)]):
            return dengue.main()

    def test_a_copy_is_never_replaced_and_a_bad_answer_writes_nothing(self):
        with tempfile.TemporaryDirectory() as name:
            folder, saved = Path(name) / "out", Path(name) / "saved"
            saved.mkdir()
            today = FIRST + timedelta(days=7 * 620 + 3)
            for i, code in enumerate(dengue.CITIES):
                (saved / f"{code}.json").write_text(json.dumps(answer(shift=10 * i)), encoding="utf-8")
            self.assertEqual(self.run_once(folder, saved, today), 0)
            target = folder / "dengue" / f"{(FIRST + timedelta(days=7 * 619)).isoformat()}.json"
            first = target.read_text(encoding="utf-8")
            # The same week arrives again with a larger count for its newest week.
            for i, code in enumerate(dengue.CITIES):
                (saved / f"{code}.json").write_text(json.dumps(answer(shift=10 * i, last_cases=180)), encoding="utf-8")
            self.assertEqual(self.run_once(folder, saved, today + timedelta(days=1)), 0)
            self.assertEqual(target.read_text(encoding="utf-8"), first)
            # One city answers with a hole: no new file, and the old one stays.
            (saved / "1302603.json").write_text(json.dumps(answer(621, drop=100)), encoding="utf-8")
            self.assertEqual(self.run_once(folder, saved, today + timedelta(days=7)), 1)
            self.assertEqual([p.name for p in sorted((folder / "dengue").glob("20*.json"))], [target.name])

    def test_the_scores_file_lists_each_forecast_that_a_later_copy_can_judge(self):
        with tempfile.TemporaryDirectory() as name:
            folder, saved = Path(name) / "out", Path(name) / "saved"
            saved.mkdir()
            for size in (620, 624, 626):
                for i, code in enumerate(dengue.CITIES):
                    (saved / f"{code}.json").write_text(json.dumps(answer(size, shift=10 * i)), encoding="utf-8")
                self.assertEqual(self.run_once(folder, saved, FIRST + timedelta(days=7 * size + 3)), 0)
            scores = json.loads((folder / "dengue" / "scores.json").read_text(encoding="utf-8"))
            # The first copy is judged by the two later ones. The second and third have no later copy with their week.
            self.assertEqual(scores["scored"], len(dengue.CITIES))
            self.assertEqual({row["from"] for row in scores["forecasts"]}, {(FIRST + timedelta(days=7 * 619)).isoformat()})


if __name__ == "__main__":
    unittest.main()
