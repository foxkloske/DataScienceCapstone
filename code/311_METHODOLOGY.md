# 311 geographic assignment

`311Processing.py` is the authoritative standalone implementation of the four approved assignment stages and separate filtered retrieval. Assignment reads local observations and the current geographic framework without API calls; the explicit download/full commands handle retrieval. It does not construct geography, update crash/parking assignments, or generate a map. The historical experiment scripts and assignment CSVs are not execution dependencies. The historical final audit is used only when explicitly supplied for validation.

## Stage order

1. **Location-based baseline.** With bridge_highway_name, match normalized approved corridor names and existing accepted alternatives; assign only a unique CorridorID. Otherwise route by address_type: INTERSECTION uses intersection_street_1/2 against qualifying roadway pairs and recognized borough; ADDRESS extracts an explicit house number from incident_address and uses the existing parking address matcher (exact/accepted names, then omitted suffix, with address ranges, parity, county, and unique GenericID); BLOCKFACE requires street_name and two bounding cross-streets at qualifying endpoint connections on an independent retained piece, with borough and unique GenericID. Other address types receive no baseline fallback.
2. **Approved 311 corridor mappings.** Apply the 16 exact reported bridge_highway_name overrides in the script's APPROVED dictionary only to unsuccessful corridor observations. Existing successes remain unchanged. Remaining corridor observations are excluded from later spatial recovery. Global alias dictionaries and corridor definitions are unchanged.
3. **Missing address_type coordinate recovery.** Only still-unassigned observations with genuinely blank address_type, valid coordinates, and no corridor route qualify. Reuse crash nearest-first matching. An explicit address supports an independent segment; a conflicting reported street rejects it. Validate the nearest GenericID using accepted street names and recognized borough. Without an explicit address, consistent complete intersection or cross-street pairs support the nearest NODEID only when both names match opposite sides of a qualifying pair and borough agrees when recognized. Conflicting pairs, primary-street/bounding-street ambiguity, insufficient evidence, and nearest-unit ties remain unresolved. Do not search farther after failed validation. This coordinate-based address stage does not reapply parking address ranges/parity.
4. **Existing-candidate disambiguation.** For remaining unassigned GenericID/NODEID observations with multiple baseline candidates and valid coordinates, choose the unique nearest member of that saved candidate set. For GenericID use minimum distance to its independent geometry pieces. Do not add candidates or change their original evidence constraints. Missing candidate geometry or ties within 1e-8 meter remain unresolved.

Every stage acts only on previously unassigned observations. Each observation has at most one assigned geographic unit. All 16 mappings are retained verbatim in APPROVED; no additional equivalencies are inferred.

## Inputs and dependencies

- Local observations: default `311_samples/selected_21_complaint_types/all_samples.csv`. See INPUT_FIELDS plus latitude/longitude in the script for required columns. unique_key must be unique.
- `ParkingProcessing.py`: existing address and qualifying-node matchers and house-number parsing.
- `CrashCountProcessing.py`: normalization, borough codes, processed-network loading, nearest-unit search, address street extraction, and qualifying-pair validation. These modules are imported for functions; their processing entry points are not run.
- Existing `geographic_framework_ramps_v2/geographic_framework.gpkg` retained network, independent streets and corridor pieces; current `geographic_framework/intersections.gpkg` and `qualifying_roadway_pairs.csv`.
- Existing LION `lion/lion.gdb` alternative names and address metadata used by the shared matchers; existing corridor lookup, accepted-name metadata and approved additional names under `corridors/`. No source geography or alias configuration is edited.
- The project's current Python environment, including pandas, NumPy, GeoPandas and dependencies of the reused production modules.

## Running

From the project workspace root:

```sh
.venv-1/bin/python DataScienceCapstone/code/311Processing.py
```

The default run processes the original saved sample and writes only `311_counts/sample_validation/`. For a different saved CSV, supply `--input PATH --output DIRECTORY`. It must have the same required fields. No API connection is included.

