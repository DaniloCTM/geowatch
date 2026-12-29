import unittest
from datetime import date

from water_tests import FIELDS, check, repeats, samples, summary

CODES = {"320530": "3205309", "530010": "5300108"}


def row(day, result="AUSENTE", kind="SAA", address="Rua A, 10", town="320530", what="Escherichia coli",
        supply="S1", origin="SISTEMA DE DISTRIBUIÇÃO", point="Cavalete"):
    return [town, kind, supply, address, day + " 00:00:00", what, result, origin, point]


def run(*rows, today=date(2026, 12, 20)):
    return summary(samples([FIELDS, *rows]), CODES, today)


class WaterTestChecks(unittest.TestCase):
    def test_the_last_year_is_counted_by_kind_of_supply(self):
        start, end, rows, _ = run(
            row("2025/12/01"),
            row("2025/12/17", "PRESENTE"),
            row("2026/12/15"),
            row("2026/06/01", "PRESENTE", "SAI"),
            row("2026/12/16", "AUSENTE", "SAC", town="530020"),
            row("2026/12/18", what="Turbidez", result="1,2"),
        )
        self.assertEqual((start, end), (date(2025, 12, 17), date(2026, 12, 16)))
        self.assertEqual(rows["3205309"], ["2026-12-15", 2, 1, 1, 1, 2, 2, 1])
        self.assertEqual(rows["5300108"], ["2026-12-16", 0, 0, 1, 0, 0, 0, 0])

    def test_untreated_water_of_the_network_is_left_out(self):
        intake = dict(origin="PONTO DE CAPTAÇÃO")
        before = dict(point="Saída do tratamento (pré-desinfecção)")
        for raw in (intake, before):
            rows = run(row("2026/05/01"), row("2026/06/01", "PRESENTE", **raw))[2]
            self.assertEqual(rows["3205309"], ["2026-05-01", 1, 0, 0, 0, 0, 0, 0])
            # People may drink straight from a well.
            rows = run(row("2026/05/01"), row("2026/06/01", "PRESENTE", "SAI", **raw))[2]
            self.assertEqual(rows["3205309"][3:5], [1, 1])

    def test_a_later_test_needs_the_same_supply_and_address_on_another_day(self):
        failed = row("2026/05/01", "PRESENTE")
        for other, again in (
            (row("2026/05/20", address="RUA A 10"), [1, 1]),
            (row("2026/05/20", address="rua á, 10."), [1, 1]),
            (row("2026/05/20", "PRESENTE"), [1, 0]),
            (row("2026/05/01"), [0, 0]),
            (row("2026/04/01"), [0, 0]),
            (row("2026/05/20", address="Rua A, 11"), [0, 0]),
            (row("2026/05/20", supply="S2"), [0, 0]),
        ):
            counts = run(failed, other)[2]["3205309"]
            repeated = other[6] == "PRESENTE"
            self.assertEqual(counts[5:], [1 + repeated, *again], other)
        blank = row("2026/05/01", "PRESENTE", address=" ")
        self.assertEqual(run(blank, row("2026/05/20", address=" "))[2]["3205309"][5:], [0, 0, 0])

    def test_only_the_next_test_says_whether_it_was_clean(self):
        rows = run(row("2026/05/01", "PRESENTE"), row("2026/07/01"), row("2026/06/01"),
                   row("2026/06/01", "PRESENTE", supply="S1"))[2]
        # 1 May: next test on 1 June, with the bacterium in one of two samples. 1 June: clean on 1 July.
        self.assertEqual(rows["3205309"][5:], [2, 2, 1])

    def test_later_tests_are_compared_inside_each_city(self):
        rows = [("busy", True, True, True)] * 3 + [("busy", True, False, True)] * 90
        rows += [("quiet", True, True, False)] * 1 + [("quiet", True, False, False)] * 10
        # Overall 75% against 90%. In each city the two are the same.
        self.assertEqual(repeats(rows), {"piped": [75.0, 75.0]})
        rows += [("well", False, True, True), ("well", False, False, True), ("well", False, False, False)]
        self.assertEqual(repeats(rows)["other"], [100.0, 50.0])
        # A city without one of the two kinds of sample cannot be compared.
        self.assertEqual(repeats([("a", True, True, True)]), {})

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
        def country(samples=100):
            return {f"{state}{i:05}": ["2026-12-01", samples, 0, 0, 0, 0, 0, 0]
                    for state in range(11, 38) for i in range(100)}

        old = {"to": "2026-12-15", "rows": country()}
        check(country(), "2026-12-15")
        check(country(60), "2026-12-16", old)
        gone = {code: row for code, row in country().items() if not code.startswith("33")}
        fewer = {code: row for code, row in country().items() if not code.startswith("330000")}
        fewer = {code: row for code, row in fewer.items() if not code.startswith("33000")}
        for rows, end in ((gone, "2026-12-16"), (fewer, "2026-12-16"), (country(45), "2026-12-16"),
                          (country(), "2026-12-14")):
            with self.assertRaises(ValueError):
                check(rows, end, old)
        with self.assertRaises(ValueError):
            check(gone, "2026-12-16")
        with self.assertRaises(ValueError):
            check({}, "2026-12-16")


if __name__ == "__main__":
    unittest.main()
