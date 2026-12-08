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


class WinterReportTest(unittest.TestCase):
    def test_new_report_types(self):
        from road_reports import REPORT_HOURS
        for condition,hours in [('black_ice',2),('icy_intersection',2),('untreated_winter',3),('loss_traction',2),('crash_report',1)]:
            with self.subTest(condition=condition):
                self.assertEqual(parse_report({'condition':condition,'lat':45.00721,'lng':-93.29874}),(condition,45.0072,-93.2987))
                self.assertEqual(REPORT_HOURS[condition],hours)
    def test_invalid_or_outside_reports(self):
        for payload in [{'condition':'confirmed_untreated','lat':45.0,'lng':-93.3},{'condition':'black_ice','lat':43.07,'lng':-89.4},{'condition':'black_ice','lat':float('nan'),'lng':-93.3}]:
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError): parse_report(payload)

    def test_blowing_snow_reports_across_minnesota(self):
        from road_reports import REPORT_HOURS
        for condition,hours in [('blowing_snow',1),('snow_drift',2),('whiteout',1)]:
            for lat,lng in [(43.65,-94.46),(45.56,-94.16),(46.8,-92.1),(44.16,-93.99)]:
                with self.subTest(condition=condition,lat=lat,lng=lng):
                    self.assertEqual(parse_report({'condition':condition,'lat':lat,'lng':lng}),(condition,lat,lng))
                    self.assertEqual(REPORT_HOURS[condition],hours)
