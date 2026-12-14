"""Approved 311 corridor overrides and coordinate/name-validated sample extension."""
from pathlib import Path
from collections import defaultdict
import json
import hashlib
import pandas as pd
import geopandas as gpd
from CrashCountProcessing import (load_processed_network, nearest_units,
    qualifying_pair_matches, address_street_name, normalize_name, BOROUGHS)
from Test311SampleAssignments import name_metadata, accepted_names

FOLDER=Path(__file__).resolve().parent
SAMPLES=FOLDER/'311_samples/selected_21_complaint_types'
OUTPUT=SAMPLES/'assignment_extension'
APPROVED={
 'Belt Pkwy':'COR003','Queensboro/59th St Br':'COR016','Jackie Robinson/Interboro Pkwy':'COR029',
 'Van Wyck Expwy':'COR049','Henry Hudson Pkwy/Rt 9A':'COR025','Cross Bronx Expwy':'COR013',
 'Richmond Pkwy/Korean War Vets':'COR030','Hutchinson River Pkwy':'COR027','Whitestone Expwy':'COR053',
 'Kosciuszko Br - BQE':'COR031','Broadway Br - 220th St':'COR004','FDR Southbound':'COR018',
 'Hutchinson River Pkwy Br':'COR028','Mill Basin Br - Belt Pkwy':'COR037',
 'Alexander Hamilton/I-95 Cross Bronx Br':'COR001','Eastern Blvd Br - Edgewater Rd':'COR010'}


