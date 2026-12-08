# Minnesota truck-routing data sources

Research inventory for HorizonScout. This document identifies candidate authoritative sources and whether they appear usable as a machine-readable feed or require a human check. It is evidence for future integration—not permission to treat a source as complete, current, or safe for routing. **Do not change route selection based on these sources until access, terms, fields, coverage, update cadence, and data quality have been verified.**

## At a glance

| Data need | Candidate source | Integration status | Main gap |
|---|---|---|---|
| Live incidents, closures, construction, traffic | MnDOT 511 and its data services | **Potential feed**; discover and confirm specific feed, access, and terms first | Local-road coverage and whether truck-specific restrictions are exposed in a usable feed |
| Bridge inventory / clearances / postings | MnDOT bridge inventory via Minnesota Geospatial Commons | **Potential dataset/feed**; inspect download/API resources and metadata before use | Inventory values are not necessarily current signed clearance or route-specific legal restrictions |
| Published vertical clearance | MnDOT vertical/horizontal clearance report | **Manual check** unless a maintained structured source is confirmed | PDF is not suitable as a routing feed without a controlled extraction and update process |
| Standard vehicle size/weight rules | Minnesota DPS commercial-vehicle guidance and state statutes | **Manual/legal reference**; not a road-network feed | General legal limits do not describe every road, sign, axle configuration, or permit |
| Overweight/oversize permitting | MnDOT Commercial Vehicle Operations (CVO) | **Manual/permit workflow** | Permit conditions and local-road permissions are trip- and jurisdiction-specific |
| Seasonal load restrictions | MnDOT Seasonal Load Limits maps and announcements | **Manual check** on the public-facing material until a structured feed is verified | MnDOT trunk-road coverage only; local restrictions are separate and may change independently |
| County/city/township restrictions | Local road authorities; MnDOT county weight-information page as an index | **Manual, jurisdiction-by-jurisdiction** | No single statewide complete feed identified |

## Sources and how HorizonScout could use them

### 1. MnDOT 511: live traveler information

