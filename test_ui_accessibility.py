"""Static regression checks for UI accessibility fixes in index.html.

These guard CSS rules that a browser audit (axe-core + mobile viewport
checks) showed were needed. They read the file only; no server or browser.
"""
from pathlib import Path
import re
import unittest

INDEX = (Path(__file__).parent / 'index.html').read_text(encoding='utf-8')


class DayThemeContrastTests(unittest.TestCase):
    def test_plan_a_trip_link_stays_white_in_day_theme(self):
        # The generic day-theme link colour rule uses :is(...) with an ID
        # selector inside, which gives it ID-level specificity. The home
        # call-to-action override must outrank it, or "Plan a trip" renders
        # dark green on dark green (contrast 1.12:1).
        generic = re.search(r'html\[data-hs-theme=day\] :is\(([^)]*)\)\{color:#07594b\}', INDEX)
        self.assertIsNotNone(generic)
        if '#' in generic.group(1):
            self.assertIn('html[data-hs-theme=day] #home.welcome a:not(.secondary){color:white}', INDEX)

    def test_home_section_keeps_id_used_by_contrast_override(self):
        self.assertRegex(INDEX, r'<section class="welcome"[^>]*id="home"')


class TouchTargetAndReflowTests(unittest.TestCase):
    def test_disclosure_summaries_are_at_least_44px_tall(self):
        self.assertIn('details>summary{min-height:44px', INDEX)

    def test_checkboxes_and_radios_are_at_least_24px(self):
        self.assertIn('input:is([type=checkbox],[type=radio]){min-width:24px;min-height:24px}', INDEX)

    def test_form_controls_never_exceed_their_container(self):
        # Prevents sideways scrolling with Extra large text on 360px phones.
        self.assertIn(':is(input,select,textarea){max-width:100%}', INDEX)

    def test_home_links_wrap_instead_of_overflowing(self):
        self.assertIn('.welcome nav>a{max-width:100%;min-width:0;flex-wrap:wrap;overflow-wrap:anywhere}', INDEX)


if __name__ == '__main__':
    unittest.main()
