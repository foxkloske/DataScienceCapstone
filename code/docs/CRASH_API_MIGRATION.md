# Current crash API migration

The original migration below was bounded to January 1, 2020 through June 11, 2026 inclusive. Production has subsequently been extended incrementally through December 10, 2026; see the incremental update section below. No historical geographic assignments were recomputed during either step.

## Authoritative inputs and mappings

`CrashSnapshot.py` owns input versioning, explicit snapshot acknowledgment and text-keyset retrieval. `CrashCountProcessing.py` continues to own the unchanged geographic assignment functions; `CrashTest.py` is the assignment entry point.

- `legacy_snapshot_v1`: ON → `on_street`, OFF → `cross_street`, CROSS → `street_address`.
- `current_api_v1`: ON → `on_street`, CROSS → `cross_street`, OFF → `street_address`.

The mapping version is required in snapshot metadata; no per-record guessing is used. The API metadata's displayed CROSS/OFF labels conflicted with response contents. A stratified 294-record investigation across 2020–2026 supported current semantics; 170 informative unique legacy comparisons all showed swapped field placement. Rare exceptions cannot be ruled out.

Historical numeric collision IDs were replaced by text identifiers in the current API. Preserve IDs as strings and never assume lexical ID order is chronological. Current pagination orders by `collision_id ASC` with a quoted text cursor. Retrieval checks page/global ordering, unique/nonempty IDs, date bounds, distinct-ID and total aggregate counts, and matching before/after aggregates. Validation failures leave an unactivated `.partial` download. Matching aggregate checks are not a transactional snapshot guarantee.

## Controlled validation and approved aliases

The current-API bounded snapshot contains 638,009 rows versus 637,256 legacy rows (+753). June 11 contains 295 current rows versus 12 legacy rows; 470 net additional observations precede that day. Coordinate and category revisions are documented in `docs/validation/current_api_crash_migration/`.

The unchanged production algorithm assigned 505,619 records in the controlled replication. For 604,798 unique common location-input signatures, all geographic assignments were identical. Expanded Williamsburg names stopped matching approved truncated aliases. Approval added only:

- WILLIAMSBURG BRIDGE INNER ROADWAY → COR054.
- WILLIAMSBURG BRIDGE OUTER ROADWAY → COR054.
- STATEN ISLAND EXPY WB → COR046 (normalized to STATEN ISLAND EXPRESSWAY WESTBOUND).
- VAN WYCK EXPRESSWAY NB → COR049 (normalized to VAN WYCK EXPRESSWAY NORTHBOUND).

All original names, truncated aliases, corridor definitions, geography, normalization, spatial disambiguation, and ramp rules remain unchanged. Approved configuration remains in `corridors/proposed_additional_corridor_names.json`.

Migration promoted the validated temporary assignment audit and patched only affected unmatched observations: 598 previously validated Williamsburg assignments plus two assignments obtained by executing only the original corridor stage. No intersection, address, or ramp matching was rerun. Final totals:

| Unit | Assigned crashes |
|---|---:|
| NODEID | 268,705 |
| GenericID | 158,334 |
| CorridorID | 79,180 |
| Total | 506,219 |
| Unassigned | 131,790 |

All 638,009 crashes remain at most singly assigned. Williamsburg Bridge has 661 assigned crashes. The assignment rate is approximately 79.344%. Count CSVs include zero-count units and existing positive-only percentile/color fields, recalculated from the promoted counts using the approved formula.

## Durable production state and retained originals

Use `crash_counts/crash_assignment_audit.csv`, the three `*_crash_counts.csv` files, `overall_assignment_summary.json`, and `snapshot_metadata.json`. The raw file remains `crash_counts/crashes_2020_onward_snapshot.csv`; its metadata identifies `current_api_v1`, exact coverage, completeness checks, and SHA-256. `production_migration_validation.json` records consolidation, and `production_reproduction_verification.json` checks final assignments/inventories/counts/percentiles.

`archive/production_crash_before_current_api_migration/` retains the original production folder, original metadata, explicit legacy mapping sidecar, and old calendar-year outputs. Original files were moved rather than duplicated. The new raw snapshot was moved from temporary storage after validation. Large temporary replication audits remain temporary; compact comparison evidence was retained under `docs/validation/current_api_crash_migration/`.

The existing website, tiles, tooltip lookup, parking outputs, and 311 outputs are unchanged. They have not been refreshed to reflect these new crash counts. The previous annual crash aggregates were archived to prevent accidental use as current results. Recreate annual aggregates explicitly when needed; no annual aggregation was run during migration.

## Future commands

From the workspace directory, explicitly reuse the fixed saved snapshot without any API calls:

```sh
.venv-1/bin/python DataScienceCapstone/code/CrashTest.py --use-snapshot
```

This command recomputes assignments and was **not** executed during migration. Routine reuse prints snapshot coverage/version and checks the saved hash, ID uniqueness and date bounds. Running without an explicit mode fails before processing. Unknown or absent mapping versions fail rather than silently applying legacy semantics.

The full pipeline now requires `--use-crash-snapshot`; that pipeline also rebuilds intersections and regenerates the map and was not run here. To retrieve a new bounded snapshot in future, `CrashSnapshot.retrieve_snapshot(new_folder, end_date_exclusive='YYYY-MM-DD')` refuses existing snapshots and requires an explicit end date. The CLI also exposes `CrashTest.py --download --end-date YYYY-MM-DD`, which refuses to overwrite an existing production snapshot. Snapshot replacement must remain a separate deliberate migration.

The legacy snapshot can be read with `CrashSnapshot.read_snapshot(legacy_csv, legacy_input_mapping.json, acknowledge_snapshot=True)`; its original metadata remains intact. No additional candidate aliases were activated.

## Incremental production update

`UpdateCrashSnapshot.py` retrieves an explicit overlapping date window with the same versioned text-ID retrieval helper. It merges by string collision ID, detects raw revisions and removals, and checks absent overlap IDs individually so date corrections moving before the refresh start are not mistaken for deletions. Only new records or records with changed stripped street fields or numeric coordinates are assigned. These are the inputs used by the existing matching stages; date/time/borough/ZIP-only changes update the audit without repeating matching. One frozen geographic lookup/index context is reused for the changed subset.

The first update fetched June 5–December 10, 2026 inclusive: 44,252 unique observations. All 1,882 existing overlap records were unchanged; no overlap additions, revisions, or removals were found. Only 42,370 new observations were assigned. All 638,009 historical assignment results were retained and compared field by field. Final production contains 680,379 observations: 289,337 NODEID, 169,420 GenericID (including 715 ramps), and 83,635 CorridorID assignments; 542,392 assigned (79.7191%), 137,987 unassigned. The old bounded state and refresh evidence are retained under `archive/crash_incremental_20261214T061850Z/`. The current snapshot, audit, counts, and positive-only percentiles reconcile; see `crash_counts/incremental_update_validation.json`.

An intentional future overlap update can be run from the workspace with:

```sh
.venv-1/bin/python DataScienceCapstone/code/UpdateCrashSnapshot.py --start-date YYYY-MM-DD
```

Choose a start date overlapping the existing snapshot. The end bound is frozen at the day after the live maximum crash date. Staged results are activated only after validations pass, and the preceding production folder is retained. No website assets, parking/311 outputs, geography, or annual aggregate outputs are generated by this command. Earlier source revisions outside the refresh window are not exhaustively detected; matching pre/post aggregates do not guarantee an atomic API snapshot.
