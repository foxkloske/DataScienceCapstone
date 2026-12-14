"""Explicit overlap refresh; only new/assignment-input-changed crashes are assigned.
Run with --start-date YYYY-MM-DD. Never generates website assets or geography.
"""
from pathlib import Path
import argparse
import json
import shutil
import pandas as pd
import numpy as np
import requests
import CrashCountProcessing as production
from CrashSnapshot import API, FIELDS, retrieve_snapshot, sha256

ROOT=Path(__file__).resolve().parent


def normalized_inputs(frame):
    """Compare location evidence, not IDs, source date/time or display formatting.

    The unchanged production matcher normalizes names; using exact stripped
    source names conservatively catches all meaningful name changes. Coordinate
    string formatting alone does not trigger reassignment.
    """
    result=frame[['on_street','cross_street','street_address','latitude','longitude']].copy()
    for field in ['on_street','cross_street','street_address']:
        result[field]=result[field].fillna('').astype(str).str.strip()
    for field in ['latitude','longitude']:
        result[field]=pd.to_numeric(result[field],errors='coerce')
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start-date',required=True,help='Inclusive refresh date, including intended overlap')
    args=parser.parse_args();start=pd.Timestamp(args.start_date)
    source=ROOT/'crash_counts';previous_meta=json.loads((source/'snapshot_metadata.json').read_text())
    if previous_meta['field_mapping_version']!='current_api_v1':raise ValueError('First migrate the legacy snapshot; cannot join incompatible IDs')
    assert sha256(source/'crashes_2020_onward_snapshot.csv')==previous_meta['sha256']
    oldraw=pd.read_csv(source/'crashes_2020_onward_snapshot.csv',dtype=str,keep_default_na=False)
    oldaudit=pd.read_csv(source/'crash_assignment_audit.csv',dtype=str,keep_default_na=False)
    assert oldraw.collision_id.is_unique and oldaudit.collision_id.is_unique
    assert oldraw.collision_id.tolist()==oldaudit.collision_id.tolist()
    oldmax=pd.to_datetime(oldraw.crash_date,format='ISO8601').max()
    assert pd.Timestamp('2020-01-01')<=start<=oldmax
    # Freeze an explicit end bound based on the currently published maximum.
    response=requests.get(API,params={'$select':'max(crash_date) as latest','$where':f"crash_date >= '{start.isoformat()}'"},timeout=180)
    response.raise_for_status();latest=pd.Timestamp(response.json()[0]['latest'])
    end=latest.normalize()+pd.Timedelta(days=1)
    token=pd.Timestamp.now(tz='UTC').strftime('%Y%m%dT%H%M%SZ')
    work=ROOT/'archive'/f'crash_incremental_{token}';work.mkdir(parents=True,exist_ok=False)
    refresh=work/'retrieval';refresh.mkdir()
    path=retrieve_snapshot(refresh,start_date=start.isoformat(),end_date_exclusive=end.isoformat())
    delta=pd.read_csv(path,dtype=str,keep_default_na=False)
    old=oldraw.set_index('collision_id');new=delta.set_index('collision_id')
    common=old.index.intersection(new.index)
    added=new.index.difference(old.index)
    prior_window=oldraw.loc[pd.to_datetime(oldraw.crash_date,format='ISO8601').ge(start),'collision_id']
    absent=pd.Index(prior_window).difference(new.index)
    # A date correction can move a record before the refresh bound. Resolve
    # absent old IDs explicitly before treating absence as deletion.
    moved=[];confirmed_removed=list(absent)
    if len(absent):
        returned=[]
        for offset in range(0,len(absent),100):
            ids=list(absent[offset:offset+100]);assert all(all(c in '0123456789abcdef' for c in i) for i in ids)
            r=requests.get(API,params={'$select':','.join(FIELDS),'$where':'collision_id in ('+','.join("'"+i+"'" for i in ids)+')','$limit':100},timeout=180)
            r.raise_for_status();returned.extend(r.json())
        if returned:
            found=pd.DataFrame(returned).reindex(columns=FIELDS).fillna('')
            assert found.collision_id.is_unique
            assert pd.to_datetime(found.crash_date,format='ISO8601').lt(start).all(),'Unexpected concurrent source change; do not activate'
            confirmed_removed=list(pd.Index(absent).difference(found.collision_id));moved=found.collision_id.tolist()
            delta=pd.concat([delta,found],ignore_index=True);new=delta.set_index('collision_id');common=old.index.intersection(new.index)
    equal=old.loc[common,FIELDS[1:]].eq(new.loc[common,FIELDS[1:]]).all(axis=1)
    revised_ids=common[~equal]
    overlap_end=oldmax.normalize()+pd.Timedelta(days=1)
    overlap_new_ids=added[pd.to_datetime(new.loc[added,'crash_date'],format='ISO8601').lt(overlap_end)]
    rows=[]
    for label,ids in [('new',added),('revised',revised_ids),('removed',confirmed_removed),('moved_before_window',moved)]:
        rows.extend({'collision_id':i,'change':label} for i in ids)
    pd.DataFrame(rows,columns=['collision_id','change']).to_csv(work/'observation_changes.csv',index=False)
    combined=pd.concat([oldraw.loc[~oldraw.collision_id.isin(set(delta.collision_id)|set(confirmed_removed))],delta],ignore_index=True).sort_values('collision_id').reset_index(drop=True)
    assert combined.collision_id.is_unique
    assert len(combined)==len(oldraw)+len(added)-len(confirmed_removed)
    stage=work/'new_production';stage.mkdir()
    combined.to_csv(stage/'crashes_2020_onward_snapshot.csv',index=False)
    retrieval_meta=json.loads((refresh/'snapshot_metadata.json').read_text())
    metadata=dict(field_mapping_version='current_api_v1',api=API,downloaded_rows=len(combined),sha256=sha256(stage/'crashes_2020_onward_snapshot.csv'),coverage_start=combined.crash_date.min(),coverage_end=combined.crash_date.max(),end_date_exclusive=end.isoformat(),retrieved_at_utc=retrieval_meta['retrieved_at_utc'],refresh_start_inclusive=start.isoformat(),refresh_validation=retrieval_meta,previous_snapshot_sha256=previous_meta['sha256'],note='Historical prefix retained; overlap and later records refreshed. Changes before refresh start are not exhaustively scanned.')
    (stage/'snapshot_metadata.json').write_text(json.dumps(metadata,indent=2)+'\n')
    production.OUTPUT=stage
    inputs=production.load_crashes(use_snapshot=True)
    old_by_id=oldaudit.set_index('collision_id');new_by_id=inputs.set_index('collision_id')
    shared=old_by_id.index.intersection(new_by_id.index)
    a=normalized_inputs(old_by_id.loc[shared]);b=normalized_inputs(new_by_id.loc[shared])
    unchanged=(a.eq(b)|(a.isna()&b.isna())).all(axis=1)
    changed_assignment_ids=shared[~unchanged]
    assign_ids=set(added)|set(changed_assignment_ids)
    selected=inputs.collision_id.isin(assign_ids)
    print(f'Incremental assignment: {int(selected.sum()):,} rows; reuse {int((~selected).sum()):,}',flush=True)
    network=production.load_processed_network() # one frozen context/index set
    subset=inputs.loc[selected].reset_index(drop=True)
    assigned=production.assign_crashes(subset,network) if len(subset) else None
    reused=inputs.loc[~selected].copy()
    result_columns=[c for c in oldaudit if c not in inputs.columns]
    previous=old_by_id.loc[reused.collision_id]
    for col in result_columns:reused[col]=previous[col].to_numpy()
    audit=pd.concat([reused,assigned],ignore_index=True) if assigned is not None else reused
    audit=audit.set_index('collision_id').loc[inputs.collision_id].reset_index()
    for col in ['assigned_nodeid','assigned_genericid']:audit[col]=pd.to_numeric(audit[col],errors='coerce').astype('Int64')
    for col in ['valid_coordinates','ambiguous','distance_review_over_50m']:
        audit[col]=audit[col].map(lambda x:x is True or str(x)=='True')
    audit['distance_m']=pd.to_numeric(audit.distance_m,errors='coerce')
    assert audit.collision_id.is_unique and audit.collision_id.tolist()==inputs.collision_id.tolist()
    flags=pd.DataFrame({c:audit[c].notna() if c!='assigned_corridorid' else audit[c].ne('') for c in ['assigned_nodeid','assigned_genericid','assigned_corridorid']})
    assert flags.sum(axis=1).le(1).all() and flags.any(axis=1).equals(audit.status.eq('assigned'))
    # Verify that every reused assignment remains identical, including unmatched rows.
    for col in ['assigned_nodeid','assigned_genericid','assigned_corridorid','analysis_unit_type','status','method']:
        left=audit.set_index('collision_id').loc[reused.collision_id,col]
        right=old_by_id.loc[reused.collision_id,col]
        if col in ['assigned_nodeid','assigned_genericid']:
            left=pd.to_numeric(left,errors='coerce').astype('Int64').astype('string').fillna('')
            right=pd.to_numeric(right,errors='coerce').astype('Int64').astype('string').fillna('')
        else:left=left.fillna('').astype(str);right=right.fillna('').astype(str)
        assert left.eq(right).all(),f'Reused assignment changed: {col}'
    summary=production.save_production_results(audit,network)
    for name,col,unit in [('genericid_crash_counts.csv','assigned_genericid','GenericID'),('node_crash_counts.csv','assigned_nodeid','NODEID'),('corridor_crash_counts.csv','assigned_corridorid','CorridorID')]:
        path=stage/name;t=pd.read_csv(path);positive=t.crashes.gt(0);n=int(positive.sum())
        t['CrashPercentile']=float('nan');t['CrashColor']='#44ce1b'
        if n>1:t.loc[positive,'CrashPercentile']=100*(t.loc[positive,'crashes'].rank(method='min')-1)/(n-1)
        elif n==1:t.loc[positive,'CrashPercentile']=0.
        t.loc[positive,'CrashColor']=t.loc[positive,'CrashPercentile'].map(lambda x:'#e51f1f' if x>=75 else '#f2a134' if x>=50 else '#f7e379' if x>=25 else '#bbdb44')
        actual=audit.loc[flags[col],col].value_counts()
        assert t.crashes.equals(t[unit].map(actual).fillna(0).astype(int))
        assert set(t[unit])==set(pd.read_csv(source/name)[unit])
        t.to_csv(path,index=False)
    report=dict(previous_observations=len(oldraw),current_observations=len(combined),new_observations=len(added),new_in_overlap=len(overlap_new_ids),existing_revised_raw_records=len(revised_ids),removed_observations=len(confirmed_removed),moved_before_refresh=len(moved),assignment_relevant_changed=len(changed_assignment_ids),observations_assigned_this_run=int(selected.sum()),unchanged_assignments_reused=len(reused),refresh_start=str(start),overlap_end_exclusive=str(overlap_end),latest_date=combined.crash_date.max(),previous_summary=json.loads((source/'overall_assignment_summary.json').read_text()),summary=summary,retrieval_validation=retrieval_meta,unchanged_assignments_verified=True,snapshot_audit_counts_reconciled=True,limitation='Updates earlier than refresh start are not exhaustively detected; API paging is not transactional.',retained_previous_production=str(work/'previous_production'))
    (stage/'incremental_update_validation.json').write_text(json.dumps(report,indent=2)+'\n')
    (source).rename(work/'previous_production');stage.rename(source)
    print('UPDATE_VALIDATED',json.dumps(report,indent=2),flush=True)


if __name__=='__main__':main()
