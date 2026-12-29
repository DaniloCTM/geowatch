import unittest
from datetime import date

from water_tests import FIELDS, check, samples, summary

CODES = {"320530": "3205309", "530010": "5300108"}


def row(day, result="AUSENTE", kind="SAA", address="Rua A, 10", town="320530", what="Escherichia coli", supply="S1"):
    return [town, kind, supply, address, day + " 00:00:00", what, result]


def run(*rows, today=date(2026, 12, 20)):
    return summary(samples([FIELDS, *rows]), CODES, today)


class WaterTestChecks(unittest.TestCase):
    def test_the_last_year_is_counted_by_kind_of_supply(self):
        start, end, rows = run(
            row("2025/12/01"),
            row("2025/12/17", "PRESENTE"),
            row("2026/12/15"),
            row("2026/06/01", "PRESENTE", "SAI"),
            row("2026/12/16", "AUSENTE", "SAC", town="530020"),
            row("2026/12/18", what="Turbidez", result="1,2"),
        )
        self.assertEqual((start, end), (date(2025, 12, 17), date(2026, 12, 16)))
        self.assertEqual(rows["3205309"], ["2026-12-15", 2, 1, 1, 1, 2, 2])
        self.assertEqual(rows["5300108"], ["2026-12-16", 0, 0, 1, 0, 0, 0])

    def test_a_later_test_needs_the_same_supply_and_address_on_another_day(self):
        failed = row("2026/05/01", "PRESENTE")
        for other, again in (
            (row("2026/05/20", address="RUA A 10"), 1),
            (row("2026/05/20", address="rua á, 10."), 1),
            (row("2026/05/01"), 0),
            (row("2026/04/01"), 0),
            (row("2026/05/20", address="Rua A, 11"), 0),
            (row("2026/05/20", supply="S2"), 0),
        ):
            self.assertEqual(run(failed, other)[2]["3205309"][5:], [1, again], other)
        blank = row("2026/05/01", "PRESENTE", address=" ")
        self.assertEqual(run(blank, row("2026/05/20", address=" "))[2]["3205309"][5:], [0, 0])

    def test_a_date_after_today_is_left_out(self):
        self.assertEqual(run(row("2026/12/10"), row("2027/12/10"))[1], date(2026, 12, 10))

    def test_unexpected_input_stops_the_build(self):
        with self.assertRaises(ValueError):
            run(row("2026/05/01", "TALVEZ"))
        with self.assertRaises(ValueError):
            run(row("2026/05/01", town="999999"))
        with self.assertRaises(ValueError):
            list(samples([FIELDS[1:]]))

    def test_a_short_file_does_not_replace_the_previous_copy(self):
        full = {str(i): ["2026-12-01", 100, 0, 0, 0, 0, 0] for i in range(5000)}
        check(full, None)
        check(full, full)
        with self.assertRaises(ValueError):
            check(dict(list(full.items())[:4400]), full)
        with self.assertRaises(ValueError):
            check({k: ["2026-12-01", 45, 0, 0, 0, 0, 0] for k in full}, full)
        with self.assertRaises(ValueError):
            check({}, None)


if __name__ == "__main__":
    unittest.main()
