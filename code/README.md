> **Current crash production:** January 1, 2020–December 10, 2026 inclusive; 680,379 observations, 542,392 assigned (79.7191%). Updated incrementally with a June 5–11 overlap; all 638,009 existing assignments were reused unchanged. Earlier crash figures below are historical until updated. The website and generated analytical assets remain unchanged. See [API migration and incremental update methodology](docs/CRASH_API_MIGRATION.md). Earlier production states remain in `archive/`; annual aggregates have not been regenerated for the current snapshot.

# NYC mobility frictions: finalized production framework

This guide documents the current approved production methodology and saved results, finalized for now on December 12, 2026. It introduces no new matching or geographic rules. The production map uses crash-based colors and includes FY2027 parking counts in tooltips. Parking has a separate street/intersection assignment pipeline described below; 311 is not yet assigned. The saved HTML has not been regenerated after the latest FY2027 snapshot replacement.

## Reproduce the visualization

From the workspace directory `/Users/foxkloske/Desktop/DataScienceFolder`, using the existing Python environment:

```sh
.venv-1/bin/python DataScienceCapstone/code/RunPipeline.py --use-crash-snapshot
```

This runs each stage once and stops on failure:

| Authoritative script | Responsibility |
|---|---|
| `BuildIntersections.py` | Build production intersections and qualifying roadway-pair evidence from retained v2 geography and original LION topology. |
| `PhysicalIntersectionDiscovery.py` | Helper for physical-roadbed candidate discovery, retained-unit association, and generic-node deduplication. |
| `CrashTest.py` | Entry point for crash assignments and count tables. |
| `CrashCountProcessing.py` | Implement crash loading, normalization, staged assignment, aggregation, and audit outputs. |
| `map.py` | Join geography and counts, calculate percentiles/colors, and render the existing HTML map. |
| `VerifyProductionAssignments.py` | Check current integrity only; routine verification has no archive dependency. |

Open **`DataScienceCapstone/code/nyc_lion_map.html`** after completion. For assignments alone, run `.venv-1/bin/python DataScienceCapstone/code/CrashTest.py --use-snapshot`; for map/colors alone, run `.venv-1/bin/python DataScienceCapstone/code/map.py`. Do not use those partial commands when their upstream inputs are stale.

`BuildPhysicalIntersectionsV3.py`, `RecoverPhysicalIntersectionsV4.py`, `BuildPhysicalIntersectionsV5.py`, and experimental assignment scripts are historical research tools, not production entry points. `BuildRampIndependentGeography.py` reconstructs the approved roadway package directly from original LION and `corridors/corridor_lookup.csv`. It requires a new `--output` directory and validates all four layers against `docs/validation/approved_geography_reference.json`; no experimental data supplies membership. `GeographicReference.py` implements the compact reference signatures. Routine pipeline execution continues using the unchanged frozen v2 package.

```sh
.venv-1/bin/python DataScienceCapstone/code/BuildRampIndependentGeography.py --output /private/tmp/nyc-roadway-reconstruction
```

The destination must not already exist. The approved reference is a validation contract, not a membership lookup. Historical `CurrentCorridorID` metadata is reconstructed from the same approved names before ramp exclusion. See [docs/ENVIRONMENT.md](docs/ENVIRONMENT.md) and `requirements-lock.txt` for the working environment.

## Required inputs

All paths below are relative to `DataScienceCapstone/code/`.

| Input | Use |
|---|---|
| `geographic_framework_ramps_v2/geographic_framework.gpkg` | Authoritative, frozen retained roadway geometries and unit membership. Layers: `retained_network`, `independent_streets`, `corridor_segments`, `missing_genericid`. |
| `geographic_framework_ramps_v2/corridor_lookup.csv` | Existing 54 corridor IDs and names for geography/map metadata. |
| `lion/lion.gdb` | Original read-only LION: `lion` topology/roadbed evidence, `node` coordinates/virtual flags, and `altnames` alias metadata. |
| `corridors/lion_corridor_segments.gpkg`, `corridors/corridor_lookup.csv` | Original approved corridor-name and verified alias metadata; not current corridor candidate geometry. |
| `corridors/proposed_additional_corridor_names.json` | Approved Table 1 equivalencies, active despite the historical “proposed” filename. |
| `corridors/independent_ramp_matching_rules.json` | Approved reported ramp names and eligible highway-family ramp patterns. |
| `crash_counts/crashes_2020_onward_snapshot.csv`, `crash_counts/snapshot_metadata.json` | Cached original API observations, not previous assignments. |

