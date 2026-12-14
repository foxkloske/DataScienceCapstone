# Build a separate ramp-independent geographic framework.
# Run with: .venv-1/bin/python DataScienceCapstone/BuildRampIndependentGeography.py
# Production maps, assignments, intersections, and naming dictionaries stay unchanged.
from pathlib import Path
from collections import defaultdict
import hashlib
import json
import geopandas as gpd
import pandas as pd
from shapely.geometry import Polygon

folder=Path(__file__).resolve().parent
output=folder/'geographic_framework_ramps_v2'
output.mkdir(exist_ok=False) # Refuse to overwrite an existing version.
protected=[folder/'map.py',folder/'CrashTest.py',folder/'CrashCountProcessing.py',folder/'CreateCorridors.py',folder/'nyc_lion_map.html']
protected+=list((folder/'corridors').glob('*'))
protected+=list((folder/'crash_counts').glob('*.csv'))
protected+=list((folder/'crash_counts').glob('*.gpkg'))
protected += list((folder/'lion'/'lion.gdb').rglob('*'))
protected += list((folder/'ramp_geography_investigation').glob('*'))
protected=[p for p in protected if p.is_file()]
def fingerprint(path):
    with path.open('rb') as source:return hashlib.file_digest(source,'sha256').hexdigest()
before={str(path):fingerprint(path) for path in protected}

fields=['SegmentID','Street','SAFStreetName','GenericID','PhysicalID','RB_Layer','RW_TYPE','FeatureTyp','TrafDir',
        'NodeIDFrom','NodeIDTo','NodeLevelF','NodeLevelT','SegmentTyp','SpecAddr','NonPed']
# Keep every source attribute and the original geometry/CRS, not just mapped fields.
source=gpd.read_file(folder/'lion'/'lion.gdb',layer='lion')
source['RWCode']=source.RW_TYPE.fillna('').str.strip()
keep=(source.RB_Layer.isin(['G','B']) & source.FeatureTyp.eq('0') & source.RWCode.isin(['1','2','3','4','9'])
      & ~source.TrafDir.fillna('').str.strip().isin(['P','']))
for coords in [
 [(-74.010598,40.687670),(-74.015073,40.696890),(-74.030863,40.685042),(-74.022636,40.681124)],
 [(-73.889664,40.780087),(-73.861012,40.790285),(-73.896459,40.801918)]]:
    polygon=gpd.GeoSeries([Polygon(coords)],crs=4326).to_crs(source.crs).iloc[0]
    keep &= ~source.geometry.within(polygon)
retained=source[keep].copy()
processed=gpd.read_file(folder/'crash_counts'/'processed_segment_crash_counts.gpkg',read_geometry=False)
columns=['SegmentID','Street','SAFStreetName','GenericID','RB_Layer','RW_TYPE','FeatureTyp','TrafDir']
def signatures(d):
    x=d[columns].copy()
    for c in columns:
        if c=='GenericID':x[c]=pd.to_numeric(x[c],errors='coerce').fillna(-1).astype(float)
        else:x[c]=x[c].fillna('').astype(str).str.strip()
    return x.value_counts().sort_index()
pd.testing.assert_series_equal(signatures(retained),signatures(processed),check_names=False)
assert len(retained)==142705
lookup=pd.read_csv(folder/'corridors'/'corridor_lookup.csv',dtype=str)
name_to_id=lookup.set_index('CorridorName').CorridorID
crosswalk=pd.read_csv(folder/'corridors'/'corridor_segment_crosswalk.csv')

# Exact reproduction of CURRENT membership, including GenericID propagation.
def membership(table,seeds,exclude_ramps=False):
    pairs=seeds[['GenericID','CorridorID']].dropna().drop_duplicates()
    shared=pairs.groupby('GenericID').CorridorID.nunique().loc[lambda n:n>1].index
    single=pairs[~pairs.GenericID.isin(shared)].set_index('GenericID').CorridorID
    result=table.GenericID.map(single)
    special=table.GenericID.isin(shared)
    result.loc[special]=table.loc[special,'Street'].str.strip().map(name_to_id)
    if exclude_ramps: result.loc[table.RWCode.eq('9')]=pd.NA
    return result
