Separate function-based v5 intersection framework; NOT PRODUCTION.
Read BuildPhysicalIntersectionsV5.py and function_rules.json for explicit decisions.
NonPed is retained for audit but never gates ordinary-street or physical evidence.
Functional decisions are based on RW_TYPE, SegmentTyp, approved CorridorID, scoped
access-road identities, entrance/exit names, and street-named versus facility-named
bridge/tunnel structures. Same SegmentID conflicting functional names stay unresolved.
Airport/park/driveway rules are classification decisions, not new geographic filters:
all original v2 street/corridor geometries remain unchanged. Public street names such
as North Conduit Avenue, International Airport Center Boulevard, Bridge Park Drive,
and Queens East/West/Center Drive are not excluded by an airport/park substring.
Dedicated circulation rules are intentionally scoped by name/borough. No claim of
complete verified facility boundaries or present-day ownership is made. Ambiguous
function remains a review case; nearby public streets are never excluded by a buffer.
Physical connectivity follows v4: known A-Z compatible retained endpoints, or two
different physical roadways/PhysicalIDs at a shared physical NODEID with compatible
known levels, reached via explicit faux links or identifier-linked physical stretches.
No imputation of * to M, no nearest-road lookup, no jumping to the next intersection.
Known conflicts and mainline/ramp-ramp interchanges do not qualify. One valid pair
retains a node despite other incompatible or unresolved pairs. Only names from
qualifying pairs enter the node layer; pair evidence must constrain future matching.
Virtual flags require physical verification rather than a blanket inclusion.
Original generic NODEIDs and node coordinates are preserved. No assignments or map
are generated. v3/v4 and production were hashed to verify they remain unchanged.