Preserve the cached crash snapshot to reproduce these totals. It contains 637,256 observations dated January 1, 2020 onward, downloaded October 27, 2026 UTC from the NYPD collision API. The downloader accesses the API only if the snapshot is absent; refreshed live data will change results. Original live pagination was not an atomic snapshot. Historical experiment assignment CSVs are not production matching inputs. Existing qualifying-pair evidence supports a preservation assertion, not candidate generation. Historical assignment comparison is separate: run `CompareHistoricalAssignments.py` explicitly; it reads the preserved archive and prints a report without replacing current results.

## Retained roads and geographic units

The frozen v2 network retains LION records with `RB_Layer` G or B, `FeatureTyp` 0, `RW_TYPE` 1, 2, 3, 4, or 9, and nonblank `TrafDir` other than P. Segments wholly within the Governors or Rikers exclusion polygons were removed after transforming the polygons from EPSG:4326 to LION's CRS. Crossing segments were not clipped by this `within` test.

The frozen polygon vertices are longitude/latitude:

- Governors: (-74.010598, 40.687670), (-74.015073, 40.696890), (-74.030863, 40.685042), (-74.022636, 40.681124).
- Rikers: (-73.889664, 40.780087), (-73.861012, 40.790285), (-73.896459, 40.801918).

Original LION geometries, CRS, street names, and identifiers are preserved. No source geometry is dissolved or rewritten to define roadway membership. Repeated source/SAF records mean row counts differ from distinct SegmentID counts.

- **CorridorID:** the existing 54 approved named highway/bridge/tunnel units. Exact approved LION street names seed membership. Non-ramp GenericIDs associated with one corridor propagate that corridor to their eligible non-ramp pieces. Where seed names associate a GenericID with multiple corridors, exact approved street-name membership resolves pieces rather than merging different approved names. All RW_TYPE=9 pieces are excluded both from seeding and propagation.
- **GenericID:** independent non-corridor roadway pieces under their original positive GenericIDs, including every retained RW_TYPE=9 ramp. For the nine GenericIDs spanning corridor and independent roles, only non-corridor pieces form independent geometry. Never reconstruct it from all retained pieces sharing the ID.
- **NODEID:** qualifying physical street intersections, consolidated under original generic node identifiers, with explicit permitted roadway pairs.

All 108 formerly incorporated ramp SegmentIDs are independent. Record-level unit membership is exclusive; coincident geometry across different source SegmentIDs is not automatically removed. Nine retained records lack a usable GenericID and remain explicitly recorded in `missing_genericid`, rather than silently dropped or assigned invented IDs.

## Intersection discovery and verification

Roadway scope comes from the retained v2 network. Intersection roadway roles distinguish ordinary streets, ramps, and mainlines. Corridor membership makes a piece mainline. RW_TYPE=9, SegmentTyp=E, and the existing entrance/exit/ramp name recognition identify ramps. Remaining tunnel and named bridge/tunnel mainline rules, including named approved facilities and Lincoln/Holland tunnels, remain active. Other independent RW_TYPE 1/2/3 streets are ordinary. **RW_TYPE=2 alone is not a mainline exclusion.** Conflicting segment roles remain unresolved. There are no separate park/airport/driveway name exclusions, airport rectangles, ownership tests, or NonPed=V restrictions.

Candidates are discovered through both representations:

1. Retained generic endpoints sharing a NODEID are evaluated as individual roadway pairs.
2. Eligible physical roadbed pieces sharing a physical node and compatible known levels are evaluated even when their retained counterparts do not share a generic node. Physical evidence uses RB_Layer R/B, positive PhysicalID, FeatureTyp 0, supported vehicular segment types R/S/U/B/E/T/C, and nonpedestrian, nonblank traffic direction.

Ordinary–ordinary connections require distinct normalized streets. Ramp–ordinary connections qualify, including T-junctions and connections to only one carriageway. Ramp–ramp, ramp–mainline, and mainline–mainline connections do not qualify. Same segment, same positive PhysicalID/GenericID, and same-road continuations are excluded.

Known endpoint levels must agree. An unspecified `*` is not assumed to be ground level. Unknown generic levels and virtual intersections require physical-roadbed verification: eligible physical roads must connect at a shared physical node with compatible known levels. Known level conflicts are never overridden. Each pair is evaluated independently; an unrelated elevated road does not invalidate a legitimate ground-level pair at that node.

Representation association uses retained SegmentID/GenericID/PhysicalID evidence and bounded topology paths. Faux and pedestrian links can associate generic and physical representations but cannot independently prove vehicular connectivity, establish a median crossing, or become analysis geometries. Traversal stops at physical junctions instead of searching an unrelated next intersection. Names alone and geographic proximity do not establish representation identity.

Physical evidence is deduplicated by physical node, level, and unordered retained-unit pair. Multiple carriageway witnesses consolidate into one original generic NODEID where the association is unique. Multiple plausible generic nodes remain reported rather than arbitrarily selected; no new synthetic node IDs are introduced. Existing qualifying intersections and pair evidence are preserved. Node names come only from qualifying connections, and crash matching must validate opposite sides of one permitted pair—not merely two names appearing anywhere at the node.

Saved validation confirms the four West Street junctions (West 12th, Bethune, Bank, West 11th) and the recorded divided-arterial examples. Gowanus Expressway/Third Avenue and Battery Park Underpass/Carey Tunnel false connections remain excluded. Location examples are validation cases, not eligibility exceptions.

## Crash assignment

The input loader resolves the API's reversed cross/address field keys: raw `off_street_name` becomes working `cross_street`, and raw `cross_street_name` becomes working `street_address`; `on_street_name` becomes `on_street`. Categories use those working meanings in priority order: cross street present, otherwise address present, otherwise ON street present, otherwise no street information.

Names use the existing shared normalization: uppercase/Unicode normalization, punctuation and whitespace cleanup, numbered-street ordinal cleanup, numeric leading-zero cleanup, and whole-word abbreviation expansion. Directional distinctions remain. Existing verified LION alternatives/SAF names are accepted only under the existing segment/SpecAddr policy. No fuzzy matching or unresolved Table 2/Table 3 equivalencies are activated.

Coordinates are valid when both are numeric, nonzero, and within latitude/longitude bounds; this does not itself guarantee NYC location accuracy. Distances use point/line geometries projected to EPSG:32618 meters.

1. **Intersection category:** select the nearest retained NODEID with valid coordinates, then require ON and CROSS to match opposite sides of one qualifying pair in either order. A failed name check or tie across distinct nodes does not trigger a second-node search.
2. **Address category:** select the nearest independent street piece with valid coordinates and validate the parsed address street against the selected GenericID's accepted names. Ties across GenericIDs remain unmatched. There is no address-range/parity test, borough preselection, distance cap, or second-nearest fallback.
3. **Corridors:** for all remaining unassigned ON-populated records, compare against approved names, original accepted-name sets, and approved Table 1 additions. One matching CorridorID requires no coordinates. Multiple matching corridors require valid coordinates and nearest geometry among only the name-matching corridors. Ties within 0.000001 meter remain unmatched; no corridor distance cap applies.
4. **Independent ramps:** remaining approved street-only reported ramp labels identify eligible RW_TYPE=9 highway-family pieces. Valid coordinates, nearest eligible ramp, and distance at most 50 meters are required. Ties across GenericIDs remain unresolved.

