import re
import unittest
from reservoirs import DAYS, recent_files, refuse_loss, reservoirs


def ceg(value):
    m = re.search(r"\.(\d{6,})-", value)
    return m[1] if m else None


def number(value):
    return float(value) if value else None


def plant(site, code):
    row = [""] * 24
    row[5], row[23] = f"UHE.PH.ES.{code}-0.01", site
    return row


def reading(day, site="AAA", kind="RCU", level="55.1", storage="80", inflow="10", outflow="9"):
    row = [""] * 25
    row[2], row[5], row[6], row[9] = kind, site, "LAKE  ", day
    row[10], row[12], row[13], row[17] = level, storage, inflow, outflow
    return row


def build(plants, registry, daily, today="2027-01-31"):
    return reservoirs(plants, registry, daily, ceg, number, today)


class ReservoirChecks(unittest.TestCase):
    def test_verified_match_keeps_dates_and_gaps(self):
        data = build({"000001"}, [plant("AAA", "000001")],
                     [reading("2026-12-25"), reading("2026-12-27", storage="82.5")])
        self.assertEqual(len(data["days"]), DAYS)
        self.assertEqual(data["days"][-3:], ["2026-12-25", "2026-12-26", "2026-12-27"])
        name, stores, level, storage, inflow, outflow = data["sites"]["AAA"]
        self.assertEqual((name, stores), ("LAKE", True))
        self.assertEqual(storage[-3:], [80, None, 82.5])
        self.assertEqual(data["plants"], {"000001": ["AAA"]})

    def test_registry_spaces_do_not_break_the_match(self):
        data = build({"000001"}, [plant("AAA ", "000001")], [reading("2026-12-27", site="AAA")])
        self.assertIn("AAA", data["sites"])

    def test_several_plants_share_a_reservoir(self):
        data = build({"000001", "000002"}, [plant("AAA", "000001"), plant("AAA", "000002")],
                     [reading("2026-12-27")])
        self.assertEqual(data["plants"], {"000001": ["AAA"], "000002": ["AAA"]})

    def test_names_never_match_and_unknown_sites_are_left_out(self):
        data = build({"000001"}, [plant("AAA", "000001")],
                     [reading("2026-12-27"), reading("2026-12-27", site="BBB")])
        self.assertEqual(list(data["sites"]), ["AAA"])

    def test_a_file_that_matches_nothing_is_an_error_not_an_empty_result(self):
        with self.assertRaises(ValueError):
            build({"000009"}, [plant("AAA", "000001")], [reading("2026-12-27")])

    def test_not_a_number_is_missing(self):
        site = build({"000001"}, [plant("AAA", "000001")],
                     [reading("2026-12-27", inflow="NaN", outflow="inf")])["sites"]["AAA"]
        self.assertEqual((site[4][-1], site[5][-1]), (None, None))

    def test_run_of_river_has_no_storage(self):
        site = build({"000001"}, [plant("AAA", "000001")],
                     [reading("2026-12-27", kind="FIO", storage="1643.33")])["sites"]["AAA"]
        self.assertFalse(site[1])
        self.assertEqual(site[3][-1], None)
        self.assertEqual(site[4][-1], 10)

    def test_impossible_storage_is_missing_not_clipped(self):
        for storage in ("-8.4", "250"):
            site = build({"000001"}, [plant("AAA", "000001")],
                         [reading("2026-12-27", storage=storage)])["sites"]["AAA"]
            self.assertIsNone(site[3][-1])
            self.assertEqual(site[2][-1], 55.1)

    def test_a_day_without_readings_is_not_the_last_day(self):
        empty = reading("2026-12-28", level="", storage="", inflow="", outflow="")
        data = build({"000001"}, [plant("AAA", "000001")], [reading("2026-12-27"), empty])
        self.assertEqual(data["days"][-1], "2026-12-27")

    def test_discarded_storage_alone_cannot_advance_the_date(self):
        for kind, storage in (("FIO", "60"), ("RCU", "-8.4")):
            with self.subTest(kind=kind):
                empty = reading("2026-12-28", kind=kind, level="", storage=storage,
                                inflow="", outflow="")
                data = build({"000001"}, [plant("AAA", "000001")],
                             [reading("2026-12-27", kind=kind, inflow="0"), empty])
                self.assertEqual(data["days"][-1], "2026-12-27")
                self.assertEqual(data["sites"]["AAA"][4][-1], 0)
                with self.assertRaises(ValueError):
                    build({"000001"}, [plant("AAA", "000001")], [empty])

    def test_a_reservoir_that_stopped_reporting_is_left_out(self):
        data = build({"000001", "000002"}, [plant("AAA", "000001"), plant("BBB", "000002")],
                     [reading("2026-11-01"), reading("2026-12-27", site="BBB")])
        self.assertEqual(data["plants"], {"000002": ["BBB"]})

    def test_a_cut_file_does_not_replace_better_readings(self):
        plants = [plant(name, f"00000{n}") for n, name in enumerate("ABCDEFGHIJ", 1)]
        keys = {f"00000{n}" for n in range(1, 10)} | {"0000010"}
        def days(day, names):
            return build(keys, plants, [reading(day, site=name) for name in names])
        good = days("2026-12-27", "ABCDEFGHIJ")
        for day, names in (("2025-12-31", "ABCDEFGHIJ"), ("2026-12-28", "A")):
            with self.subTest(day), self.assertRaises(ValueError):
                refuse_loss(days(day, names), good)
        for old in (None, good):
            newer = days("2026-12-28", "ABCDEFGHI")
            self.assertIs(refuse_loss(newer, old), newer)
        # Reservoirs that leave the file for good hold the update for 14 days, not forever.
        with self.assertRaises(ValueError):
            refuse_loss(days("2027-01-09", "ABCDE"), good)
        smaller = days("2027-01-10", "ABCDE")
        self.assertIs(refuse_loss(smaller, good), smaller)

    def test_a_row_dated_in_the_future_is_left_out(self):
        data = build({"000001"}, [plant("AAA", "000001")],
                     [reading("2026-12-27"), reading("2027-12-27")], today="2026-12-28")
        self.assertEqual(data["days"][-1], "2026-12-27")

    def test_files_are_chosen_by_year_not_by_position(self):
        base = "https://ons-aws-prod-opendata.s3.amazonaws.com/dataset/x/DADOS_"
        files = [dict(url=base + name) for name in
                 ("2025.csv", "2026.csv", "2026.xlsx", "1958.csv", "1959.csv")]
        self.assertEqual([year for year, _ in recent_files(files)], [2025, 2026])
        with self.assertRaises(ValueError):
            recent_files([dict(url="https://example.com/DADOS_2026.csv")])


if __name__ == "__main__":
    unittest.main()
