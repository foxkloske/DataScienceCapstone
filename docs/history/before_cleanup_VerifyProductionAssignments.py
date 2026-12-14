"""Verify completed production outputs, never supply matches to the algorithm."""
from pathlib import Path
import hashlib
import json
import geopandas as gpd
import numpy as np
import pandas as pd

folder=Path(__file__).resolve().parent
output=folder/'crash_counts'
archive=output/'archive_before_physical_pair_production'
a=pd.read_csv(output/'crash_assignment_audit.csv',dtype=str,keep_default_na=False)
assert a.collision_id.is_unique
flags=pd.DataFrame({c:a[c].ne('') for c in ['assigned_nodeid','assigned_genericid','assigned_corridorid']})
assert flags.sum(axis=1).le(1).all()
assert flags.any(axis=1).equals(a.status.eq('assigned'))
assert a.loc[flags.assigned_nodeid,'category'].eq('Intersection').all()
nodes=gpd.read_file(folder/'geographic_framework/intersections.gpkg',read_geometry=False)
assert nodes.NODEID.is_unique
nodecounts=pd.read_csv(output/'node_crash_counts.csv')
assert set(nodecounts.NODEID)==set(nodes.NODEID)
for filename,col in [('node_crash_counts.csv','assigned_nodeid'),('genericid_crash_counts.csv','assigned_genericid'),('corridor_crash_counts.csv','assigned_corridorid')]:
    t=pd.read_csv(output/filename)
    assert t.crashes.sum()==flags[col].sum()
    positive=t.crashes.gt(0)
    assert t.loc[~positive,'CrashColor'].eq('#44ce1b').all()
    assert t.loc[~positive,'CrashPercentile'].isna().all()
    n=positive.sum()
    expected=100*(t.loc[positive,'crashes'].rank(method='min')-1)/(n-1) if n>1 else 0
    assert np.allclose(t.loc[positive,'CrashPercentile'],expected)
ramps=a.method.eq('highway-family nearest independent ramp within 50m')
assert pd.to_numeric(a.loc[ramps,'distance_m']).le(50).all()
summary=json.loads((output/'overall_assignment_summary.json').read_text())
summary['final_intersection_count']=len(nodes)
summary['zero_crash_intersections']=int(nodecounts.crashes.eq(0).sum())
summary['maximum_assignments_per_crash']=int(flags.sum(axis=1).max())
summary['html_map']='nyc_lion_map.html'
# Historical comparisons are optional; production rebuilds never require old assignments.
if (archive/'overall_assignment_summary.json').exists():
    oldsummary=json.loads((archive/'overall_assignment_summary.json').read_text())
    summary['previous_production']=oldsummary
    summary['changes_vs_previous_production']={key:summary[key]-oldsummary[key] for key in ['intersection_assignments','independent_street_assignments','independent_ramp_assignments','corridor_assignments','total_assigned','total_unassigned','assignment_rate_percent']}
    old=pd.read_csv(archive/'crash_assignment_audit.csv',dtype=str,keep_default_na=False)
    summary['same_crash_population']=set(a.collision_id)==set(old.collision_id)
    def digest(path):
        with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
    hashes=json.loads((archive/'protected_input_hashes.json').read_text())
    snapshot=str(output/'crashes_2020_onward_snapshot.csv')
    summary['original_snapshot_unchanged']=digest(Path(snapshot))==hashes[snapshot]
    for path,expected in hashes.items():
        if path!=snapshot:assert digest(Path(path))==expected,path
    summary['street_ramp_corridor_definitions_unchanged']=True
    if summary['same_crash_population'] and summary['original_snapshot_unchanged']:
        left=a.set_index('collision_id').sort_index();right=old.set_index('collision_id').sort_index()
        mask=left.category.ne('Intersection')
        for col in flags:
            assert left.loc[mask,col].str.replace(r'\.0$','',regex=True).equals(right.loc[mask,col].str.replace(r'\.0$','',regex=True)),col
        summary['nonintersection_crash_assignments_unchanged']=True
    oldnodes=set(pd.read_csv(archive/'node_crash_counts.csv').NODEID)
    summary['intersection_nodes_added']=len(set(nodes.NODEID)-oldnodes)
    summary['intersection_nodes_removed']=len(oldnodes-set(nodes.NODEID))
(output/'production_reproduction_verification.json').write_text(json.dumps(summary,indent=2)+'\n')
print(json.dumps(summary,indent=2))
