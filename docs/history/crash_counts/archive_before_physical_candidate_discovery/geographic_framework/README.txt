AUTHORITATIVE PHYSICAL INTERSECTION FRAMEWORK

Builder: ../BuildIntersections.py. No experimental output is an input.
Roadway scope: unchanged ../geographic_framework_ramps_v2/geographic_framework.gpkg.
No park, airport, driveway, ownership, review-rectangle, or NonPed restrictions.

Roadway roles retain the agreed function rules: approved CorridorID and existing
standalone bridge/tunnel mainlines cannot form intersection pairs. RW_TYPE=2
alone does not imply mainline: an independent type-2 street remains eligible,
with explicit ramp attributes and entrance/exit recognition taking precedence. RW_TYPE=9 or
SegmentTyp=E, and the approved entrance/exit name rules, identify ramps. Remaining
RW1/street-named RW3 structures are ordinary streets. Conflicting segment records
remain unresolved. Refer to the classify function for exact rule order/patterns.

Ordinary/ordinary requires distinct normalized names; ramp/ordinary may qualify.
Same positive PhysicalID/GenericID, same-road continuations, ramp/ramp and mainline
interchanges cannot qualify. Evaluate individual pairs, never a pooled node list.
Known endpoint levels must agree. Unknown levels are not imputed; they require
separate physical roadbeds sharing NODEID and known level, reached by bounded
explicit faux links or GenericID/PhysicalID stretches. Traversal stops at physical
junctions and never searches an unrelated next intersection. Virtual flags require
physical verification. Known incompatible levels are never overridden.

intersections.gpkg / physical_intersections: final nodes with original NODEIDs.
qualifying_roadway_pairs.csv: permitted connections; names from opposite sides
must validate together. Merely appearing somewhere at the node is insufficient.
physical_roadbed_evidence.csv: physical witnesses and representation-link paths.
unresolved_roadway_pairs.csv: pairs still needing evidence or function review.
summary.json: counts, unresolved nodes and method version.

Only qualifying names appear in node tooltips. Existing crash normalization and
verified alias policy expand individual pair sides in CrashCountProcessing.py,
never across unrelated pairs. Original roadbed records are read-only evidence;
no unfiltered roadway geometry becomes a new analysis unit.
