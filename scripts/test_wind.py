import unittest
from wind import attach_turbines, compact, plant_key


def turbine(case, code="123", quality=3, lat="36.123456"):
    return dict(case_id=str(case), eia_id=code, ylat=lat, xlong="-101.324005",
                t_conf_loc=str(quality), t_conf_atr="2", p_name="Example",
                t_state="TX", t_county="Test", t_manu="Example", t_model="A",
                t_cap="2500", t_hh="", t_rd="110.4", p_year="2021", t_offshore="0")


class Wind(unittest.TestCase):
    def test_hybrid_site_and_offshore_units(self):
        self.assertEqual(plant_key(123, "WT"), plant_key("123", "WS"))
        self.assertNotEqual(plant_key(123, "CT"), plant_key(123, "WT"))
        self.assertEqual(plant_key(123, "CT"), "123")

    def test_turbine_positions_preserve_precision_and_unknowns(self):
        data = compact([turbine(1), turbine(2, quality=2)], "2026-09-28")
        self.assertEqual(len(data["specs"]), 1)
        self.assertEqual(data["specs"][0][6:9], (2500, None, 110.4))
        self.assertEqual(data["cells"]["36,-102"][1], [36.123456, -101.324005, 2, 0, 2, 2])

    def test_no_proximity_matches_or_low_confidence_counts(self):
        points = compact([turbine(1), turbine(2, code=""), turbine(3, quality=1),
                          turbine(4, code="999"), turbine(5, quality=2)], "2026-09-28")
        data = {"rows": [["123", "Hybrid", "thermal"], ["w123", "Hybrid", "wind"],
                         ["w456", "Next door", "wind"]]}
        attach_turbines(data, points)
        self.assertEqual(data["wind"]["count"], 5)
        self.assertEqual(data["wind"]["farms"], {"w123": [1, 36.123456, -101.324005]})

    def test_invalid_coordinates_or_duplicate_ids_rejected(self):
        for rows in ([turbine(1), turbine(1)], [turbine(1, lat="nan")], [turbine(2, lat="100")]):
            with self.assertRaises(ValueError):
                compact(rows, "2026-09-28")
