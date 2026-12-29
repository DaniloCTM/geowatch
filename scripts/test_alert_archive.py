import io
from contextlib import redirect_stdout
import tempfile
import unittest
import xml.etree.ElementTree as ElementTree
from datetime import datetime, timedelta, timezone
from pathlib import Path

from alert_archive import encode, load, merge, missing, outlines, parse, reduce, save

NOW = datetime(2026, 12, 29, 20, 0, tzinfo=timezone.utc)
SQUARE = "-20.0,-40.0 -20.0,-39.0 -19.0,-39.0 -19.0,-40.0 -20.0,-40.0"


def entry(
    number=1, sent=NOW, kind="Alert", year=2026, extra="", polygons=(SQUARE,), scope="Public",
    status="Actual", text="Longer text", local=None,
):
    local = local or sent.astimezone(timezone(timedelta(hours=-3))).isoformat()
    shapes = "".join(f"<polygon>{p}</polygon>" for p in polygons)
    return f"""<entry><content><alert xmlns="urn:oasis:names:tc:emergency:cap:1.2">
      <identifier>{number}/{year}</identifier><sent>{local}</sent><status>{status}</status>
      <msgType>{kind}</msgType><scope>{scope}</scope>{extra}
      <info><event>CHUVAS INTENSAS</event><severity>Severe</severity><urgency>Expected</urgency>
      <certainty>Likely</certainty><onset>{local}</onset><expires>{local}</expires>
      <senderName>Defesa Civil de Teste</senderName><headline>Short &amp; clear</headline>
      <description>{text}</description><instruction>Call 199</instruction>
      <area><areaDesc>Cidade/ES</areaDesc>{shapes}
      <geocode><valueName>IBGE</valueName><value>3205309</value></geocode></area></info>
      </alert></content></entry>"""


def feed(*entries, updated=NOW):
    stamp = updated.strftime("%Y-%m-%dT%H:%M:%SZ")
    return f'<feed xmlns="http://www.w3.org/2005/Atom"><updated>{stamp}</updated>{"".join(entries)}</feed>'.encode()


def read(*entries, at=NOW):
    rows, _, problems = parse(feed(*entries, updated=at), at)
    if problems:
        raise ValueError(problems)
    return rows


def add(days, *entries, at=NOW):
    rows, listed, _ = parse(feed(*entries, updated=at), at)
    return merge(days, rows, listed, at)


def decode(text):
    values, value, shift = [], 0, 0
    for letter in text:
        code = ord(letter) - 63
        value |= (code & 31) << shift
        shift += 5
        if code < 32:
            values.append(~(value >> 1) if value & 1 else value >> 1)
            value = shift = 0
    points, lat, lng = [], 0, 0
    for a, b in zip(values[::2], values[1::2]):
        lat, lng = lat + a, lng + b
        points.append((lat / 1e5, lng / 1e5))
    return points


