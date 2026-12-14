"""Resolve saved multiple-candidate 311 matches using coordinates only within that set."""
from pathlib import Path
import hashlib
import json
import numpy as np
import pandas as pd
import geopandas as gpd

FOLDER = Path(__file__).resolve().parent
BASE = FOLDER / '311_samples/selected_21_complaint_types'
SOURCE = BASE / 'assignment_extension/assignment_audit.csv'
OUTPUT = BASE / 'candidate_disambiguation'


def main():
    # Read the latest audit as strings so all previous fields are preserved exactly.
    source_hash = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    old = pd.read_csv(SOURCE, dtype=str, keep_default_na=False)
    result = old.copy()
    previous = old.outcome.eq('assigned')
    assert previous.sum() == 13429 and old.unique_key.is_unique
    latitude = pd.to_numeric(old.latitude, errors='coerce')
    longitude = pd.to_numeric(old.longitude, errors='coerce')
    valid = latitude.between(-90, 90) & longitude.between(-180, 180) & latitude.ne(0) & longitude.ne(0)
    multiple = ~previous & pd.to_numeric(old.candidate_count).gt(1) & old.target_unit_type.isin(['GenericID', 'NODEID'])
    targets = multiple & valid
    result['candidate_spatial_result'] = 'not tested'
    result['candidate_spatial_distance_m'] = np.nan
    result['candidate_spatial_runner_up_distance_m'] = np.nan
    result['candidate_distances_json'] = ''
    # Distances use the same meter-based CRS as the crash and preceding 311 tests.
    points = gpd.GeoSeries(gpd.points_from_xy(longitude[targets], latitude[targets]), index=old.index[targets], crs=4326).to_crs(32618)
    streets = gpd.read_file(FOLDER / 'geographic_framework_ramps_v2/geographic_framework.gpkg', layer='independent_streets').to_crs(32618)
    nodes = gpd.read_file(FOLDER / 'geographic_framework/intersections.gpkg', layer='physical_intersections').to_crs(32618)
    # Multiple roadway pieces of one GenericID form one candidate. Minimum piece
    # distance equals distance to that unit's combined geometry; no dissolve needed.
    street_groups = {str(int(gid)): group.geometry for gid, group in streets.groupby('GenericID')}
    node_groups = {str(int(nid)): group.geometry for nid, group in nodes.groupby('NODEID')}
    for i, point in points.items():
        ids = old.at[i, 'candidate_ids'].split(';')
        assert len(set(ids)) == int(old.at[i, 'candidate_count'])
        lookup = street_groups if old.at[i, 'target_unit_type'] == 'GenericID' else node_groups
        # Missing/invalid candidate geometry must not silently reduce the set.
        if any(cid not in lookup or lookup[cid].is_empty.any() or lookup[cid].isna().any() for cid in ids):
            result.at[i, 'candidate_spatial_result'] = 'candidate geometry unavailable'
            continue
        distances = {cid: float(lookup[cid].distance(point).min()) for cid in ids}
        assert all(np.isfinite(d) and d >= 0 for d in distances.values())
        ranked = sorted(distances, key=distances.get)
        first, second = distances[ranked[0]], distances[ranked[1]]
        result.at[i, 'candidate_distances_json'] = json.dumps(distances, sort_keys=True)
        result.at[i, 'candidate_spatial_distance_m'] = first
        result.at[i, 'candidate_spatial_runner_up_distance_m'] = second
        if np.isclose(first, second, atol=1e-8, rtol=0):
            result.at[i, 'candidate_spatial_result'] = 'tied nearest existing candidates'
            continue
        result.at[i, 'assigned_unit_type'] = old.at[i, 'target_unit_type']
        result.at[i, 'assigned_unit_id'] = ranked[0]
        result.at[i, 'outcome'] = 'assigned'
        result.at[i, 'reason'] = 'unique nearest within previously validated candidate set'
        result.at[i, 'method'] = 'coordinate disambiguation of existing matching candidates'
        result.at[i, 'remaining_failure_reason'] = ''
        result.at[i, 'candidate_spatial_result'] = 'assigned'
    added = ~previous & result.outcome.eq('assigned')
    assert result.loc[previous, old.columns].equals(old.loc[previous])
    assert (added <= targets).all()
    assert all(result.at[i, 'assigned_unit_id'] in old.at[i, 'candidate_ids'].split(';') for i in result.index[added])
    assert hashlib.sha256(SOURCE.read_bytes()).hexdigest() == source_hash
    OUTPUT.mkdir(exist_ok=True)
    result.to_csv(OUTPUT / 'assignment_audit.csv', index=False)
    result.loc[targets].to_csv(OUTPUT / 'candidate_test_audit.csv', index=False)
    result.loc[added].to_csv(OUTPUT / 'additional_assignments.csv', index=False)
    result.loc[added].groupby(['complaint_type', 'assigned_unit_type']).size().rename('additional_assignments').reset_index().to_csv(OUTPUT / 'additional_by_complaint_and_unit.csv', index=False)
    rows = []
    for unit, group in result.loc[added].groupby('assigned_unit_type'):
        d = pd.to_numeric(group.candidate_spatial_distance_m)
        rows.append(dict(unit=unit, assigned=len(d), median_m=d.median(), mean_m=d.mean(), p90_m=d.quantile(.9), p95_m=d.quantile(.95), max_m=d.max(), over_50m=int(d.gt(50).sum())))
    pd.DataFrame(rows).to_csv(OUTPUT / 'assignment_distances.csv', index=False)
    rates = result.assign(success=result.outcome.eq('assigned')).groupby('complaint_type').agg(observations=('unique_key','size'), assigned=('success','sum')).reset_index()
    rates['assignment_rate_percent'] = 100 * rates.assigned / rates.observations
    rates.to_csv(OUTPUT / 'updated_rates_by_complaint_type.csv', index=False)
    summary = dict(observations=len(old), previous_assigned=int(previous.sum()), multiple_candidate_observations=int(multiple.sum()), valid_coordinate_targets=int(targets.sum()), invalid_coordinates=int((multiple & ~valid).sum()), additional_assignments=int(added.sum()), additional_by_unit=result.loc[added,'assigned_unit_type'].value_counts().to_dict(), test_outcomes=result.loc[targets,'candidate_spatial_result'].value_counts().to_dict(), assigned=int(result.outcome.eq('assigned').sum()), unassigned=int(result.outcome.ne('assigned').sum()), previous_rate_percent=100*previous.mean(), updated_rate_percent=100*result.outcome.eq('assigned').mean(), previous_successes_preserved=True, source_sha256=source_hash, distance_crs='EPSG:32618', distance_cap_m=None, tie_tolerance_m=1e-8, api_requests=0)
    (OUTPUT / 'summary.json').write_text(json.dumps(summary, indent=2)+'\n')
    print(json.dumps(summary, indent=2))
    print(pd.DataFrame(rows).to_string(index=False))
    print(result.loc[added].groupby(['complaint_type','assigned_unit_type']).size().to_string())


if __name__ == '__main__':
    main()