retained['CurrentCorridorID']=membership(retained,crosswalk)
ramp=retained.RWCode.eq('9')
current_corr=retained.CurrentCorridorID.notna()
# Proposed projection: remove ramps BEFORE seeding AND at every propagation step.
# Preserve non-ramp approved-name pieces, including existing RW1 approaches.
seeds=retained[~ramp & retained.Street.str.strip().isin(name_to_id.index)].copy()
seeds['CorridorID']=seeds.Street.str.strip().map(name_to_id)
retained['ProjectedCorridorID']=membership(retained,seeds,exclude_ramps=True)
new_corr=retained.ProjectedCorridorID.notna()
assert not (ramp & new_corr).any()
assert set(retained.loc[new_corr,'ProjectedCorridorID'])<=set(lookup.CorridorID)


# Each row receives one role BEFORE grouping by an identifier. A GenericID shared
# with a corridor must never pull corridor pieces into the independent geometry.
valid_id = retained.GenericID.notna() & retained.GenericID.gt(0)
retained['CorridorID'] = retained.pop('ProjectedCorridorID')
retained['IsRamp'] = ramp
retained['AnalysisUnitType'] = 'Unassigned: missing GenericID'
retained.loc[new_corr, 'AnalysisUnitType'] = 'CorridorID'
retained.loc[~new_corr & valid_id, 'AnalysisUnitType'] = 'GenericID'
retained['AnalysisUnitID'] = retained.CorridorID
independent_mask = retained.AnalysisUnitType.eq('GenericID')
retained.loc[independent_mask, 'AnalysisUnitID'] = retained.loc[independent_mask, 'GenericID'].astype('int64').astype(str)
# This local row number distinguishes repeated LION records; it replaces no ID.
retained['FrameworkRowID'] = range(len(retained))
independent = retained[independent_mask].copy()
corridors = retained[new_corr].copy()
unassigned = retained[~new_corr & ~valid_id].copy()

# Check pieces, rather than merely checking GenericIDs. Repeated SAF records can
# describe the same geometry, but they must all agree on its analysis unit.
retained['TypedUnitKey'] = retained.AnalysisUnitType + ':' + retained.AnalysisUnitID.fillna('')
assert retained.groupby('SegmentID').TypedUnitKey.nunique().max() == 1
# Missing/empty geometries are retained source records, not shared roadway shapes.
nonempty = retained.geometry.notna() & ~retained.geometry.is_empty
geometry_keys = retained.loc[nonempty].geometry.to_wkb()
conflicts = retained.loc[nonempty].groupby(geometry_keys).TypedUnitKey.nunique()
conflict_keys = conflicts[conflicts.gt(1)].index
# Coincident source geometries can represent different roads/levels. Preserve
# their original records; flag them instead of deleting or reassigning roads.
coincident = retained.loc[nonempty].loc[geometry_keys.isin(conflict_keys)]
coincident[['SegmentID','GenericID','Street','RW_TYPE','NodeLevelF','NodeLevelT','CorridorID','TypedUnitKey']].to_csv(output/'coincident_source_geometry_review.csv', index=False)
assert set(independent.FrameworkRowID).isdisjoint(set(corridors.FrameworkRowID))
assert len(independent) + len(corridors) + len(unassigned) == len(retained)
assert not corridors.IsRamp.any()
assert retained.loc[ramp, 'AnalysisUnitType'].eq('GenericID').all()
previous_ramps = retained[ramp & current_corr]
assert previous_ramps.SegmentID.nunique() == 108
assert previous_ramps.AnalysisUnitType.eq('GenericID').all()
assert set(corridors.CorridorID) == set(lookup.CorridorID)
# Non-ramp membership stays exactly the same, even on mixed-role GenericIDs.
assert retained.loc[~ramp, 'CurrentCorridorID'].fillna('').equals(retained.loc[~ramp, 'CorridorID'].fillna(''))
assert retained.geometry.equals(source.loc[retained.index].geometry)

# One GeoPackage keeps the complete network and the two role-specific selections.
# No dissolve: all original pieces and identifiers remain inspectable. Grouping
# the independent layer by GenericID later is safe because it has no corridor pieces.
package = output/'geographic_framework.gpkg'
retained.to_file(package, layer='retained_network', driver='GPKG')
independent.to_file(package, layer='independent_streets', driver='GPKG')
corridors.to_file(package, layer='corridor_segments', driver='GPKG')
unassigned.to_file(package, layer='missing_genericid', driver='GPKG')

# Reopen the saved results: verify geometry and membership survived serialization.
reloaded = gpd.read_file(package, layer='retained_network').sort_values('FrameworkRowID')
assert reloaded.geometry.to_wkb().tolist() == retained.geometry.to_wkb().tolist()
assert reloaded.TypedUnitKey.tolist() == retained.TypedUnitKey.tolist()
assert reloaded.loc[reloaded.IsRamp.astype(bool), 'CorridorID'].isna().all()
assert reloaded.crs == source.crs
for layer, expected in [('independent_streets', independent), ('corridor_segments', corridors), ('missing_genericid', unassigned)]:
    saved = gpd.read_file(package, layer=layer)
    assert saved.FrameworkRowID.tolist() == expected.FrameworkRowID.tolist()
    assert saved.geometry.to_wkb().tolist() == expected.geometry.to_wkb().tolist()

