# UI and accessibility review (December 11, 2026)

Scope: `index.html` home and planner UI on phones, for older drivers and
drivers with disabilities. Reviewed against `main` at `bd14b0c`, with draft
PR #11 (`launch-readiness-dec10`) taken into account.

## Method

- Automated: axe-core 4 (WCAG 2.0/2.1 A and AA rules plus best practices),
  run in headless Chromium with every `<details>` panel opened.
- Combinations tested: Day and Night themes × Default and Extra large text,
  at 320×640, 360×740 and 390×844 viewports.
- Horizontal overflow: any element whose right edge passes the viewport.
- Touch targets: interactive elements under 44 px tall (24 px for checkboxes
  and radios, which have separate visible labels).
- Keyboard: first 60 Tab stops checked for a visible (≥2 px) focus ring.
- The page was served statically, so backend calls (maps, accounts) were not
  available. Live routing and sign-in flows were not exercised.

## Fixed in this branch

| # | Issue | Who it affects | Fix |
|---|-------|----------------|-----|
| 1 | **"Plan a trip" home button unreadable in Day theme.** The text was dark green on dark green, a 1.12:1 contrast ratio (4.5:1 required). Cause: `html[data-hs-theme=day] :is(.fine a,.official-traffic a,#workZoneAlerts a,a)` takes the specificity of `#workZoneAlerts`, an ID, so it outranked `.welcome a:not(.secondary){color:white}`. Day is the default theme. | Everyone, especially low-vision users | Override scoped to `#home.welcome`, so it outranks the generic rule (line 8). |
| 2 | **Sideways scrolling with Extra large text.** On a 360 px phone, the saved-destination inputs (`#hsFavhome`, `#hsFavwork`, `#hsFavfavorite`) and the "Suggest a place" inputs overflowed their panels. | Users of the large-text setting | `:is(input,select,textarea){max-width:100%}` |
| 2b | **Home links can overflow at Extra large text.** No link on `main` overflows today. PR #11 adds a longer home link ("Roadside camera information / Flock / ALPR transparency…"), and when its branch was test-merged with this one, that link overflowed a 360 px screen by 12 px. | Users of the large-text setting | `.welcome nav>a{max-width:100%;min-width:0;flex-wrap:wrap;overflow-wrap:anywhere}` |
| 3 | **Small tap targets.** 21–29 `<summary>` toggles were 31 px tall. `#hsAccessOnly` and `#consent` checkboxes were 13 px; `#compareRoutes` and the unit radios were 18 px. | Users with tremor or limited dexterity | `details>summary{min-height:44px;padding-block:10px}`; checkboxes and radios at least 24 px. |

After the fixes, axe reports no violations in any of the four theme/text
combinations, there is no horizontal overflow, and no undersized targets remain.

All edits are CSS in `<head>` (lines 3 and 8 of `index.html`). PR #11 changes
none of those lines, so the two branches should merge without conflicts (see
the PR description for the merge check).

## Deferred: overlaps PR #11

These belong to my area, but changing them now would conflict with
`launch-readiness-dec10`. Revisit after PR #11 merges.

1. **Vehicle selector grouping.** `#liveRouteMode` is a flat list of 18
   modes. Grouping them with `<optgroup>` (Car / Truck and trailer /
   Motorhome and RV / Rental truck / Work and delivery) would shorten the
   visual scan, especially at Extra large text. PR #11 edits this `<select>`
   (it adds `required` and a "Choose your actual vehicle" placeholder), so the
   option lines are next to its change.
2. **Dimensions entry.** Lengths are entered in decimal feet. The
   "feet and inches" helper is behind a collapsed panel. Consider showing
   feet + inches inputs by default, since that is how drivers read a
   measuring tape and a door sticker. The rig-dimension fields sit next to
   PR #11's script changes (`vehicle_profiles.route_configuration`), so wait.
3. **Saved destinations.** PR #11 converts `#hsFavorites` from a `<section>`
   to a `<details>`. Once that lands, its summary will pick up the 44 px rule
   from this branch automatically.
4. **Home button order (PR #11).** PR #11's new "Roadside camera information"
   link renders above "Plan a trip" on the home screen. For older and
   first-time users, the main action should come first. Suggest moving
   the camera link after "Try the practice drive".

## Not changed (out of scope)

Billing, databases, routing logic, server code and security settings were not
touched.
