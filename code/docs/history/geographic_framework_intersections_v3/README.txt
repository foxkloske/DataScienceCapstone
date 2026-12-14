Separate intersection geographic release candidate, not production.
Street/corridor geography remains the approved v2 framework referenced in summary.
intersections.gpkg contains only nodes with a qualified roadway pair.
Ordinary: noncorridor RW1/3/4 with NonPed not V. RW2 = highway, not ordinary.
RW9 and independent SegmentTyp E = ramp function (membership itself unchanged).
Other vehicular-only street/structure roles require review, not automatic inclusion.
Known compatible levels: identical A-Z at the respective shared endpoint.
Unknown/level-less levels are unresolved, never imputed to M.
Virtual-node flags trigger unresolved connectivity review, not a claim of no roads.
A node is retained when ANY pair qualifies even if other pairs are unresolved or
at different levels. At least one endpoint must have ordinary-street function.
Ordinary-ordinary requires different normalized names; ramp-ordinary does not.
Noncorridor pedestrian-accessible bridges can be ordinary streets; bridges are
not categorically discarded. This role evidence is conservative, not a field survey.
Only participating names enter IntersectingStreets. AcceptedNamePairsJSON and the
qualifying-pair CSV preserve level-scoped pair evidence: future crash matching must
validate a reported pair against these, not merely the union of all names at a node.
Multiple physical junction levels sharing NODEID are preserved as pair records;
no new NODEIDs are invented. They are flagged in the summary.
Unresolved pairs are excluded until resolved, but do not invalidate other pairs.
No original roadway geometry, corridor, production node definition, assignment,
normalization, crash name dictionary, or map is modified by this script.