class AlertArchiveChecks(unittest.TestCase):
    def test_words_times_and_codes_stay_as_published(self):
        row = read(entry(7))[0]
        self.assertEqual(row["id"], "7/2026")
        self.assertEqual(row["sent"], "2026-12-29T17:00:00-03:00")
        self.assertEqual((row["headline"], row["description"]), ("Short & clear", "Longer text"))
        self.assertEqual((row["instruction"], row["source"]), ("Call 199", "Defesa Civil de Teste"))
        self.assertEqual((row["place"], row["ibge"]), ("Cidade/ES", ["3205309"]))
        self.assertEqual(row["read"], "2026-12-29T20:00Z")
        self.assertNotIn("status", row)

    def test_a_cancellation_without_details_is_kept_with_its_reference(self):
        text = entry(8, kind="Cancel", extra="<references>x,7/2026,y</references>")
        text = text[: text.index("<info>")] + text[text.index("</info>") + 7 :]
        row = read(text)[0]
        self.assertEqual((row["type"], row["references"], row["outlines"]), ("Cancel", "x,7/2026,y", []))

    def test_only_explicitly_public_alerts_reach_the_archive_index_or_logs(self):
        for scope in ("Restricted", "Private", "", "Unknown", "public", "Public</scope><scope>Restricted", None):
            secret = entry(999, scope=scope, text="synthetic private content")
            if scope is None:
                secret = secret.replace("<scope>None</scope>", "")
            with self.subTest(scope=scope), redirect_stdout(io.StringIO()) as log:
                rows, listed, problems = parse(feed(entry(1, status="Test"), secret), NOW)
                self.assertEqual(listed, {"1/2026"})
                self.assertEqual(problems, [])
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["status"], "Test")
                days = {}
                merge(days, rows, listed, NOW)
                self.assertNotIn("synthetic private content", str(days) + log.getvalue())
                self.assertNotIn("999/2026", str(days) + log.getvalue())
                self.assertIn("Skipped 1", log.getvalue())

    def test_line_breaks_stay_as_published(self):
        self.assertEqual(read(entry(text=" One.\n- Two. "))[0]["description"], "One.\n- Two.")

    def test_a_message_that_cannot_be_read_does_not_hold_back_the_others(self):
        no_zone = entry(3, local="2026-12-29T17:00:00")
        rows, listed, problems = parse(feed(entry("abc"), entry(2), no_zone), NOW)
        self.assertEqual([row["id"] for row in rows], ["2/2026"])
        self.assertEqual(listed, {"abc/2026", "2/2026", "3/2026"})
        self.assertEqual([text.split(",")[0] for text in problems], ["Not saved: abc/2026", "Not saved: 3/2026"])

    def test_an_area_that_cannot_be_read_does_not_cost_the_message(self):
        for bad in ("-20,-40 x,y -20,-40 -21,-40", "-20,-40 1e999,0 0,0 1,1", "-20,-40,5 1,2 3,4 5,6"):
            row = read(entry(polygons=(bad, SQUARE)))[0]
            self.assertEqual((row["unread_polygons"], len(row["outlines"])), ([bad], 1))
        circle = entry(polygons=()).replace("</areaDesc>", "</areaDesc><circle>-20,-40 5</circle>")
        self.assertEqual(read(circle)[0]["circles"], ["-20,-40 5"])

    def test_an_answer_that_looks_wrong_stops_the_run(self):
        with self.assertRaisesRegex(ValueError, "stopped at"):
            parse(feed(entry(), updated=NOW - timedelta(hours=3)), NOW)
        with self.assertRaisesRegex(ValueError, "Not the alert feed"):
            parse(b"<html/>", NOW)
        with self.assertRaises(ElementTree.ParseError):
            parse(feed(entry())[:-20], NOW)

    def test_a_second_reading_adds_only_what_is_new(self):
        days, later = {}, NOW + timedelta(hours=3)
        self.assertEqual(add(days, entry(2)), {"2026-12-29"})
        self.assertEqual(add(days, entry(2), at=later), set())
        self.assertEqual(add(days, entry(2), entry(1), at=later), {"2026-12-29"})
        self.assertEqual([row["id"] for row in days["2026-12-29"]], ["1/2026", "2/2026"])
        self.assertEqual(days["2026-12-29"][1]["read"], "2026-12-29T20:00Z")

    def test_a_message_that_changes_keeps_both_versions(self):
        days, later = {}, NOW + timedelta(hours=1)
        add(days, entry(1), entry(2))
        add(days, entry(1, kind="Cancel", text="Over"), entry(2), at=later)
        self.assertEqual(add(days, entry(1, kind="Cancel", text="Over"), entry(2), at=later), set())
        saved = [(row["id"], row["type"], row["read"]) for row in days["2026-12-29"]]
        self.assertEqual(
            saved,
            [
                ("1/2026", "Alert", "2026-12-29T20:00Z"),
                ("1/2026", "Cancel", "2026-12-29T21:00Z"),
                ("2/2026", "Alert", "2026-12-29T20:00Z"),
            ],
        )

    def test_a_message_belongs_to_the_day_it_was_sent_in_brasilia(self):
        days = {}
        add(days, entry(1, sent=datetime(2026, 12, 29, 1, 0, tzinfo=timezone.utc)))
        self.assertEqual(list(days), ["2026-12-28"])

    def test_leaving_the_feed_early_is_noted_and_aging_out_is_not(self):
        days, later = {}, NOW + timedelta(hours=3)
        add(days, entry(1), entry(2, sent=NOW - timedelta(hours=10)), entry(4))
        # Message 4 is still in the feed, but can no longer be read.
        add(days, entry(3, sent=later), entry(4, local="soon"), at=later)
        saved = {row["id"]: row for rows in days.values() for row in rows}
        self.assertEqual(saved["1/2026"]["left"], "2026-12-29T23:00Z")
        self.assertNotIn("left", saved["2/2026"])
        self.assertNotIn("left", saved["4/2026"])
        add(days, entry(1), at=later)
        self.assertNotIn("left", saved["1/2026"])

    def test_an_empty_feed_does_not_mark_everything_as_withdrawn(self):
        days = {}
        add(days, entry(1))
        self.assertEqual(add(days, at=NOW + timedelta(hours=1)), set())
        self.assertNotIn("left", days["2026-12-29"][0])

    def test_holes_in_the_numbers_are_messages_not_saved(self):
        index = missing({}, read(entry(5), entry(6)))
        self.assertEqual(index, {"last": {"2026": 6}, "missing": []})
        index = missing(index, read(entry(6), entry(9)))
        self.assertEqual(index["missing"], ["7/2026", "8/2026"])
        index = missing(index, read(entry(8)))
        self.assertEqual(index, {"last": {"2026": 9}, "missing": ["7/2026"]})

    def test_a_new_year_may_continue_or_restart_the_numbers(self):
        index = missing({}, read(entry(500)))
        goes_on = missing(index, read(entry(500), entry(502, year=2027)))
        self.assertEqual(goes_on["missing"], ["501/2027"])
        self.assertEqual(missing(goes_on, read(entry(501)))["missing"], [])
        for _ in range(2):
            index = missing(index, read(entry(500), entry(1, year=2027), entry(2, year=2027)))
            self.assertEqual(index, {"last": {"2026": 500, "2027": 2}, "missing": []})

    def test_a_reduced_outline_stays_close_to_the_original(self):
        steps = 4000
        ring = [(-20 + i / steps, -40 + (i % 2) * 0.002) for i in range(steps)] + [(-19, -39), (-20, -39), (-20, -40)]
        small = reduce(ring, 0.01)
        self.assertLess(len(small), 12)
        self.assertEqual((small[0], small[-1]), (ring[0], ring[-1]))
        for corner in ((-19, -39), (-20, -39)):
            self.assertIn(corner, small)

    def test_outlines_can_be_read_back_and_slivers_are_dropped(self):
        sliver = "-10.0,-50.0 -10.0,-49.999 -9.999,-49.999 -10.0,-50.0"
        saved, unread = outlines([SQUARE, sliver, "-1,-1 -1,-1"])
        self.assertEqual((len(saved), unread), (1, []))
        self.assertEqual(decode(saved[0])[1], (-20.0, -39.0))
        self.assertEqual(decode(encode([(-20.1234, -40.5678)])), [(-20.123, -40.568)])

    def test_files_are_written_whole_and_read_back(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "2026-12-29.json"
            rows = read(entry(1), entry(2))
            save(path, rows)
            problems = []
            self.assertEqual(load(path, [], problems), rows)
            self.assertEqual(len(path.read_text(encoding="utf-8").splitlines()), 4)
            self.assertEqual([p.name for p in Path(folder).iterdir()], [path.name])
            self.assertEqual(load(Path(folder) / "none.json", {}, problems), {})
            path.write_text("[\n{", encoding="utf-8")
            self.assertEqual(load(path, [], problems), [])
            self.assertEqual(problems, ["Damaged file set aside: 2026-12-29.json"])
            self.assertEqual([p.name for p in Path(folder).iterdir()], ["2026-12-29.damaged"])


if __name__ == "__main__":
    unittest.main()
