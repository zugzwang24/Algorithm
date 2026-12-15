"""Rebuilding the station and charger join without the nationwide source files."""

import csv
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sites/ev-routing"))
from join_chargers import CHARGER_FIELDS, STATION_FIELDS, join_chargers


def write_csv(path, rows, encoding):
    with path.open("w", encoding=encoding, newline="") as stream:
        csv.writer(stream).writerows(rows)


class JoinChargersTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        folder = Path(self.tmp.name)
        self.stations, self.capacity, self.out = (folder / f for f in ("s.csv", "c.csv", "out.csv"))
        write_csv(self.stations, [STATION_FIELDS, ["01", "역, 공영", "주소", "37.500", "127.0"]],
                  "cp949")

    def test_joins_by_station_id_preserving_text_order_and_multiple_chargers(self):
        write_csv(self.capacity, [CHARGER_FIELDS, ["01", "b", "100", "급속"],
                                  ["1", "c", "100", "급속"], ["01", "a", "7", "완속"]], "utf-8-sig")
        self.assertEqual(join_chargers(self.stations, self.capacity, self.out), (1, 2, 1))
        with self.out.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual([(r["station_id"], r["charger_id"], r["rated_power_kw"]) for r in rows],
                         [("01", "b", "100"), ("01", "a", "7")])
        self.assertEqual((rows[0]["latitude"], rows[0]["station_name"]), ("37.500", "역, 공영"))

    def test_ambiguous_or_unusable_input_preserves_previous_output(self):
        self.out.write_text("original", encoding="utf-8")
        for rows in ([["01", "1", "7", "완속"]]*2, [["01", "2", "nan", "완속"]],
                     [["00", "3", "7", "완속"]]):
            with self.subTest(rows=rows):
                write_csv(self.capacity, [CHARGER_FIELDS, *rows], "cp949")
                with self.assertRaises(ValueError):
                    join_chargers(self.stations, self.capacity, self.out)
                self.assertEqual(self.out.read_text(encoding="utf-8"), "original")

    def test_reject_duplicate_station_id_and_overwriting_source(self):
        record = ["01", "시설", "주소", "37.55", "127"]
        write_csv(self.stations, [STATION_FIELDS, record, record], "cp949")
        with self.assertRaisesRegex(ValueError, "Duplicate station"):
            join_chargers(self.stations, self.capacity, self.out)
        with self.assertRaisesRegex(ValueError, "differ"):
            join_chargers(self.stations, self.capacity, self.stations)
