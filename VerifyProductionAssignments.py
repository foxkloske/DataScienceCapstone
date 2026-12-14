"""Verify completed production outputs, never supply matches to the algorithm."""
from pathlib import Path
import json
import argparse
import geopandas as gpd
import numpy as np
import pandas as pd

folder=Path(__file__).resolve().parent
output=folder/'crash_counts'
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--report', type=Path, default=output/'production_reproduction_verification.json')
args=parser.parse_args()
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
# Every count population and assigned identifier must belong to its retained unit.
package=folder/'geographic_framework_ramps_v2/geographic_framework.gpkg'
independent=gpd.read_file(package,layer='independent_streets',columns=['GenericID'],read_geometry=False)
corridors=gpd.read_file(package,layer='corridor_segments',columns=['CorridorID'],read_geometry=False)
for filename, column, source_ids in [
    ('node_crash_counts.csv','assigned_nodeid',set(nodes.NODEID)),
    ('genericid_crash_counts.csv','assigned_genericid',set(independent.GenericID)),
    ('corridor_crash_counts.csv','assigned_corridorid',set(corridors.CorridorID))]:
    counts=pd.read_csv(output/filename)
    identifier=counts.columns[0]
    assert counts[identifier].is_unique
    assert counts.crashes.ge(0).all()
    assert set(counts[identifier])==source_ids
    values=a.loc[flags[column],column]
    if column!='assigned_corridorid':values=pd.to_numeric(values)
    assert set(values)<=source_ids,column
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
args.report.write_text(json.dumps(summary,indent=2)+'\n')
print(json.dumps(summary,indent=2))