For the approved sample regression check:

```sh
.venv-1/bin/python DataScienceCapstone/code/311Processing.py --validate-against DataScienceCapstone/code/311_samples/selected_21_complaint_types/candidate_disambiguation/assignment_audit.csv
```

Validation compares every unique_key, assigned/unassigned outcome, unit type, and exact assigned ID before writing results. The baseline sample and historical results remain unchanged. Outputs include assignment_audit.csv, summary.json, complaint/address/geographic-unit summaries, and unassigned_reasons.csv. Original candidate lists/counts are retained as evidence even when stage 4 resolves them. Use candidate_spatial_distance_m for stage-4 distances and distance_m for stage-3 distances; these are not interchangeable historical fields.

## Limitations

This is validation on the existing convenience sample, not a population-level success estimate. No fuzzy matching, new aliases, coordinate-only assignment, positive-distance tolerance, or further fallback rules are introduced. Valid coordinates mean finite, globally valid nonzero latitude and longitude, not verified NYC accuracy. Spatial distances use EPSG:32618 meters and have no maximum cutoff; distant assignments may pass the approved evidence checks (the sample includes one stage-3 NODEID match at approximately 85.12 m). distance_review_over_50m records stage-3 review flags without rejecting matches. Ambiguous names, unsupported/incomplete addresses, unsupported address types, missing coordinates, ties, and existing framework connectivity limitations can leave requests unassigned.

As in the approved baseline, simultaneous corridor information and a supported ADDRESS/INTERSECTION/BLOCKFACE address_type is rejected for review rather than inventing a new precedence rule. No such overlaps occur in the sample. Scaling or changing input schemas and methodology requires separate review.

## Validated sample results

The production implementation was run from the original 15,115 observations and matched the final approved audit exactly for every observation's outcome, geographic unit type, and assigned ID. Stage additions were 9,911 baseline, 1,397 explicit corridor mappings, 2,121 coordinate/name validation, and 143 existing-candidate disambiguations. Final assignments: 7,077 GenericID, 3,383 NODEID, and 3,112 CorridorID; total 13,572 (89.7916%). There are 1,543 unassigned observations. Machine-readable validation and summaries are under `311_counts/sample_validation/`. No historical audit is needed for routine execution.

## Full selected-complaint processing

The same script now supports separate `download` and `assign` actions, plus `full` to run both. The default scope is the 21 approved exact complaint_type values and created_date >= January 1, 2020. Retrieval selects only the original 20 fields plus created_date. It uses server-side complaint-type IN and date filtering, ascending unique_key keyset pagination (50,000 rows per page), up to four concurrent disjoint lexical key ranges, and retry/backoff. A single unfiltered descending-key request captures a source upper bound using its key index; every observation request applies the approved complaint/date predicate plus that bound and its range cursor. A single SQLite writer commits pages and checkpoints atomically. --workers 1 selects serial retrieval; the default is four concurrent requests. Paging continues through an empty response even after a short page, avoiding silent page-size truncation. SQLite unique row totals must equal committed retrieved rows minus duplicate keys; complaint counts are calculated locally.

Expensive source count/maximum aggregates and per-type upper-key lookups were omitted after API performance checks; the combined ordered keyset page was fast. This is a bounded, resumable retrieval, not an immutable server transaction or a separately aggregate-count-certified snapshot. Source edits or late-arriving keys within the downloaded range can still require a later refresh.

```sh
# Both steps, using a complete existing cache without requesting it again:
.venv-1/bin/python DataScienceCapstone/code/311Processing.py full

# Retrieve/resume only:
.venv-1/bin/python DataScienceCapstone/code/311Processing.py download

# Reassign entirely offline, without any API requests:
.venv-1/bin/python DataScienceCapstone/code/311Processing.py assign
```