# A compact crosswalk records piece membership without duplicating geometry.
keys = ['FrameworkRowID','SegmentID','GenericID','Street','RW_TYPE','IsRamp','CurrentCorridorID','CorridorID','AnalysisUnitType','AnalysisUnitID']
retained[keys].to_csv(output/'segment_unit_crosswalk.csv', index=False)
previous_ramps[keys].to_csv(output/'reclassified_corridor_ramps.csv', index=False)
counts = lookup[['CorridorID','CorridorName']].copy()
counts['SegmentCount'] = counts.CorridorID.map(corridors.groupby('CorridorID').SegmentID.nunique()).astype(int)
counts.to_csv(output/'corridor_lookup.csv', index=False)

summary = {
 'retained_rows':len(retained), 'retained_segmentids':int(retained.SegmentID.nunique()),
 'corridor_rows':len(corridors), 'corridor_segmentids':int(corridors.SegmentID.nunique()),
 'corridors':int(corridors.CorridorID.nunique()),
 'independent_rows':len(independent), 'independent_segmentids':int(independent.SegmentID.nunique()),
 'independent_genericids':int(independent.GenericID.nunique()),
 'ramp_rows':int(ramp.sum()), 'ramp_segmentids':int(retained[ramp].SegmentID.nunique()),
 'reclassified_ramp_segmentids':int(previous_ramps.SegmentID.nunique()),
 'missing_genericid_rows':len(unassigned),
 'segmentid_membership_conflicts':0, 'coincident_source_geometry_groups_across_units':len(conflict_keys), 'coincident_source_geometry_rows':len(coincident), 'removed_geometries':0, 'missing_or_empty_geometry_rows':int((~nonempty).sum()),
 'intersection_definitions_changed':False, 'assignments_rerun':False,
 'additional_names_activated':False, 'production_map_regenerated':False
}
projection = json.loads((folder/'ramp_geography_investigation'/'projection_summary.json').read_text())
comparisons = {'retained_rows':'retained_source_rows','retained_segmentids':'retained_distinct_segmentids',
 'corridor_rows':'projected_corridor_rows','corridor_segmentids':'projected_corridor_segmentids',
 'independent_rows':'projected_independent_rows','independent_segmentids':'projected_independent_segmentids',
 'independent_genericids':'projected_independent_genericids','corridors':'corridors_with_remaining_geometry'}
summary['projection_discrepancies'] = {k: {'actual':summary[k], 'projected':projection[v]} for k,v in comparisons.items() if summary[k] != projection[v]}
assert not summary['projection_discrepancies']
assert all(fingerprint(path) == before[str(path)] for path in protected)
(output/'validation_summary.json').write_text(json.dumps(summary, indent=2)+'\n')
(output/'protected_source_hashes.json').write_text(json.dumps(before, indent=2)+'\n')
(output/'README.txt').write_text("""SEPARATE GEOGRAPHIC FRAMEWORK: ramps independent, version 2
Not connected to map.py or crash assignment processing.

geographic_framework.gpkg uses original LION CRS and unchanged source geometry.
retained_network: every retained source row, including 9 missing GenericID rows.
independent_streets: non-corridor pieces only, with positive original GenericID.
corridor_segments: non-ramp corridor pieces only, with the existing 54 IDs.
missing_genericid: 9 retained records needing an ID decision, not silently dropped.
Do not reconstruct independent geometries from the complete network by GenericID:
9 GenericIDs span corridor and independent roles. Use independent_streets instead.
Repeated source/SAF records remain; distinct SegmentID counts avoid counting these
as additional segments. No line geometries were aggregated or dissolved.
CurrentCorridorID is historical audit metadata, never the new membership column.
CorridorID is always empty on RW_TYPE=9. GenericID remains on every original row
as source metadata, including corridor rows; AnalysisUnitType defines membership.
Intersections and all crash results remain production-version outputs, unchanged.
No crash counts are included in this new framework.
Coincident source geometry across different SegmentIDs is reported separately
for review; record-level unit membership is exclusive, spatial overlap is not
guaranteed absent. Source geometries were preserved without resolving overlaps.
""")
print(json.dumps(summary, indent=2))
