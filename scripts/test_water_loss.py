import io
import unittest
import zipfile

from water_loss import cells, city, inside_ring, outline, table

VOLUMES = dict(GTA1001=100.0, GTA1002=100.0, GTA1003=0.0, GTA1009=4.0, GTA1203=57.0,
               GTA1207=1.0, GTA1211=16.0, GTA0003=94.0)
RATIOS = dict(IAG2013=28.85, IAG2015=874.4)


class WaterLossChecks(unittest.TestCase):
    def test_the_same_loss_is_read_over_what_enters_and_over_what_stays(self):
        row = city("3201308", "Cariacica", "U", VOLUMES, RATIOS)
        self.assertEqual((row["lost"], row["published"], row["stays"]), (30, 28.8, 63.8))
        self.assertEqual((row["liters"], row["untreated"]), (874, 0))
        alone = city("1", "A", "U", VOLUMES | dict(GTA1203=0.0, GTA1211=73.0), RATIOS)
        self.assertEqual(alone["published"], alone["stays"])

    def test_a_figure_that_does_not_give_the_published_loss_stops_the_build(self):
        for volumes, ratios in (
            (VOLUMES, RATIOS | dict(IAG2013=30.0)),
            (VOLUMES, RATIOS | dict(IAG2013=None)),
            (VOLUMES, RATIOS | dict(IAG2015=900.0)),
            (VOLUMES | dict(GTA1211=None), RATIOS),
            (VOLUMES | dict(GTA1002=None), RATIOS),
            (VOLUMES | dict(GTA1203=104.0), RATIOS),
            (VOLUMES | dict(GTA1211=60.0), RATIOS | dict(IAG2013=-13.5)),
            ({k: v * 1000 for k, v in VOLUMES.items() if k != "GTA0003"} | dict(GTA0003=94.0), RATIOS),
        ):
            with self.assertRaises(ValueError):
                city("1", "A", "U", volumes, ratios)

    def test_a_city_that_buys_all_its_water_may_leave_the_treated_volumes_blank(self):
        bought = VOLUMES | dict(GTA1001=0.0, GTA1002=None, GTA1003=None, GTA1009=104.0)
        row = city("1", "A", "U", bought, RATIOS)
        self.assertEqual((row["enters"], row["lost"], row["untreated"]), (104, 30, 0))

    def test_untreated_water_marks_the_city(self):
        row = city("1", "A", "U", VOLUMES | dict(GTA1002=76.0, GTA1003=4.0), RATIOS)
        self.assertEqual(row["untreated"], 20)
        self.assertEqual(city("1", "A", "U", VOLUMES | dict(GTA1002=99.5), RATIOS)["untreated"], 0)

    def test_the_columns_are_found_by_code_and_every_city_must_be_there_once(self):
        rows = [{"E": "Data de publicação: 18/12/2026"}, {"A": "IBGE", "C": "X1", "D": "X2"}, {"A": 11.0, "C": 5.0}, {"A": "22", "D": 7.0}]
        day, found = table(rows, ["X1", "X2"], {"11": "", "22": ""})
        self.assertEqual(day, "2026-12-18")
        self.assertEqual(found, {"11": {"X1": 5.0, "X2": None}, "22": {"X1": None, "X2": 7.0}})
        with self.assertRaises(ValueError):
            table(rows, ["X1", "X2"], {"33": ""})
        for wrong in (rows + [rows[2]], rows[1:]):
            with self.assertRaises(ValueError):
                table(wrong, ["X1", "X2"], {"11": "", "22": ""})

    def test_a_workbook_row_keeps_text_numbers_and_gaps_apart(self):
        space = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
        book = io.BytesIO()
        with zipfile.ZipFile(book, "w") as files:
            files.writestr("xl/sharedStrings.xml", f"<sst {space}><si><t> Viana </t></si></sst>")
            files.writestr(
                "xl/worksheets/sheet1.xml",
                f'<worksheet {space}><sheetData><row r="1"><c r="A1" t="s"><v>0</v></c>'
                '<c r="B1"/><c r="AC1"><v>2.5</v></c></row></sheetData></worksheet>',
            )
        self.assertEqual(list(cells(book.getvalue())), [{"A": "Viana", "AC": 2.5}])

    def test_the_outline_drops_far_islands_and_gives_a_middle_point(self):
        square = [[-40.0, -20.0], [-40.0, -21.0], [-41.0, -21.0], [-41.0, -20.0]]
        island = [[-29.0 + x / 10, y] for x, y in square]
        near = [[x + 0.5, y] for x, y in square[:3]]
        mesh = dict(features=[dict(geometry=dict(type="MultiPolygon", coordinates=[[island], [square], [near]]))])
        shape = outline(mesh)
        self.assertEqual(shape["at"], [-20.5, -40.5])
        self.assertEqual(shape["rings"], [[[y, x] for x, y in ring] for ring in (square, near)])


    def test_a_concave_city_places_its_label_point_inside_its_own_ring(self):
        # C-shaped polygon whose geometric centroid lies outside the ring.
        crescent = [
            [-46.6, -23.6], [-46.4, -23.6], [-46.4, -23.65], [-46.55, -23.65],
            [-46.55, -23.75], [-46.4, -23.75], [-46.4, -23.8], [-46.6, -23.8],
        ]
        mesh = dict(features=[dict(geometry=dict(type="Polygon", coordinates=[crescent]))])
        shape = outline(mesh)
        self.assertTrue(inside_ring(shape["at"], shape["rings"][0]))


if __name__ == "__main__":
    unittest.main()
