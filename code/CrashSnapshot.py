"""Versioned crash input boundary. No API access on import or cache reuse."""
from pathlib import Path
import hashlib
import json
import pandas as pd
import requests

API='https://data.cityofnewyork.us/resource/h9gi-nx95.json'
FIELD_MAPPINGS={
    'legacy_snapshot_v1':{'on_street_name':'on_street','off_street_name':'cross_street','cross_street_name':'street_address'},
    'current_api_v1':{'on_street_name':'on_street','cross_street_name':'cross_street','off_street_name':'street_address'},
}
FIELDS=['collision_id','crash_date','crash_time','borough','zip_code','on_street_name','cross_street_name','off_street_name','latitude','longitude']


def sha256(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def read_snapshot(path, metadata_path, *, acknowledge_snapshot=False):
    if not acknowledge_snapshot:
        raise RuntimeError('Cached crashes are a fixed snapshot, not live data. Use --use-snapshot to explicitly acknowledge its saved coverage, or --download with an explicit --end-date for a new snapshot.')
    metadata=json.loads(Path(metadata_path).read_text())
    version=metadata.get('field_mapping_version')
    if version not in FIELD_MAPPINGS:raise ValueError('Snapshot needs an explicit, validated field_mapping_version; never infer CROSS/OFF semantics.')
    if metadata.get('sha256') and sha256(path)!=metadata['sha256']:raise ValueError('Crash snapshot hash mismatch')
    data=pd.read_csv(path,dtype=str,keep_default_na=False)
    assert data.collision_id.ne('').all() and data.collision_id.is_unique
    dates=pd.to_datetime(data.crash_date,format='ISO8601',errors='raise')
    assert dates.notna().all() and dates.ge('2020-01-01').all()
    expected=metadata.get('downloaded_rows',metadata.get('retrieved'))
    if expected is not None:assert len(data)==int(expected)
    if metadata.get('end_date_exclusive'):assert dates.lt(metadata['end_date_exclusive']).all()
    print(f"Explicit snapshot reuse: {len(data):,} rows; {dates.min()} through {dates.max()}; mapping={version}; this is not a live refresh.",flush=True)
    return data.rename(columns=FIELD_MAPPINGS[version])


def retrieve_snapshot(folder, *, end_date_exclusive, start_date="2020-01-01"):
    """Explicit bounded download. Existing snapshots are never overwritten."""
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    path=folder/'crashes_2020_onward_snapshot.csv';meta=folder/'snapshot_metadata.json'
    if path.exists() or meta.exists():raise FileExistsError('Preserve the existing snapshot first or choose a new output directory.')
    start=pd.Timestamp(start_date);end=pd.Timestamp(end_date_exclusive)
    if start<pd.Timestamp('2020-01-01') or end<=start:raise ValueError('Require 2020-01-01 <= start < end')
    where=f"crash_date >= '{start.isoformat()}' AND crash_date < '{end.isoformat()}'"
    session=requests.Session()
    def query(params):
        # The project retry helper handles transient server/network errors.
        from requests.adapters import HTTPAdapter
        from urllib3.util.retry import Retry
        if not session.adapters.get('https://').max_retries.total:
            session.mount('https://',HTTPAdapter(max_retries=Retry(total=3,backoff_factor=1,status_forcelist=[429,500,502,503,504])))
        response=session.get(API,params=params,timeout=180);response.raise_for_status();return response.json()
    aggregate={'$select':'count(*) as n,count(distinct collision_id) as unique_ids,min(crash_date) as earliest,max(crash_date) as latest','$where':where}
    before=query(aggregate)[0];seen=set();last=None;pages=0
    partial=path.with_suffix('.csv.partial')
    import csv
    with partial.open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=FIELDS);writer.writeheader()
        while True:
            condition=where+(" AND collision_id > '"+last+"'" if last is not None else '')
            rows=query({'$select':','.join(FIELDS),'$where':condition,'$order':'collision_id ASC','$limit':50000})
            if not rows:break
            ids=[r['collision_id'] for r in rows]
            assert all(isinstance(i,str) and i for i in ids)
            assert ids==sorted(ids) and len(ids)==len(set(ids)) and not seen.intersection(ids)
            assert last is None or ids[0]>last
            assert all(start<=pd.Timestamp(r['crash_date'])<end for r in rows)
            # Quote-safe text cursor; current IDs contain hexadecimal characters.
            assert all(all(c in '0123456789abcdef' for c in i) for i in ids)
            seen.update(ids);last=ids[-1];pages+=1;writer.writerows(rows)
            print(f'Downloaded {len(seen):,} crashes',flush=True)
    after=query(aggregate)[0]
    assert before==after,'Source aggregates changed; partial download retained for review'
    assert len(seen)==int(after['n'])==int(after['unique_ids'])
    partial.rename(path)
    meta.write_text(json.dumps(dict(field_mapping_version='current_api_v1',api=API,where=where,start_date_inclusive=start.isoformat(),end_date_exclusive=end.isoformat(),retrieved_at_utc=pd.Timestamp.now(tz='UTC').isoformat(),downloaded_rows=len(seen),pre_download_count=int(before['n']),before=before,after=after,pages=pages,sha256=sha256(path),validation='Count, uniqueness, strict text ordering and bounds passed; matching pre/post aggregates do not guarantee transaction isolation.'),indent=2)+'\n')
    return path