Each observation receives at most one final unit assignment. Input category and final unit type are separate fields; an unsuccessful intersection/address record can subsequently qualify for a corridor. Unmatched and ambiguous observations are retained with reasons and review flags.

## Current saved counts

| Geography | Count |
|---|---:|
| Retained LION rows / distinct SegmentIDs | 142,705 / 124,069 |
| Independent GenericIDs | 88,654 |
| Independent distinct SegmentIDs | 117,724 |
| Retained ramp distinct SegmentIDs, included within independent streets | 5,243 |
| Corridors / corridor distinct SegmentIDs | 54 / 6,336 |
| Intersections | 42,891 |
| Additional intersections discovered through physical roadbeds | 1,022 |
| Zero-crash intersections / GenericIDs / corridors | 10,767 / 47,171 / 2 |

| Crash results | Observations |
|---|---:|
| Total cached crashes | 637,256 |
| Assigned to NODEID | 268,151 |
| Assigned to independent GenericID | 158,078 |
| — ramp assignments, included above | 583 |
| — non-ramp assignments, included above | 157,495 |
| Assigned to CorridorID | 79,100 |
| **Total assigned** | **505,329 (79.2976%)** |
| **Unassigned** | **131,927 (20.7024%)** |
| Remaining unassigned street-only | 70,822 |

Counts come from saved geographic validation, production summary, and current count CSVs; this documentation update did not rerun processing.

## Documented limitations

The association figures count unique **physical NODEID + endpoint-level sites**, not generic intersections, roadway pairs, or audit records.

| Coverage in existing framework | Ambiguous generic association | Unresolved retained-unit linkage |
|---|---:|---:|
| Physical site already represented by intersection evidence | 3,391 | 17 |
| Same qualifying pair at existing candidate nodes, exact association unresolved | 12 | 0 |
| No recorded existing representation | 1 | 508 |
| **Total sites** | **3,404** | **525** |

The ambiguous cohort contains 3,403 distinct physical node IDs and 9,396 association records; the unresolved-linkage cohort contains 525 physical IDs and 1,623 records. At 3,350 ambiguous sites an individual pair has multiple generic candidates; at 54, different pairs identify different candidate nodes. At 3,354 sites the physical node itself is one candidate alongside alternatives. These descriptions overlap.

All 525 unresolved-linkage sites include a physical piece with missing GenericID and a side whose SegmentID and PhysicalID are not directly retained; 85 include SegmentTyp=C connectors. Missing physical-record identifiers do not alone prove a missing intersection. The 509 sites without recorded representation are not 509 confirmed absent legitimate intersections. Existing point coverage also does not establish every pair at that point.

Separately, the generic-pair review reports 252 withheld unresolved nodes and 167 retained nodes with other unresolved pairs. Those counts are not additive with the physical association cohorts. Source geometry includes 292 coincident groups spanning analysis units (653 rows); exclusivity of record membership does not imply disjoint spatial linework. Uncapped nearest-node/address matching and corridor spatial disambiguation can yield large distances, recorded for review rather than automatically rejected.

## Outputs for downstream analysis

- `geographic_framework/intersections.gpkg`, layer `physical_intersections`: authoritative node geometry.
- `geographic_framework/qualifying_roadway_pairs.csv`: permitted pairs and endpoint/role evidence; `physical_roadbed_evidence.csv`: physical witnesses and paths.
- `geographic_framework/physical_junction_associations.csv`, `unassociated_physical_junctions.csv`, `unresolved_roadway_pairs.csv`: association/connectivity limitations and audit trail.
- `geographic_framework/summary.json`, `physical_discovery_location_validation.json`: geographic totals and location checks.
- `crash_counts/crash_assignment_audit.csv`: all observations and final assigned IDs, methods, reasons, ambiguity, and distances.
- `crash_counts/node_crash_counts.csv`, `genericid_crash_counts.csv`, `corridor_crash_counts.csv`: one row per retained unit, including zero-count units. Join these to current intersections, v2 `independent_streets`, and v2 `corridor_segments`, respectively. Do not sum counts repeated across geometry pieces.
- `crash_counts/unmatched_crashes.csv`, `flagged_crashes.csv`, `unassigned_street_only_name_frequency.csv`: review outputs.
- `crash_counts/overall_assignment_summary.json`, `assignment_summary.csv`, `category_assignment_summary.csv`, `assignment_reasons.csv`, `assignment_methodology.json`, `production_reproduction_verification.json`: results, provenance, and verification.
- `nyc_lion_map.html`: existing production visualization.