def main():
    OUTPUT.mkdir(exist_ok=True)
    source=SAMPLES/'assignment_experiment/assignment_audit.csv'
    sample_path=SAMPLES/'all_samples.csv'
    hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in [source,sample_path]}
    old=pd.read_csv(source,dtype=str,keep_default_na=False)
    coordinates=pd.read_csv(sample_path,usecols=['unique_key','latitude','longitude'],dtype=str,keep_default_na=False)
    assert old.unique_key.is_unique and coordinates.unique_key.is_unique
    revised=old.copy()
    extra=coordinates.set_index('unique_key').reindex(old.unique_key)
    lat=pd.to_numeric(extra.latitude,errors='coerce').to_numpy()
    lon=pd.to_numeric(extra.longitude,errors='coerce').to_numpy()
    revised['latitude']=lat;revised['longitude']=lon
    valid=revised.latitude.between(-90,90)&revised.longitude.between(-180,180)&revised.latitude.ne(0)&revised.longitude.ne(0)
    revised['valid_coordinates']=valid
    revised['extension_stage']='unchanged'
    revised['spatial_evidence']=''
    revised['spatial_result']='not tested'
    revised['distance_m']=float('nan')
    revised['nearest_genericid']='';revised['nearest_nodeid']=''
    revised['nearest_generic_distance_m']=float('nan');revised['nearest_node_distance_m']=float('nan')
    previous=old.outcome.eq('assigned')
    lookup=pd.read_csv(FOLDER/'geographic_framework_ramps_v2/corridor_lookup.csv',dtype=str)
    assert set(APPROVED.values())<=set(lookup.CorridorID)
    overrides=~previous & old.target_unit_type.eq('CorridorID') & old.bridge_highway_name.isin(APPROVED)
    assert int(overrides.sum())==1397
    for i in old.index[overrides]:
        revised.at[i,'assigned_unit_type']='CorridorID'
        revised.at[i,'assigned_unit_id']=APPROVED[old.at[i,'bridge_highway_name']]
        revised.at[i,'candidate_ids']=revised.at[i,'assigned_unit_id']
        revised.at[i,'candidate_count']='1';revised.at[i,'outcome']='assigned'
        revised.at[i,'reason']='user-approved exact 311 corridor mapping'
        revised.at[i,'method']='approved 311-specific name override'
        revised.at[i,'extension_stage']='approved_corridor_mapping'
    (OUTPUT/'approved_corridor_mappings.json').write_text(json.dumps({
        'scope':'311 only; user-approved 16 exact reported names; no global naming changes',
        'mappings':APPROVED},indent=2)+'\n')
    # Remaining corridor records are deliberately excluded from coordinate recovery.
    targets=~revised.outcome.eq('assigned') & old.address_type.str.strip().eq('') & valid & ~old.target_unit_type.eq('CorridorID')
    assert int(targets.sum())==2202
    points=gpd.GeoDataFrame({'CrashRow':old.index[targets]},
        geometry=gpd.points_from_xy(revised.loc[targets,'longitude'],revised.loc[targets,'latitude']),crs=4326).to_crs(32618)
    network=load_processed_network()  # Read existing data; no crash assignments or downloads.
    # Reuse already accepted, segment-scoped alternatives from the 311 baseline.
    aliases,roads=name_metadata()
    piece_names=defaultdict(set);piece_boroughs=defaultdict(set)
    for row in roads.itertuples():
        sid=str(row.SegmentID).strip();name=normalize_name(row.Street)
        names=accepted_names(row,aliases)
        piece_names[(sid,name)].update(names)
        piece_boroughs[sid].update(int(v) for v in [row.LBoro,row.RBoro] if pd.notna(v))
        if row.AnalysisUnitType=='GenericID':
            network['generic_names'][int(row.GenericID)].update(names)
    pairs=pd.read_csv(FOLDER/'geographic_framework/qualifying_roadway_pairs.csv',
        usecols=['NODEID','SegmentIDA','SegmentIDB','StreetA','StreetB'],dtype=str,keep_default_na=False).drop_duplicates()
    node_pairs=defaultdict(list)
    for row in pairs.itertuples():
        a,b=normalize_name(row.StreetA),normalize_name(row.StreetB)
        left=frozenset({a}|piece_names.get((row.SegmentIDA,a),set()))
        right=frozenset({b}|piece_names.get((row.SegmentIDB,b),set()))
        boroughs=piece_boroughs[row.SegmentIDA]&piece_boroughs[row.SegmentIDB]
        node_pairs[int(row.NODEID)].append((left,right,boroughs))
    unit_boroughs=defaultdict(set)
    for row in network['ordinary'].itertuples():
        unit_boroughs[int(row.GenericID)].update(int(v) for v in [row.LBoro,row.RBoro] if pd.notna(v))
    # Find nearest units BEFORE validating names. Exact cross-unit ties remain
    # unresolved, and a failed nearest candidate never triggers a farther search.
    nearest_streets=nearest_units(points,network['ordinary'],'GenericID').set_index('CrashRow')
    nearest_nodes=nearest_units(points,network['nodes'],'NODEID').set_index('CrashRow')
    for i in old.index[targets]:
        row=old.loc[i];revised.at[i,'extension_stage']='coordinate_test'
        borough=BOROUGHS.get(row.borough.strip().upper())
        full_address=row.incident_address.strip();reported=normalize_name(row.street_name)
        parsed=address_street_name(full_address)
        if normalize_name(full_address)==reported:parsed=''
        # An explicit address supports segment membership. Bounding intersection
        # fields do not override that evidence or create a node assignment.
        if parsed:
            revised.at[i,'spatial_evidence']='explicit street address'
            if reported and reported!=parsed:
                reason='conflicting incident-address and street-name evidence'
            elif i not in nearest_streets.index:
                reason='no nearest independent segment'
            else:
                candidate=nearest_streets.loc[i];gid=int(candidate.GenericID)
                revised.at[i,'nearest_genericid']=str(gid)
                revised.at[i,'nearest_generic_distance_m']=candidate.distance_m
                if candidate.nearest_unit_count>1:reason='tied nearest GenericIDs'
                elif borough is not None and borough not in unit_boroughs[gid]:reason='nearest segment borough mismatch'
                elif parsed not in network['generic_names'][gid]:reason='nearest segment street-name mismatch'
                else:
                    revised.at[i,'assigned_unit_type']='GenericID';revised.at[i,'assigned_unit_id']=str(gid)
                    revised.at[i,'distance_m']=candidate.distance_m;reason='assigned'
        else:
            explicit=[row.intersection_street_1.strip(),row.intersection_street_2.strip()]
            cross=[row.cross_street_1.strip(),row.cross_street_2.strip()]
            available=[]
            for fields in [explicit,cross]:
                if all(fields):available.append(tuple(normalize_name(v) for v in fields))
            distinct={tuple(sorted(pair)) for pair in available}
            if len(distinct)>1:reason='conflicting reported intersection pairs'
            elif not distinct:reason='insufficient explicit address or complete street pair'
            else:
                first,second=next(iter(distinct))
                # A primary street different from BOTH cross streets indicates
                # bounding-street evidence; that alone cannot establish a node.
                if reported and reported not in [first,second]:
                    reason='bounding-street evidence does not distinguish segment from intersection'
                elif i not in nearest_nodes.index:reason='no nearest retained intersection'
                else:
                    revised.at[i,'spatial_evidence']='consistent reported intersection pair'
                    candidate=nearest_nodes.loc[i];node=int(candidate.NODEID)
                    revised.at[i,'nearest_nodeid']=str(node)
                    revised.at[i,'nearest_node_distance_m']=candidate.distance_m
                    if candidate.nearest_unit_count>1:reason='tied nearest NODEIDs'
                    else:
                        qualified=[(left,right) for left,right,boros in node_pairs[node]
                                   if borough is None or borough in boros]
                        if not qualifying_pair_matches(first,second,qualified):reason='nearest node qualifying-pair or borough mismatch'
                        else:
                            revised.at[i,'assigned_unit_type']='NODEID';revised.at[i,'assigned_unit_id']=str(node)
                            revised.at[i,'distance_m']=candidate.distance_m;reason='assigned'
        revised.at[i,'spatial_result']=reason
        if reason=='assigned':
            unit=revised.at[i,'assigned_unit_type'];revised.at[i,'target_unit_type']=unit
            revised.at[i,'candidate_ids']=revised.at[i,'assigned_unit_id'];revised.at[i,'candidate_count']='1'
            revised.at[i,'eligible']='True';revised.at[i,'outcome']='assigned'
            revised.at[i,'reason']='nearest unit passed name/evidence validation'
            revised.at[i,'method']='nearest-first coordinate and validated '+unit
    # The original outcome columns on failed coordinate tests remain baseline;
    # spatial_result records the secondary reason separately without erasing history.
    assert revised.loc[previous,old.columns].equals(old.loc[previous])
    remaining_corridor=old.target_unit_type.eq('CorridorID') & ~previous & ~overrides
    assert revised.loc[remaining_corridor,old.columns].equals(old.loc[remaining_corridor])
    assert revised.loc[revised.outcome.eq('assigned'),'candidate_count'].eq('1').all()
    added=~previous & revised.outcome.eq('assigned')
    recovered=targets & revised.outcome.eq('assigned')
    revised['distance_review_over_50m']=revised.distance_m.gt(50)
    revised['remaining_failure_reason']=revised.reason.where(revised.outcome.ne('assigned'),'')
    revised.loc[targets & ~recovered,'remaining_failure_reason']=revised.loc[targets & ~recovered,'spatial_result']
    revised.loc[revised.outcome.ne('assigned')].groupby('remaining_failure_reason').size().reset_index(name='observations').to_csv(OUTPUT/'remaining_unassigned_reasons.csv',index=False)
    revised.to_csv(OUTPUT/'assignment_audit.csv',index=False)
    revised.loc[added].to_csv(OUTPUT/'additional_assignments.csv',index=False)
    revised.loc[targets].to_csv(OUTPUT/'coordinate_test_audit.csv',index=False)
    bycomplaint=revised.loc[added].groupby(['complaint_type','assigned_unit_type','extension_stage']).size().reset_index(name='additional_assignments')
    bycomplaint.to_csv(OUTPUT/'additional_assignments_by_complaint_and_unit.csv',index=False)
    revised.loc[targets & ~recovered].groupby(['complaint_type','spatial_result']).size().reset_index(name='observations').to_csv(OUTPUT/'coordinate_failure_reasons.csv',index=False)
    rates=revised.groupby('complaint_type').agg(observations=('unique_key','size'),assigned=('outcome',lambda x:x.eq('assigned').sum()))
    rates['assignment_rate_percent']=100*rates.assigned/rates.observations
    rates.to_csv(OUTPUT/'updated_rates_by_complaint_type.csv')
    distances=[]
    for unit,g in revised.loc[recovered].groupby('assigned_unit_type'):
        values=g.distance_m
        record={'unit':unit,'assignments':len(g),'median_m':values.median(),'mean_m':values.mean(),
                'p90_m':values.quantile(.9),'p95_m':values.quantile(.95),'max_m':values.max()}
        for limit in [5,10,25,50]:record[f'percent_within_{limit}m']=100*values.le(limit).mean()
        distances.append(record)
    pd.DataFrame(distances).to_csv(OUTPUT/'assignment_distances.csv',index=False)
    revised.loc[recovered].sort_values('distance_m',ascending=False).head(20).to_csv(OUTPUT/'largest_assignment_distances.csv',index=False)
    summary={'sample_rows':len(old),'previous_assignments_preserved':int(previous.sum()),
        'approved_corridor_additions':int(overrides.sum()),'remaining_corridor_unassigned':int(remaining_corridor.sum()),
        'coordinate_test_observations':int(targets.sum()),'coordinate_additions':int(recovered.sum()),
        'coordinate_additions_by_unit':revised.loc[recovered,'assigned_unit_type'].value_counts().to_dict(),
        'coordinate_failures':revised.loc[targets & ~recovered,'spatial_result'].value_counts().to_dict(),
        'updated_assigned':int(revised.outcome.eq('assigned').sum()),
        'updated_assignment_rate_percent':100*revised.outcome.eq('assigned').mean(),
        'remaining_unassigned':int(revised.outcome.ne('assigned').sum()),
        'remaining_unassigned_by_reason':revised.loc[revised.outcome.ne('assigned'),'remaining_failure_reason'].value_counts().to_dict(),
        'assigned_by_unit':revised.loc[revised.outcome.eq('assigned'),'assigned_unit_type'].value_counts().to_dict(),
        'distance_limit_m':None,'no_farther_candidate_search':True,'source_hashes':hashes}
    for path in [source,sample_path]:assert hashlib.sha256(path.read_bytes()).hexdigest()==hashes[path.name]
    (OUTPUT/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(json.dumps(summary,indent=2))
    print('\nADDITIONS\n'+bycomplaint.to_string(index=False))
    print('\nDISTANCES\n'+pd.DataFrame(distances).to_string(index=False))
    print('\nRATES\n'+rates.to_string())


if __name__=='__main__':
    main()
