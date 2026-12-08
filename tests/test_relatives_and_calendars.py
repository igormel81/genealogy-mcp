import unittest
from pathlib import Path

from genealogy_mcp.project import relatives
from genealogy_mcp.server import convert_calendar, project_relatives


class RecordedFamilyLinks(unittest.TestCase):
    def test_gedcom_in_both_directions(self):
        path = str(Path(__file__).with_name("sample.ged").resolve())
        parents = project_relatives(path, "I3", "ancestors")
        self.assertEqual([(p["id"], p["via_person_id"], p["family_id"]) for p in parents["items"]],
                         [("I1", "I3", "F1"), ("I2", "I3", "F1")])
        self.assertEqual(project_relatives(path, "I2", "descendants")["items"][0]["id"], "I3")
        self.assertIn("error", project_relatives(path, "I99", "ancestors"))

    def test_cycles_shared_ancestors_and_limits(self):
        data = {"people": [{"id": p} for p in "ABCD"], "families": [
            {"id": "F1", "partners": ["B", "C"], "children": ["A"]},
            {"id": "F2", "partners": ["D"], "children": ["C", "B"]},
            {"id": "F3", "partners": ["A"], "children": ["D"]}]}
        result = relatives(data, "A", "ancestors", 10, 3)
        self.assertEqual([(p["id"], p["generation"]) for p in result["items"]],
                         [("B", 1), ("C", 1), ("D", 2)])
        self.assertFalse(result["truncated"])
        self.assertTrue(relatives(data, "A", "ancestors", 2, 2)["truncated"])
        self.assertFalse(relatives(data, "A", "ancestors", 1, 2)["truncated"])


class CalendarConversion(unittest.TestCase):
    def test_julian_only_leap_day(self):
        for date in ("1900-02-29", "29.02.1900", "29 февраля 1900", "February 29, 1900"):
            with self.subTest(date=date):
                self.assertEqual(convert_calendar(date)["result"], "1900-03-13")
                self.assertIn("error", convert_calendar(date, "julian"))
        self.assertEqual(convert_calendar("1900-03-13", "julian")["result"], "1900-02-29")

    def test_invalid_and_identity(self):
        for date in ("1900-02-30", "1900-00-01", "1901-02-29", "1900-12-00"):
            self.assertIn("error", convert_calendar(date))
        for calendar in ("julian", "gregorian"):
            result = convert_calendar("1900-03-01", calendar, calendar)
            self.assertEqual((result["result"], result["difference_days"]), ("1900-03-01", 0))