`map.py` recalculates `CrashPercentile` and `CrashColor` in the three count CSVs independently by unit type. Only positive-count units enter ranking: `100 * (minimum tied rank - 1) / (positive unit count - 1)`; one positive unit receives 0. Zero crashes use #44ce1b; positive percentile bands below 25/50/75 and at least 75 use #bbdb44/#f7e379/#f2a134/#e51f1f. Ties retain one color, so bands need not contain equal numbers of units. Existing blank background, cartographic widths, invisible street hover layer, tooltips, and zoom-dependent intersection sizing remain in the map implementation.

Old `processed_*` geography/count files and experimental assignment directories are not current downstream products. Historical `map_regenerated: false` or “separate version” notes in creation-time metadata describe those earlier runs, not current production status. Preserve archives for comparison if historical verification is needed; the immediate pre-physical-discovery baseline is `archive/development/crash_counts/archive_before_physical_candidate_discovery/`.

## Project organization after dependency cleanup

- Production scripts, README, and requirements-lock.txt remain at project root.
- Original LION, cached crashes, approved corridors/configurations, frozen v2 geography, current geographic_framework outputs, crash_counts outputs, and nyc_lion_map.html remain at their existing paths.
- docs/ holds environment instructions, methodological decisions, consolidated historical evidence, and validation references/reports.
- archive/development/ preserves obsolete development files under their former relative paths; archive/manifest.json lists every moved file with its original path, size and SHA-256. Nothing was permanently deleted. Archived Python scripts are historical source, not runnable entry points at their new locations.
- 311 lists/exploration, alternate Python environments, uncertain-purpose data, capstone PDFs, and Git history remain untouched.

`CompareHistoricalAssignments.py` optionally compares current results with `archive/development/crash_counts/archive_before_physical_pair_production/`. It never runs as part of RunPipeline.py. Current output files retain their pre-cleanup contents; older verifier provenance in them describes the earlier run. Cleanup validation is recorded separately in docs/validation/cleanup_validation.json.

## Parking component

ParkingProcessing.py is the standalone parking entry point, separate from RunPipeline.py and the crash/map pipeline. It supports the configured NYC datasets FY2020–FY2027 using --fiscal-year YEAR, --all-years, or --combine-only. All FY2020–FY2027 snapshots now filter selected codes and July-to-July issue dates, including the validated FY2027 replacement. The former FY2027 snapshot is preserved under parking_counts/superseded/. Identity checks deduplicate summons for combined aggregation and report conflicting records instead of choosing a conflicting location.

Street codes 45/46/47/48/49/51 use the unchanged address method to GenericID. Intersection codes 9/50/52 use qualifying pairs, approved street-side/zero-foot cleanup and explicit offsets of at most 10 feet. Annual caches, resumable assignment batches and zero-inclusive unit counts remain separate by year. Combined files sum annual count tables with saved duplicate corrections. No geographic definitions, crash results or HTML map are rebuilt. See [parking_counts/README.md](parking_counts/README.md) for complete commands, data coverage, provenance, date audits, duplicate handling and limitations. The existing map still reads only its FY2027 parking tooltip inputs; combined counts are not automatically displayed.

Current combined parking totals after consistent fiscal-date filtering: 5,054,746 unique summons, 4,274,714 assigned (84.5683%), 780,032 unassigned. FY2027 now contains issue dates; its prior snapshot is preserved in superseded/. See [the FY2027 replacement report](parking_counts/FY2027_date_replacement_validation/REPORT.md). The HTML map has not yet been regenerated with these replacement counts.