- **Official traveler site:** [MnDOT 511](https://511mn.org/)
- **Data-feed information:** [511 Minnesota data](https://511mn.org/data)
- **Open-data portal:** [511 Minnesota Open Data](https://data.511mn.org/)
- **Candidate data:** incidents, closures, construction, traffic conditions, weather impacts, cameras, and travel-time information. The public 511 experience also presents truck and seasonal restriction information; confirm which of these are actually present in a supported feed and in what schema before implementing.
- **Classification:** **Potential usable feed.** Feed/API availability, registration, terms, credentials, rate limits, fields, and update frequency must be checked for the specific product. Do not scrape the user interface as a substitute for an approved feed.
- **Coverage and caveats:** State highways are the clearest target. Local/county coverage may be incomplete. Events can be delayed, changed, or removed; retain source timestamps and show freshness. Treat this as advisory and link drivers to the official 511 view for confirmation.

### 2. MnDOT bridge inventory and clearance references

- **Minnesota Geospatial Commons bridge dataset:** [Bridges in Minnesota](https://gis.data.mn.gov/datasets/mndot::bridges-in-minnesota/about)
- **MnDOT bridge information map:** [Bridge maps and information](https://www.dot.state.mn.us/bridge/bridge-maps.html)
- **MnDOT clearance report:** [Vertical and horizontal bridge clearance report (PDF)](https://www.dot.state.mn.us/bridge/bridgereports/bridgeclearance.pdf)
- **Candidate fields:** bridge identifier, location, route/owner, structure information, inventory or inspection fields, load posting/rating, and clearance fields where supplied. Confirm exact field names, units, status definitions, download/API method, and refresh timestamp in source metadata before consuming.
- **Classification:** Geospatial Commons inventory is a **potential structured dataset/feed**, pending format and update review. Clearance PDF and interactive map are **manual checks/reference**, unless MnDOT confirms a supported structured endpoint for the relevant fields.
- **Coverage and caveats:** An inventory clearance is not automatically a current posted restriction, a verified underpass clearance, or proof that a particular route crosses beneath the structure. Values can be absent, stale, or refer to the structure rather than the road underneath. Match bridge identifiers and route geometry carefully; never infer a verified crossing from proximity alone. Local bridges may be maintained by a city, county, township, railroad, or other owner and may be absent from state inventory.

### 3. Minnesota commercial vehicle size, weight, and axle rules

- **Minnesota DPS, Commercial vehicles—vehicle size and weight:** [Official guidance](https://dps.mn.gov/divisions/msp/state-patrol-dashboard/commercial-vehicles-dashboard/commercial-vehicles-vehicle-size-and-weight)
- **Minnesota Statutes §169.824, gross-weight schedule:** [Official statute](https://www.revisor.mn.gov/statutes/cite/169.824)
- **Minnesota Statutes §169.87, weight restrictions:** [Official statute](https://www.revisor.mn.gov/statutes/cite/169.87)
- **Candidate data:** statewide legal limits and rules, including axle-group schedules and authority to impose posted restrictions.
- **Classification:** **Manual/legal reference**, not a road-by-road data feed. A statute or general guidance page should be linked for context, not converted into a claim that a route is legal for a specific rig.
- **Coverage and caveats:** Posted limits can be lower than general legal limits. Axle spacing, axle groups, tires, vehicle configuration, permits, road class, and exceptions matter. Legal text can change; any derived rules require legal review and versioning.

### 4. Oversize/overweight permits

- **MnDOT CVO oversize/overweight resources:** [Oversize/overweight permits](https://www.dot.state.mn.us/cvo/oversize/index.html)
- **Minnesota permit portal:** [MnDOT permits](https://mn.gotpermits.com/)
- **Candidate data:** permit application requirements, procedures, and permit-specific conditions.
- **Classification:** **Manual check / permit workflow.** No general route-planning feed for an individual permit was established in this review.
- **Coverage and caveats:** A state permit does not establish permission on every county, city, or township road. Permit routes, dates, escorts, and conditions are specific to the permit. Do not present a standard route result as permit approval.

### 5. Seasonal and spring load restrictions

- **MnDOT Seasonal Load Limits:** [Start/end dates and current information](https://www.dot.state.mn.us/loadlimits/)
- **MnDOT restriction maps:** [Maps](https://www.dot.state.mn.us/loadlimits/maps.html)
- **MnDOT frost/thaw and spring-load information:** [Seasonal load limits research](https://sll.dot.state.mn.us/research/seasonal_load_limits/thawindex/slr.asp)
- **Local authority index:** [County weight information](https://www.dot.state.mn.us/materials/counties.html)
- **Candidate data:** seasonal restriction timing, frost-zone information, maps, and route restrictions.
- **Classification:** Current public maps and announcements are **manual checks** until a maintained, machine-readable service and its terms are verified. Do not treat a map image or PDF as an automatically current feed.
- **Coverage and caveats:** MnDOT state trunk-road restrictions do not establish conditions on county, city, or township roads. Local authorities set their own restrictions and timing. Restrictions can be added, changed, or lifted; check the current notice and jurisdiction for each planned road.

### 6. Construction and planned projects

- **MnDOT construction map:** [Construction projects](https://www.dot.state.mn.us/construction/map.html)
- **Classification:** **Manual/reference** for planned projects unless the relevant data is confirmed in the 511 feed or an official structured service.
- **Coverage and caveats:** A project schedule is not the same as a current closure or an enforced truck restriction. Prefer the current 511 incident/closure information for active conditions, and confirm whether a construction event restricts the specific vehicle dimensions.

### 7. Municipal bridge data example

- **Saint Paul Public Works:** [Bridge map and clearances](https://www.stpaul.gov/departments/public-works/bridge-division/bridge-map-clearances)
- **Classification:** **Manual/local reference** unless the city provides and confirms a supported structured source.
- **Coverage and caveats:** Useful for that municipality only. It illustrates the need to identify the road owner and consult local sources; it is not statewide coverage.

## Northern bridge weight postings

The route planner includes a limited set of [northern bridge weight postings](northern-bridge-postings.md) from a December 2026 MnDOT inventory download.

## Feed versus manual-check assessment

### Reasonable candidates for a structured integration

1. **MnDOT 511 data services:** best candidate for live events, closures, and traffic; verify exact feeds, registration, contract/terms, schema, timestamp semantics, geographic extent, rate limits, and uptime before implementation.
2. **MnDOT bridge inventory / Geospatial Commons downloads:** candidate for periodic inventory ingestion if the source provides a stable downloadable GIS format or API and explicit metadata. Treat as reference inventory, not live routing restrictions.

A feed is not integration-ready until HorizonScout has documented the authoritative endpoint, licensing/terms, field mapping, units, update cadence, data retention rules, failure behavior, and contact/owner. Cached results must display their source and last-updated time.

### Sources requiring a manual check for now

- MnDOT clearance PDF and interactive bridge map.
- DPS size/weight guidance and Minnesota statutes.
- MnDOT permit requirements and the permit holder's actual conditions.
- Seasonal load-limit maps/announcements until a structured current feed is confirmed.
- County, city, and township weight postings and local bridge clearances.
- Construction-project pages where current closure status is not supplied through a verified feed.

Manual-check links should be shown near relevant warnings, with clear wording that HorizonScout has not independently verified a live restriction.

## Coverage gaps and safety implications

- **Local roads:** No comprehensive statewide, machine-readable source for all county, municipal, and township bridge clearances, posted axle/weight limits, seasonal postings, and closures was identified. Coverage must be treated as incomplete.
- **Axle configuration:** Gross vehicle weight alone is insufficient to evaluate axle-group limits. HorizonScout's current overall length/height/width/weight profile does not encode axle count, axle spacing, axle loads, tire rating, or permit conditions.
- **Bridge/underpass matching:** Structure inventory points do not by themselves identify which road passes underneath, travel direction, lane-specific clearance, current signage, or a confirmed crossing. Proximity-only matches must remain a caution, not a stop/clear certification.
- **Temporary changes:** Work zones, emergency closures, bridge strikes, weather, and temporary postings may change faster than static inventory refreshes.
- **Truck-profile limitations:** A routing provider's heavy-vehicle profile is not proof of legal or safe truck-and-trailer access. Verify what restriction attributes its network uses and their provenance.
- **Freshness and provenance:** Every imported record should retain source URL/identifier, original source timestamp (if present), ingest time, jurisdiction, and confidence/status. Expired or stale data must not silently appear current.
- **No false clearance:** Absence of a record is not evidence that a road is unrestricted or safe. Show “not checked” or “coverage unavailable” rather than “clear.” Drivers must obey posted signs and official instructions.

## Recommended next verification steps before integration

1. Inspect the 511 data catalog and obtain the official access/usage terms; identify feed IDs for closures, incidents, construction, traffic, and truck restrictions, if available.
2. Inspect Geospatial Commons bridge dataset metadata and download/API resources; test fields, units, coordinate system, completeness, update dates, and license.
3. Compare bridge-inventory clearances with MnDOT's current clearance report and selected official local bridge pages; document mismatches and source precedence.
4. Identify a route-level source for current seasonal restrictions. Until verified, link to MnDOT maps and require manual review; separately check local agencies for off-state routes.
5. Define confidence labels and stale-data behavior before rendering any restriction in the planner.
6. Obtain safety/legal review before using any dataset to suppress routes or describe a route as suitable.

## Source list

- [MnDOT 511](https://511mn.org/)
- [511 Minnesota data](https://511mn.org/data)
- [511 Minnesota Open Data](https://data.511mn.org/)
- [Bridges in Minnesota — Minnesota Geospatial Commons](https://gis.data.mn.gov/datasets/mndot::bridges-in-minnesota/about)
- [MnDOT bridge maps and information](https://www.dot.state.mn.us/bridge/bridge-maps.html)
- [MnDOT vertical and horizontal bridge clearance report](https://www.dot.state.mn.us/bridge/bridgereports/bridgeclearance.pdf)
- [DPS commercial vehicle size and weight guidance](https://dps.mn.gov/divisions/msp/state-patrol-dashboard/commercial-vehicles-dashboard/commercial-vehicles-vehicle-size-and-weight)
- [Minnesota Statutes §169.824](https://www.revisor.mn.gov/statutes/cite/169.824)
- [Minnesota Statutes §169.87](https://www.revisor.mn.gov/statutes/cite/169.87)
- [MnDOT oversize/overweight permits](https://www.dot.state.mn.us/cvo/oversize/index.html)
- [Minnesota permit portal](https://mn.gotpermits.com/)
- [MnDOT Seasonal Load Limits](https://www.dot.state.mn.us/loadlimits/)
- [MnDOT Seasonal Load Limits maps](https://www.dot.state.mn.us/loadlimits/maps.html)
- [MnDOT spring load restrictions and thaw-index information](https://sll.dot.state.mn.us/research/seasonal_load_limits/thawindex/slr.asp)
- [MnDOT county weight information](https://www.dot.state.mn.us/materials/counties.html)
- [MnDOT construction projects map](https://www.dot.state.mn.us/construction/map.html)
- [Saint Paul bridge map and clearances](https://www.stpaul.gov/departments/public-works/bridge-division/bridge-map-clearances)
