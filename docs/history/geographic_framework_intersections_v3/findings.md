# Separate physical-intersection framework — v3 review candidate

No production input, crash assignment or map was changed. Roadway and corridor
geometry remains v2; only a separately stored intersection layer is new.

| Measure | NODEIDs |
|---|---:|
| Existing intersections | 45,199 |
| Revised, supported by qualifying endpoint pairs | 39,402 |
| Existing nodes removed | 5,819 |
| Newly qualifying nodes added | 22 |
| Nodes with unresolved connectivity | 4,443 |
| Unresolved nodes with no independently qualifying pair, withheld | 3,834 |
| Retained nodes with other unresolved pairs | 609 |

Known physical evidence means the two different SegmentIDs share NODEID and
identical A–Z endpoint levels, with eligible roadway functions. This is LION
connectivity evidence, not independent field verification. Unknown levels, unclear
roadway functions, and virtual flags conflicting with a physical-only release
are not silently resolved. This version is conservative and incomplete until the
unresolved queue is reviewed; do not promote it as an exhaustive intersection list.

Ordinary non-corridor RW1/3/4 pieces with NonPed blank/D can qualify, including
ordinary-street bridges. Other vehicular-only street/structure roles remain
unresolved; NonPed V alone does not prove either a highway or an ordinary street.
RW2 is a highway function even without CorridorID. RW9/independent SegmentTyp E
is a ramp function. No roadway membership or geometry is reclassified here.
No ordinary–highway pair qualifies. Ramp–corridor/ramp and corridor–corridor pairs
cannot qualify. One valid ordinary pair is sufficient to retain a mixed-level node.
Only names from qualifying pairs populate IntersectingStreets; the per-level
AcceptedNamePairsJSON prevents pooling unrelated street pairs in future matching.

## Requested validation cases

| NODEID / location | Endpoint evidence | Outcome |
|---|---|---|
| 12364, Battery Park Underpass / Hugh L. Carey Tunnel | Highway mainline / Corridor; both `*` | Excluded; highway–corridor geometry is not an ordinary intersection |
| 95058, Battery Place / Battery Park Underpass / West Street | Battery Place M; underpass and West Street highway pieces `*` | Excluded; no qualifying ordinary-street pair |
| 14535, Hicks Street / Carey entrance ramp | Hicks segment 0021943 M; ramp 0021938 M; another Hicks piece `*` | Retained on the known M/M pair; unknown other pair does not invalidate it |
| 15165, Greenwich Street / Carey exit | Greenwich 0023049 M; exit ramp 0023045 M | Retained |
| 14593, Third Avenue / 24 Street under Gowanus | Third Avenue 0138497/0138496 `*`; 24 Street 0323275 M; expressway excluded by corridor function | Surface pair unresolved, not automatically discarded as grade-separated |
| 71636, Broadway / Henry Hudson northbound entrance | Broadway 0122200/0122199 M; entrance ramp 0121775 M | Retained |
| 91893, Edson Avenue / New England southbound exit 11 | Edson 0179712/0179710 M; exit ramp 0095057 M | Retained |

In Brooklyn, 70 NODEIDs have both Third Avenue and Gowanus Expressway endpoints.
None is retained in this conservative candidate; 47 have unresolved potentially
qualifying surface-roadway pairs. Their missing level evidence must be resolved
using physical roadbed topology or another authoritative connectivity source.
Do not interpret these exclusions as evidence that the surface intersections do
not physically exist. No Gowanus mainline name enters a qualifying name pair.

48 retained nodes also contain known grade-separated ordinary-roadway pairs: the
incompatible pairs are excluded without discarding another valid pair at the node.
815 retained nodes have qualifying ramp–street pairs. 339 retained nodes lose one
or more nonqualifying names. Two retained NODEIDs have qualifying pairs at multiple
levels; pair-level matching evidence is retained instead of inventing new IDs.

The earlier 39,593 projection used RW1 as its ordinary-street proxy and did not
withhold contradictory virtual-node or unresolved roadway-function evidence.
This implementation also considers pedestrian-accessible ordinary bridge pieces;
therefore the projection and new count have different explicitly documented roles.
The new count is 191 lower than that preliminary projection.

## Review artifacts

- intersections.gpkg / physical_intersections: new node layer, original NODEIDs.
- qualifying_roadway_pairs.csv: allowed street-name/segment/level pairs.
- unresolved_nodes.csv and unresolved_roadway_pairs.csv: review queue.
- added_intersections.csv and removed_intersections.csv: changes against production.
- endpoint_evidence.csv and validation_* files: reproducible case evidence.
- summary.json, targeted_validation.json and protected_source_hashes.json.

Metadata sources:
- https://s-media.nyc.gov/agencies/dcp/assets/files/pdf/data-tools/bytes/lion_metadata.pdf
- https://s-media.nyc.gov/agencies/dcp/assets/files/pdf/data-tools/bytes/node_metadata.pdf
