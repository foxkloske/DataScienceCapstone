Separate experiment only; production and earlier experiments unchanged.
Baseline: third corridor experiment. Additional assignments are incremental.
Scope: unmatched Table 2 street-only records explicitly labelled RAMP/EXIT/EX.
Other Table 2 CDR/service/side-road/walkway names are not presumed ramps.
Candidates: v2 independent RW_TYPE=9 pieces in the associated highway family,
using the prior name-family inventory's SegmentIDs, never its old role labels.
Multiple proposed highway parents use the union of those family candidates.
Explicit exits/directions are not enforced as additional candidate constraints:
this tests the requested highway-family nearest-ramp rule only.
Distances are point-to-line meters in EPSG:32618. No maximum distance cutoff.
Ties within 1 micrometer across different GenericIDs remain unmatched.
Tied pieces of one GenericID resolve to that GenericID.
No new corridor-name dictionary entries are activated; no geographic changes.
The audit retains coordinates, selected SegmentIDs, distances, ties and reasons.