The cache is `311_cache/erm2-nwe9_2020_present.sqlite`. Each unique_key is a primary key; raw selected observations are retained as JSON, with metadata, a source upper key and per-range cursors, local complaint counts, duplicate-key accounting, and completion status. Each page and its cursor are committed atomically, allowing interruption/resumption without re-downloading committed pages. Assignment refuses incomplete caches. A completed cache is reused without API calls. To retrieve a later separate date window, specify `--start-date`, optional exclusive `--end-date`, and a distinct `--cache`; unique keys and retained created_date make future incremental merging possible, but automatic change detection/merging is not implemented. Reopening a complete cache does not refresh it or retrieve later arrivals.

Assignment scans cached observations in bounded batches, reusing the same geographic/name lookups and bounded existing address/node matcher caches throughout the run. Candidate geometry tables and spatial indexes are also constructed once. The local nearest_cached helper uses the production nearest_units join, sorting, unit-deduplication and tie logic without copying/rebuilding the candidate tree per batch. Exact sample assignments were revalidated after this caching change. The original four-stage matching rules and 16 exact mappings remain unchanged. Unseen observations with simultaneous corridor and supported address types are recorded as unresolved conflicting evidence instead of aborting the run or inventing a precedence rule. No successful sample assignment changes.

Outputs under `311_counts/2020_present/`:

- `assignment_audit.csv`: all unique observations, original selected fields, candidate evidence, final unit, remaining reason, and matching distances. A partial audit is kept under `.partial` until processing completes; restarting assignment reprocesses the local cache without a download.
- `genericid_311_counts.csv`, `nodeid_311_counts.csv`, `corridorid_311_counts.csv`: long tables with one row per retained geographic unit and approved complaint type, including zero counts; observation_count is the number assigned to that unit/type.
- `summary_by_complaint_type.csv`: total, assigned, unassigned and assignment rate for each of all 21 types.
- `summary_by_geographic_unit.csv`: overall assignment shares and rates among observations routed to each geographic unit type; denominators are explicit.
- `summary_by_complaint_and_unit.csv`: assignments to each unit type as a percentage of all observations of that complaint type. These percentages are shares of the complaint total, not separate eligibility rates.
- `unassigned_reasons.csv`: remaining reasons by complaint and target unit type.
- `summary.json`: overall/unit totals, stage counts, geographic unit counts, cache retrieval metadata and assignment completion timestamp.

Counts reconcile to assigned audit totals; tables have unique (unit ID, complaint_type) keys. Existing geographic units with no complaints remain represented. The map and crash/parking pipelines are not invoked.


## Full snapshot results

The completed snapshot contains 1,580,038 unique observations, created January 1, 2020 through December 12, 2026 (latest source date in this retrieval). No dates before 2020, missing created dates, or duplicate keys were found. Local complaint totals also match the saved complaint inventory. All key ranges completed; retrieval and assignment audits are preserved separately.

Assignments: 1,356,154 (85.8305%); unassigned: 223,884 (14.1695%). Geographic totals: 666,365 GenericID, 661,585 NODEID, and 28,204 CorridorID. Stage totals: 1,203,479 baseline; 11,207 explicit 311 corridor mappings; 106,095 coordinate/name validation; 35,373 existing-candidate disambiguation.

The final zero-inclusive tables contain 1,861,734 GenericID/type rows, 900,711 NODEID/type rows, and 1,134 CorridorID/type rows. Counts sum exactly to assigned observations; each (ID, complaint_type) key is unique. All 21 types and all retained units are represented. `311_counts/2020_present/validation.json` records count reconciliation, exact sample-ID validation, unchanged 16 mappings and 21 types, and unchanged crash/parking/map/geographic-build scripts. `311_cache/retrieval_validation.json` records source date/key checks.

One full-dataset observation has simultaneous corridor and supported address-type evidence absent from the sample. It remains unassigned with an explicit conflict reason; no new precedence rule was introduced. Remaining failure reasons and all complaint/unit rates are in the corresponding full output CSVs. The original saved sample still reproduces exactly 13,572 assignments and their IDs after batching and spatial-index caching changes.
