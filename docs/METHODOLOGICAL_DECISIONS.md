# Approved decisions and historical evidence

The authoritative current rules and counts are in ../README.md. Historical documents in history/ retain original paths and dates/statistics; they are not active configuration or executable pipeline inputs. history/index.json inventories consolidated copies. Original development material is preserved under ../archive/development/ after validation.

1. Retain the approved generic roadway scope, original LION identifiers/geometries, Governors/Rikers exclusions, and 54 named corridors.
2. Exclude RW_TYPE=9 ramps from every corridor membership propagation step; preserve them under original independent GenericIDs. Mixed-role GenericIDs use only non-corridor pieces for independent geometry.
3. Preserve intersection/address assignment methods; use corridor name-first matching with spatial disambiguation only among matching names. Activate approved Table 1 names only. Independent approved ramp-name matching has a 50-meter cap.
4. Evaluate qualifying roadway pairs, rather than pooled node names. Ordinary/ordinary and ramp/ordinary require compatible physical connectivity. Exclude mainline interchange pairs, continuations, and grade conflicts.
5. Unspecified endpoint levels require physical verification. NonPed=V and RW_TYPE=2 alone do not exclude ordinary streets. No extra airport/park/driveway geographical rules.
6. Discover candidates in generic and physical roadbed representations. Faux/pedestrian links associate representations but do not prove vehicular connectivity. Deduplicate uniquely associated carriageways under generic NODEIDs; retain unresolved associations as limitations.

Key evidence locations under history/:

- ramp_geography_investigation/: projected ramp and membership decisions.
- geographic_framework_intersections_v3/, v4/, v5/: successive connectivity investigations, with obsolete criteria explicitly historical.
- crash_counts/corridor_spatial_disambiguation_experiment/systematic_naming_reconciliation_review/: Table 1 approval evidence and unresolved Tables 2/3.
- crash_counts/independent_ramp_matching_experiment/: ramp matching summaries.
- crash_intersection_validation/: original crash-location validation.

Current saved node validation remains in ../geographic_framework/physical_discovery_location_validation.json. The 3,404 ambiguous and 525 unresolved-unit physical node/level sites are documented limitations, not counts of confirmed missing intersections.
