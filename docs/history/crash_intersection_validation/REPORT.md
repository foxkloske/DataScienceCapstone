# Exploratory crash/intersection coordinate validation

Run: `.venv-1/bin/python DataScienceCapstone/ValidateCrashIntersections.py`

This test leaves CrashTest.py, map.py, the map HTML, and the LION geodatabase unchanged. Candidate NODEIDs are review results, not production assignments.

## Population and method

- 297,165 crashes dated January 1, 2020 onward, with populated displayed CROSS STREET NAME and both coordinates non-null/nonzero.
- The API field for displayed CROSS STREET NAME is `off_street_name`.
- All downloaded coordinates fell inside legal latitude/longitude ranges. Missing ON names would remain in the denominator as unmatched.
- Current filtered network: 142,705 segment rows and 45,199 candidate nodes. Filters reproduce map.py, including Governors and Rikers polygons. The script does not execute map.py.
- Candidate nodes use the existing map definition: at least two distinct primary street names among retained endpoints. This includes virtual intersections and can include name changes.
- Standardize case, punctuation, spaces, numeric ordinals, leading zeros, common suffix/direction abbreviations; retain street numbers and directions. No fuzzy spelling matches.
- Alternative names are linked by Join_ID to retained segments only. Use SAFStreetName/altnames for SpecAddr blank/A/B/C; reject vanity/place-address labels as street synonyms. Require the two matched names to have support from different primary streets.
- Candidate intersections must support BOTH normalized names. All candidates are retained before coordinates choose the nearest. No borough restriction or distance cutoff is imposed.
- Distances are WGS84 ellipsoidal meters (pyproj.Geod), not driving/walking distances. Ambiguity means more than one named candidate, even after selecting the nearest.
- The API snapshot is cached. Delete or rename only eligible_crashes_snapshot.csv and snapshot_metadata.json if a fresh download is wanted. Repeated runs otherwise use that same population. Pagination is not an atomic snapshot.

## Match results

| Status | Crashes | Percent of eligible crashes |
|---|---:|---:|
| unique match | 262,150 | 88.22% |
| ambiguous match | 27,820 | 9.36% |
| unmatched | 7,195 | 2.42% |

Any named match, including ambiguous: 289,970 (97.58%).
Matches needing alternative names: 13,199. Nearest-candidate distance ties within 1 cm: 3.

A unique name match is not a verified correct location. Distant candidates are intentionally retained for investigation.

## Distance results

| Group | Median m | Mean m | P90 m | P95 m | Within 5 m | Within 10 m | Within 25 m | Within 50 m |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| all matched (including ambiguous) | 0.56 | 2.76 | 1.02 | 1.23 | 97.87 | 98.65 | 99.33 | 99.70 |
| unique match only | 0.56 | 2.49 | 1.01 | 1.20 | 98.06 | 98.76 | 99.38 | 99.73 |
| ambiguous match only | 0.56 | 5.34 | 1.14 | 3.88 | 96.06 | 97.64 | 98.84 | 99.38 |

## Review of problems and large distances

- 877 matched records exceed 50 m, 318 exceed 100 m, 74 exceed 1 km, and 23 exceed 5 km. The 100 largest cases are exported with raw names, normalized names, coordinates, candidate counts, aliases, and the second-nearest distance.
- Crash 4820945: 23 AVE / 83 ST, Queens coordinates, but only the Brooklyn node 12989 survives the filtered network: 20,230.79 m away. Inspection of the original LION records shows the Queens generic 83 STREET connector at node 46669 has RW_TYPE 12, which the current filter excludes; a corresponding 23 AVENUE roadbed at node 82476 is excluded by RB_Layer. Several other crashes repeat this same mismatch. This is a confirmed filter-induced candidate problem, not evidence those crash coordinates are wrong.
- Crash 4501655: 84 STREET / 24 AVENUE has a single retained candidate about 25.39 km away. Repeated numbered streets across boroughs and missing local candidates warrant review before accepting that name match.
- Crash 4886308: COHANCY ST / BELT PKWY has a single named candidate about 8.02 km away. Its raw coordinates are 40.666405, -73.740080; candidate coordinates are about 40.666396, -73.834877. The almost identical latitude but distant longitude suggests a possible coordinate/name inconsistency; this test cannot determine which field is wrong.
- DELANCEY STREET / CLINTON STREET is a frequent unmatched pair (including abbreviation variants). Inspection of LION shows pedestrian RW_TYPE 6 Clinton links at the generic Delancey node, while the vehicular Clinton approaches connect to roadbed Delancey nodes. The current pedestrian/roadbed exclusions remove their shared-node relationships.
- Early outlier review found false aliases from vanity-address rows (for example WEST 27 STREET was being offered at WEST 219 STREET). The final run excludes those alias sources; these are not retained as successful matches.

## Interpretation and next decisions

The majority of named intersections closely coincide with crash coordinates. This establishes consistency with the current LION representation, not independent validation of crash geocoding: the sources may use related street-network/geocoding references. Coordinates also resolve ambiguous candidates, which biases that group toward smaller distances.

Do not infer that unmatched crashes have incorrect coordinates. Incomplete abbreviation rules, historical street changes, same-name branches, grade separation, and the filtered generic topology can all prevent matches. Consider borough-consistency checks, distance-based review flags, and retaining topology connectors for validation before designing production assignment rules. No changes to those network filters were made here.

## Files

- `exploratory_candidate_review.csv`: all eligible crashes with tentative candidate and audit fields.
- `match_status.csv`: mutually exclusive match categories.
- `distance_statistics.csv`: all-match, unique-only, and ambiguous-only metrics.
- `largest_distance_examples.csv`: 100 largest matched distances.
- `unmatched_name_pairs.csv`: raw unmatched pairs and frequencies.
- `methodology.json`: filters, limitations, abbreviation map, and map.py source hash.
- `snapshot_metadata.json`: retrieval time and API filter.

LION alias interpretation is supported by the downloaded lion/ReadMe.txt and NYC DCP documentation:
- https://s-media.nyc.gov/agencies/dcp/assets/files/pdf/data-tools/bytes/lion_metadata.pdf
- https://nycplanning.github.io/Geosupport-UPG/chapters/chapterV/section09/
