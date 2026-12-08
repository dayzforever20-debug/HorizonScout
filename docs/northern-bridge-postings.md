# Northern Minnesota bridge weight postings

The route planner checks a snapshot of nine posted highway bridges from the [MnDOT Bridges in Minnesota inventory](https://www.arcgis.com/home/item.html?id=182b48fd464544f188160d9063aa659b). The catalog entry was updated July 7, 2026. HorizonScout downloaded the [inventory CSV](https://gis.data.mn.gov/api/download/v1/items/182b48fd464544f188160d9063aa659b/csv?layers=0) on December 8, 2026. The CSV does not give the installation or inspection date of the individual signs.

| County | Road on bridge | Bridge ID | US tons | Pounds | Available road surface evidence |
| --- | --- | --- | ---: | ---: | --- |
| Carlton | Palo Road | 09539 | 5 | 10,000 | |
| Cass | Ridge Road | L5920 | 3 | 6,000 | |
| Koochiching | East County Road 53 | 36510 | 3 | 6,000 | [Compacted](https://www.openstreetmap.org/way/18130975) |
| Lake of the Woods | 91st Street SW | L9510 | 4 | 8,000 | [Compacted](https://www.openstreetmap.org/way/18134247) |
| Mahnomen | 140th Avenue | L3350 | 5 | 10,000 | |
| Marshall | 250th Street NW | 95270 | 4 | 8,000 | [Gravel](https://www.openstreetmap.org/way/18149564) |
| Polk | Township Road 244 | L5792 | 4 | 8,000 | |
| St. Louis | Stuart Road | L6056 | 5 | 10,000 | [Compacted](https://www.openstreetmap.org/way/1362941398) |
| St. Louis | Leslie Road | R0903 | 5 | 10,000 | [Concrete bridge deck with compacted or unpaved approaches](https://www.openstreetmap.org/way/1149431444) |

Road surface evidence comes from an [OpenStreetMap Minnesota extract](https://download.geofabrik.de/north-america/us/minnesota.html) dated December 5, 2026. Surface tags describe the mapped road segment or deck and can be incomplete or stale. Blank table entries indicate that road surface was not established for this review. [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright)

## Selection and use

- Select inventory records in MnDOT districts 01–04 at latitude 46.5° N or higher. Require a route on the bridge (`ON_UNDER_CODE=1`), highway service (`SERVICE_CODE=H`), posted for load (`STATUS_CODE=P`), and `VEHICLE_POSTED_CAPACITY` of 3, 4, or 5 US short tons. Use the inventory bridge ID, road, county and coordinates. Closed Itasca bridges 7423 and 88167 and the pedestrian bridge 89998 were excluded.
- One US short ton is 2,000 pounds. The snapshot uses the posted vehicle field, and the selected rows do not supply separate semitrailer or double-trailer capacity values. The app shows the published figure and compares it with the entered loaded weight for reference. Drivers must check the actual sign for their configuration. Inventory ratings and seasonal axle limits use different fields and rules. [MnDOT bridge rating and load posting](https://www.dot.state.mn.us/bridge/datamanagement.html)
- The route planner checks the selected route and alternatives against approximate inventory points. A route segment within 35 meters triggers an advisory. Adjacent roads can trigger it, and a missed match or an absent record tells the driver nothing about legal access. The advisory adds no routing block or automatic detour.
- Load postings can change. Confirm the current posting and closures with the road authority and signs at the bridge. Review [Minnesota seasonal load limits](https://www.dot.state.mn.us/loadlimits/) and local road authority notices separately. Refresh the snapshot from the source and verify changed or closed records before updating the file.
