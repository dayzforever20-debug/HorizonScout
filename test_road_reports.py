import unittest

from road_reports import parse_report


class NarrowStreetReportTest(unittest.TestCase):
    def test_accepts_narrow_streets_and_double_sided_parking_in_north_minneapolis(self):
        for condition in ('narrow', 'narrow_parking'):
            with self.subTest(condition=condition):
                self.assertEqual(parse_report({'condition': condition, 'lat': 45.00721, 'lng': -93.29874}),
                                 (condition, 45.0072, -93.2987))

    def test_rejects_narrow_street_report_outside_minnesota(self):
        with self.assertRaisesRegex(ValueError, 'inside the Minnesota pilot area'):
            parse_report({'condition': 'narrow_parking', 'lat': 43.0731, 'lng': -89.4012})
