"""NYC 311 filtered retrieval and approved four-stage geographic assignment."""
from pathlib import Path
from collections import defaultdict
from functools import lru_cache
import hashlib
import json
import re
import argparse
import sqlite3
from datetime import datetime, timezone
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import numpy as np
import pandas as pd
import geopandas as gpd
from ParkingProcessing import make_matcher, make_node_matcher, house_key
from CrashCountProcessing import (normalize_name, BOROUGHS, load_processed_network,
    nearest_units, qualifying_pair_matches, address_street_name)

FOLDER = Path(__file__).resolve().parent
SAMPLES = FOLDER / '311_samples/selected_21_complaint_types'
OUTPUT = FOLDER / '311_counts/sample_validation'
# Baseline matching uses these fields; coordinates enter only stages 3 and 4.
INPUT_FIELDS = ['unique_key', 'complaint_type', 'descriptor', 'location_type', 'address_type',
                'incident_address', 'street_name', 'cross_street_1', 'cross_street_2',
                'intersection_street_1', 'intersection_street_2', 'borough', 'bridge_highway_name']
BOROUGH_TO_COUNTY = {1: 'NY', 2: 'BX', 3: 'K', 4: 'Q', 5: 'R'}


def accepted_names(row, aliases):
    names = {normalize_name(row.Street)}
    # Same verified alternative-name policy as existing parking/crash processing.
    if str(row.SpecAddr).strip() in ['', 'A', 'B', 'C']:
        names.update(aliases.get(str(row.Join_ID).strip(), set()))
        if pd.notna(row.SAFStreetName):
            names.add(normalize_name(row.SAFStreetName))
    return names - {''}


def name_metadata():
    alternatives = gpd.read_file(FOLDER / 'lion/lion.gdb', layer='altnames', read_geometry=False)
    aliases = defaultdict(set)
    for row in alternatives.itertuples():
        if pd.notna(row.Join_ID) and pd.notna(row.Street):
            aliases[str(row.Join_ID).strip()].add(normalize_name(row.Street))
    columns = ['SegmentID', 'GenericID', 'Street', 'SAFStreetName', 'SpecAddr', 'Join_ID',
               'LBoro', 'RBoro', 'NodeIDFrom', 'NodeIDTo', 'AnalysisUnitType']
    roads = gpd.read_file(FOLDER / 'geographic_framework_ramps_v2/geographic_framework.gpkg',
                         layer='retained_network', columns=columns, read_geometry=False)
    return aliases, roads


def corridor_index(aliases):
    lookup = pd.read_csv(FOLDER / 'corridors/corridor_lookup.csv', dtype=str)
    index = defaultdict(set)
    for row in lookup.itertuples():
        index[normalize_name(row.CorridorName)].add(row.CorridorID)
    # Original corridor rows supply accepted name metadata, never candidate shapes.
    rows = gpd.read_file(FOLDER / 'corridors/lion_corridor_segments.gpkg',
                        columns=['CorridorID','Street','SAFStreetName','SpecAddr','Join_ID'],
                        read_geometry=False)
    for row in rows.itertuples():
        for name in accepted_names(row, aliases):
            index[name].add(row.CorridorID)
    additions = json.loads((FOLDER / 'corridors/proposed_additional_corridor_names.json').read_text())
    for name, entry in additions['AdditionalCorridorNames'].items():
        index[name].add(entry['CorridorID'])
    current = pd.read_csv(FOLDER / 'geographic_framework_ramps_v2/corridor_lookup.csv', dtype=str)
    assert set(current.CorridorID) == set(lookup.CorridorID)
    assert all(ids <= set(current.CorridorID) for ids in index.values())
    return index


def blockface_matcher(aliases, roads, requested_names):
    # Restrict lookup construction to sample street names, without changing rules.
    candidates = defaultdict(set)
    names_by_piece = defaultdict(set)
    for row in roads.itertuples():
        names = accepted_names(row, aliases)
        sid = str(row.SegmentID).strip()
        names_by_piece[(sid, normalize_name(row.Street))].update(names)
        if row.AnalysisUnitType != 'GenericID':
            continue
        relevant = names & requested_names
        if not relevant:
            continue
        if pd.isna(row.NodeIDFrom) or pd.isna(row.NodeIDTo):
            continue
        boroughs = tuple(sorted({int(v) for v in [row.LBoro,row.RBoro] if pd.notna(v)}))
        piece = (int(row.GenericID), sid, int(row.NodeIDFrom), int(row.NodeIDTo), boroughs)
        for name in relevant:
            candidates[name].add(piece)
    segment_ids = {piece[1] for pieces in candidates.values() for piece in pieces}
    pairs = pd.read_csv(FOLDER / 'geographic_framework/qualifying_roadway_pairs.csv',
                        usecols=['NODEID','SegmentIDA','SegmentIDB','StreetA','StreetB'],
                        dtype=str, keep_default_na=False).drop_duplicates()
    # Keys identify a particular node, source segment, and that segment's accepted
    # name. Values are only names on the opposite side of its qualifying pairs.
    cross_names = defaultdict(set)
    for row in pairs.itertuples():
        a, b = row.SegmentIDA.strip(), row.SegmentIDB.strip()
        if a not in segment_ids and b not in segment_ids:
            continue
        name_a, name_b = normalize_name(row.StreetA), normalize_name(row.StreetB)
        side_a = {name_a} | names_by_piece.get((a, name_a), set())
        side_b = {name_b} | names_by_piece.get((b, name_b), set())
        for sid, this_side, other_side in [(a,side_a,side_b),(b,side_b,side_a)]:
            if sid in segment_ids:
                for name in this_side & requested_names:
                    cross_names[(int(row.NODEID),sid,name)].update(other_side - {''})

    @lru_cache(maxsize=100000)
    def match(street, first, second, borough):
        name, cross1, cross2 = map(normalize_name, [street,first,second])
        matches, evidence = set(), set()
        for gid,sid,start,end,boroughs in candidates.get(name, set()):
            if borough not in boroughs:
                continue
            at_start = cross_names.get((start,sid,name), set())
            at_end = cross_names.get((end,sid,name), set())
            if ((cross1 in at_start and cross2 in at_end) or
                    (cross2 in at_start and cross1 in at_end)):
                matches.add(str(gid));evidence.add((gid,sid,start,end))
        return matches, sorted(evidence)
    return match


def address_house(incident_address, street):
    # No separate house_number was sampled. Extract a leading token only from
    # the reported address; never infer it from ZIP, cross-streets or coordinates.
    if not incident_address or normalize_name(incident_address) == normalize_name(street):
        return ''
    parsed = re.fullmatch(r'(\d+(?:\s*-\s*\d+)?[A-Za-z]?(?:\s+\d+/\d+)?)\s+(.+)', incident_address)
    return parsed[1] if parsed else ''


APPROVED={
 'Belt Pkwy':'COR003','Queensboro/59th St Br':'COR016','Jackie Robinson/Interboro Pkwy':'COR029',
 'Van Wyck Expwy':'COR049','Henry Hudson Pkwy/Rt 9A':'COR025','Cross Bronx Expwy':'COR013',
 'Richmond Pkwy/Korean War Vets':'COR030','Hutchinson River Pkwy':'COR027','Whitestone Expwy':'COR053',
 'Kosciuszko Br - BQE':'COR031','Broadway Br - 220th St':'COR004','FDR Southbound':'COR018',
 'Hutchinson River Pkwy Br':'COR028','Mill Basin Br - Belt Pkwy':'COR037',
 'Alexander Hamilton/I-95 Cross Bronx Br':'COR001','Eastern Blvd Br - Edgewater Rd':'COR010'}

def build_context(requested_names):
    """Build all geographic/name lookups once and reuse them for every batch."""
    aliases, roads = name_metadata()
    corridors = corridor_index(aliases)
    address, nodes = make_matcher(), make_node_matcher()
    blockface = blockface_matcher(aliases, roads, requested_names)
    network=load_processed_network()  # Read existing data; no crash assignments or downloads.
    # Reuse already accepted, segment-scoped alternatives from the 311 baseline.
    # Reuse metadata already loaded for baseline lookups.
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
    nearest_candidates={}
    for unit,layer in [('GenericID','ordinary'),('NODEID','nodes')]:
        candidates=network[layer][[unit,'geometry']].copy().reset_index(drop=True)
        candidates.sindex  # Build once; reuse the same tree in every batch.
        nearest_candidates[unit]=candidates
    return dict(corridors=corridors, address=address, nodes=nodes, blockface=blockface,
                nearest_candidates=nearest_candidates,
                network=network, node_pairs=node_pairs, unit_boroughs=unit_boroughs,
                street_groups={str(int(g)): rows.geometry for g, rows in network['ordinary'].groupby('GenericID')},
                node_groups={str(int(g)): rows.geometry for g, rows in network['nodes'].groupby('NODEID')})


def baseline(sample, context):
    corridors=context['corridors'];address=context['address'];nodes=context['nodes'];blockface=context['blockface']
    results = []
    for row in sample.itertuples(index=False):
        raw_type = row.address_type.strip().upper()
        corridor_name = row.bridge_highway_name.strip()
        # No sample record simultaneously supplies corridor data and a supported
        # address type. Do not invent a priority for overlapping future records.
        conflicting = bool(corridor_name and raw_type in ['ADDRESS','INTERSECTION','BLOCKFACE'])
        route = ('CORRIDOR' if corridor_name else raw_type if raw_type in ['ADDRESS','INTERSECTION','BLOCKFACE'] else 'NO_APPLICABLE_RULE')
        unit = {'CORRIDOR':'CorridorID','INTERSECTION':'NODEID','ADDRESS':'GenericID','BLOCKFACE':'GenericID'}.get(route,'')
        borough_text = row.borough.strip().upper()
        boro = BOROUGHS.get(borough_text)
        county = BOROUGH_TO_COUNTY.get(boro,'')
        record = {'baseline_rule':route,'target_unit_type':unit,'eligible':False,
                  'assigned_unit_type':'','assigned_unit_id':'','candidate_count':0,'candidate_ids':'',
                  'outcome':'insufficient_location_information','reason':'no applicable baseline rule',
                  'parsed_house_number':'','method':'','blockface_evidence_json':'[]'}
        candidates = set()
        if conflicting:
            record.update(baseline_rule='CONFLICTING_LOCATION_TYPES', target_unit_type='',
                          reason='conflicting corridor and supported address type; no approved precedence')
            results.append(record)
            continue
        if route=='CORRIDOR':
            record['eligible']=True
            candidates = corridors.get(normalize_name(corridor_name),set())
            record['reason']='no accepted corridor name'
            record['method']='exact normalized accepted corridor name'
        elif route=='INTERSECTION':
            first,second=row.intersection_street_1.strip(),row.intersection_street_2.strip()
            if first and second:
                record['eligible']=True
                result=nodes(first,second,county)
                candidates=set(result[3].split(';')) if result[3] else set()
                record['reason']=result[2];record['method']=result[1]
            else:record['reason']='missing intersection_street_1 or intersection_street_2'
        elif route=='ADDRESS':
            street=row.street_name.strip();house=address_house(row.incident_address.strip(),street)
            record['parsed_house_number']=house
            if not street or not house:record['reason']='missing explicit house number or street name'
            elif house_key(house) is None:record['reason']='unsupported house-number format'
            elif boro is None:record['reason']='missing recognized borough for address'
            else:
                record['eligible']=True
                result=address(house,street,county)
                candidates=set(result[3].split(';')) if result[3] else set()
                record['reason']=result[2];record['method']=result[1]
        elif route=='BLOCKFACE':
            street,first,second=[v.strip() for v in [row.street_name,row.cross_street_1,row.cross_street_2]]
            if not street or not first or not second:record['reason']='missing blockface street or bounding cross-street'
            elif boro is None:record['reason']='missing recognized borough for blockface'
            else:
                record['eligible']=True
                candidates,evidence=blockface(street,first,second,boro)
                record['reason']='no retained piece with both qualifying endpoint cross-streets'
                record['blockface_evidence_json']=json.dumps(evidence)
                record['method']='exact normalized street and two bounding qualifying endpoint connections'
        record['candidate_count']=len(candidates)
        record['candidate_ids']=';'.join(sorted(candidates))
        if len(candidates)==1:
            record['assigned_unit_type']=unit;record['assigned_unit_id']=next(iter(candidates))
            record['outcome']='assigned';record['reason']='unique geographic unit'
        elif len(candidates)>1:
            record['outcome']='multiple_matching_candidates';record['reason']='multiple distinct '+unit+' candidates'
        elif record['eligible']:
            record['outcome']='no_matching_candidate'
        results.append(record)
    audit=pd.concat([sample,pd.DataFrame(results)],axis=1)
    assert audit.loc[audit.outcome.eq('assigned'),'candidate_count'].eq(1).all()
    return audit

def nearest_cached(points, candidates, unit_id):
    """Same nearest_units tie/unit logic, using a prebuilt candidate spatial tree."""
    if points.empty or candidates.empty:
        return pd.DataFrame(columns=['CrashRow',unit_id,'distance_m','nearest_unit_count'])
    joined=gpd.sjoin_nearest(points[['CrashRow','geometry']],candidates,
                            how='left',distance_col='distance_m')
    joined=joined.dropna(subset=[unit_id]).sort_values(['CrashRow','distance_m',unit_id])
    joined=joined.drop_duplicates(['CrashRow',unit_id])
    joined['nearest_unit_count']=joined.groupby('CrashRow')[unit_id].transform('nunique')
    return joined.drop_duplicates('CrashRow')[['CrashRow',unit_id,'distance_m','nearest_unit_count']]


def coordinate_extension(old, sample, context):
    revised=old.copy()
    extra=sample.set_index('unique_key').reindex(old.unique_key)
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
    assert set(APPROVED.values())<=set(context['network']['lookup'].CorridorID)
    overrides=~previous & old.target_unit_type.eq('CorridorID') & old.bridge_highway_name.isin(APPROVED)
    for i in old.index[overrides]:
        revised.at[i,'assigned_unit_type']='CorridorID'
        revised.at[i,'assigned_unit_id']=APPROVED[old.at[i,'bridge_highway_name']]
        revised.at[i,'candidate_ids']=revised.at[i,'assigned_unit_id']
        revised.at[i,'candidate_count']='1';revised.at[i,'outcome']='assigned'
        revised.at[i,'reason']='user-approved exact 311 corridor mapping'
        revised.at[i,'method']='approved 311-specific name override'
        revised.at[i,'extension_stage']='approved_corridor_mapping'
    # Remaining corridor records are deliberately excluded from coordinate recovery.
    targets=~revised.outcome.eq('assigned') & old.address_type.str.strip().eq('') & valid & ~old.target_unit_type.eq('CorridorID')
    points=gpd.GeoDataFrame({'CrashRow':old.index[targets]},
        geometry=gpd.points_from_xy(revised.loc[targets,'longitude'],revised.loc[targets,'latitude']),crs=4326).to_crs(32618)
    network=context['network'];node_pairs=context['node_pairs'];unit_boroughs=context['unit_boroughs']
    # Find nearest units BEFORE validating names. Exact cross-unit ties remain
    # unresolved, and a failed nearest candidate never triggers a farther search.
    if not targets.any():
        revised['distance_review_over_50m']=False
        revised['remaining_failure_reason']=revised.reason.where(revised.outcome.ne('assigned'),'')
        return revised
    nearest_streets=nearest_cached(points,context['nearest_candidates']['GenericID'],'GenericID').set_index('CrashRow')
    nearest_nodes=nearest_cached(points,context['nearest_candidates']['NODEID'],'NODEID').set_index('CrashRow')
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
    assert revised.loc[previous,old.columns].equals(old.loc[previous])
    revised['distance_review_over_50m']=revised.distance_m.gt(50)
    revised['remaining_failure_reason']=revised.reason.where(revised.outcome.ne('assigned'),'')
    revised.loc[targets & ~revised.outcome.eq('assigned'),'remaining_failure_reason']=revised.loc[targets & ~revised.outcome.eq('assigned'),'spatial_result']
    return revised

def disambiguate(old, context):
    result = old.copy()
    previous = old.outcome.eq('assigned')
    assert old.unique_key.is_unique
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
    street_groups=context['street_groups'];node_groups=context['node_groups']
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
    return result

def process(sample, context=None):
    """Apply the four approved stages to local observations; never fetch data."""
    required = INPUT_FIELDS + ['latitude', 'longitude']
    missing = set(required) - set(sample.columns)
    if missing:
        raise ValueError(f'Missing input columns: {sorted(missing)}')
    sample = sample.fillna('').astype(str).reset_index(drop=True)
    if not sample.unique_key.is_unique:
        raise ValueError('unique_key must identify each input observation once')
    if context is None:
        requested=set(sample.loc[sample.address_type.eq('BLOCKFACE'),'street_name'].map(normalize_name))-{''}
        context=build_context(requested)
    first = baseline(sample[INPUT_FIELDS].copy(), context).astype(str)
    third = coordinate_extension(first, sample, context)
    final = disambiguate(third, context)
    return final, {
        'baseline': int(first.outcome.eq('assigned').sum()),
        'approved_corridor_mappings': int(third.extension_stage.eq('approved_corridor_mapping').sum()),
        'coordinate_name_validation': int(third.spatial_result.eq('assigned').sum()),
        'existing_candidate_disambiguation': int(final.candidate_spatial_result.eq('assigned').sum())}


def sample_main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, default=SAMPLES/'all_samples.csv')
    parser.add_argument('--output', type=Path, default=OUTPUT)
    parser.add_argument('--validate-against', type=Path,
                        help='Optional historical audit for exact assignment validation')
    args = parser.parse_args()
    source_hash = hashlib.sha256(args.input.read_bytes()).hexdigest()
    sample = pd.read_csv(args.input, dtype=str, keep_default_na=False)
    audit, stages = process(sample)
    assigned = audit.outcome.eq('assigned')
    summary = {'observations': len(audit), 'assigned': int(assigned.sum()),
               'unassigned': int((~assigned).sum()),
               'assignment_rate_percent': 100*assigned.mean(), 'stage_assignments': stages,
               'assigned_by_unit': audit.loc[assigned,'assigned_unit_type'].value_counts().to_dict(),
               'source_sha256': source_hash, 'api_requests': 0}
    if args.validate_against:
        reference = pd.read_csv(args.validate_against, dtype=str, keep_default_na=False).set_index('unique_key')
        current = audit.set_index('unique_key')
        if set(reference.index) != set(current.index):
            raise AssertionError('Validation observation IDs differ')
        columns = ['outcome','assigned_unit_type','assigned_unit_id']
        differences = (current[columns].astype(str) != reference.loc[current.index,columns]).any(axis=1)
        if differences.any():
            raise AssertionError(f'{differences.sum()} assignment outcomes or IDs differ')
        summary['validation'] = {'exact_assignment_match': True, 'rows_compared': len(current),
                                 'reference': str(args.validate_against)}
    assert hashlib.sha256(args.input.read_bytes()).hexdigest() == source_hash
    args.output.mkdir(parents=True, exist_ok=True)
    audit.to_csv(args.output/'assignment_audit.csv', index=False)
    (args.output/'summary.json').write_text(json.dumps(summary, indent=2)+'\n')
    for label, fields in [('complaint_type',['complaint_type']), ('address_type',['address_type']),
                          ('geographic_unit',['assigned_unit_type'])]:
        report = audit.assign(success=assigned).groupby(fields,dropna=False).agg(
            observations=('unique_key','size'), assigned=('success','sum')).reset_index()
        report['assignment_rate_percent'] = 100*report.assigned/report.observations
        report.to_csv(args.output/f'summary_by_{label}.csv', index=False)
    audit.loc[~assigned].groupby('remaining_failure_reason').size().rename('observations').reset_index().to_csv(
        args.output/'unassigned_reasons.csv',index=False)
    print(json.dumps(summary, indent=2))




# Retrieval is independent of assignment. SQLite provides a unique-key cache,
# bounded memory, and atomic page/cursor commits so interrupted downloads resume.
COMPLAINT_TYPES = [
    'Street Condition','Street Light Condition','Traffic Signal Condition','Sidewalk Condition',
    'Snow or Ice','Curb Condition','Street Sign - Damaged','Highway Condition',
    'Street Sign - Missing','Street Sign - Dangling','Snow','Snow Removal','Bridge Condition',
    'Highway Sign - Damaged','DEP Street Condition','Highway Sign - Missing',
    'Highway Sign - Dangling','DEP Highway Condition','Tunnel Condition',
    'DEP Sidewalk Condition','DEP Bridge Condition']
DOWNLOAD_FIELDS = ['unique_key','created_date','complaint_type','descriptor','location_type',
    'address_type','incident_zip','incident_address','street_name','cross_street_1',
    'cross_street_2','intersection_street_1','intersection_street_2','borough',
    'bridge_highway_name','x_coordinate_state_plane','y_coordinate_state_plane',
    'latitude','longitude','location']
DEFAULT_CACHE = FOLDER/'311_cache/erm2-nwe9_2020_present.sqlite'
FULL_OUTPUT = FOLDER/'311_counts/2020_present'


def literal(value):
    return "'"+str(value).replace("'", "''")+"'"


def open_cache(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    connection=sqlite3.connect(path)
    connection.execute('CREATE TABLE IF NOT EXISTS observations (unique_key TEXT PRIMARY KEY, payload TEXT NOT NULL)')
    connection.execute('CREATE TABLE IF NOT EXISTS metadata (name TEXT PRIMARY KEY, value TEXT NOT NULL)')
    return connection


def read_metadata(connection):
    record=connection.execute("SELECT value FROM metadata WHERE name='download'").fetchone()
    return json.loads(record[0]) if record else None


def store_metadata(connection, metadata):
    connection.execute("INSERT OR REPLACE INTO metadata VALUES ('download', ?)", (json.dumps(metadata),))


def download_ranges(connection, metadata, where, page_size, workers, query, retry):
    """Parallel HTTP reads, one SQLite writer, atomic per-range checkpoints."""
    from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
    if 'ranges' not in metadata:
        cursor=metadata['cursor']
        cuts=[]
        if workers>1 and metadata['maximum_key']:
            first=query({'$select':'unique_key','$where':where,
                         '$order':'unique_key ASC','$limit':1}) if not cursor else []
            lower=cursor or (first[0]['unique_key'] if first else metadata['maximum_key'])
            # Lexical prefix boundaries partition text keys without numeric casts
            # or assumptions about fixed key lengths. Empty ranges are harmless.
            cuts=sorted(str(n) for n in range(10,100)
                        if lower<str(n)<metadata['maximum_key'])
        bounds=[cursor]+cuts+[None]
        metadata['ranges']=[dict(cursor=lower,upper=upper,inclusive=lower in cuts,complete=False)
                            for lower,upper in zip(bounds,bounds[1:])]
        with connection:store_metadata(connection,metadata)
    active=[i for i,r in enumerate(metadata['ranges']) if not r['complete']]
    clients={}
    for i in active:
        client=requests.Session()
        client.mount('https://',HTTPAdapter(max_retries=retry))
        clients[i]=client
    def fetch(i):
        part=metadata['ranges'][i]
        predicate=where+' AND unique_key <= '+literal(metadata['maximum_key'])
        if part['cursor']:predicate+=(' AND unique_key >= ' if part.get('inclusive',False) else ' AND unique_key > ')+literal(part['cursor'])
        if part['upper']:predicate+=' AND unique_key < '+literal(part['upper'])
        return query({'$select':','.join(DOWNLOAD_FIELDS),'$where':predicate,
                      '$order':'unique_key ASC','$limit':page_size},clients[i]) if metadata['maximum_key'] else []
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            pending={}
            waiting=iter(active)
            for i in list(active)[:workers]:
                next(waiting);pending[pool.submit(fetch,i)]=i
            while pending:
                done,_=wait(pending,return_when=FIRST_COMPLETED)
                for future in done:
                    i=pending.pop(future);part=metadata['ranges'][i];rows=future.result()
                    if rows:
                        keys=[str(row.get('unique_key','')) for row in rows]
                        if (not all(keys) or keys!=sorted(keys) or any(
                            (key<part['cursor'] if part.get('inclusive',False) else key<=part['cursor']) or key>metadata['maximum_key'] or
                            (part['upper'] is not None and key>=part['upper']) for key in keys)):
                            raise ValueError('Missing, out-of-order or out-of-bounds unique_key')
                        if any(row.get('complaint_type') not in COMPLAINT_TYPES or not row.get('created_date') for row in rows):
                            raise ValueError('API observation outside requested scope')
                        with connection:
                            before=connection.total_changes
                            connection.executemany('INSERT OR IGNORE INTO observations VALUES (?,?)',
                                ((str(row['unique_key']),json.dumps(row,separators=(',',':'))) for row in rows))
                            metadata['duplicate_keys']+=len(rows)-(connection.total_changes-before)
                            metadata['retrieved_rows']+=len(rows)
                            part['cursor']=keys[-1];part['inclusive']=False
                            store_metadata(connection,metadata)
                        print(f"Cached {metadata['retrieved_rows']:,}; range {i+1}/{len(metadata['ranges'])} cursor {part['cursor']}",flush=True)
                        pending[pool.submit(fetch,i)]=i
                    else:
                        part['complete']=True
                        with connection:store_metadata(connection,metadata)
                        next_i=next(waiting,None)
                        if next_i is not None:pending[pool.submit(fetch,next_i)]=next_i
    finally:
        for client in clients.values():client.close()


def retrieve(cache_path, start_date, end_date, page_size, workers=1):
    url='https://data.cityofnewyork.us/resource/erm2-nwe9.json'
    # Validate ISO timestamps before putting them into the server-side predicate.
    datetime.fromisoformat(start_date)
    if end_date:
        datetime.fromisoformat(end_date)
        if datetime.fromisoformat(end_date)<=datetime.fromisoformat(start_date):
            raise ValueError('end-date must be later than start-date')
    where='complaint_type in ('+','.join(map(literal,COMPLAINT_TYPES))+') AND created_date >= '+literal(start_date)
    if end_date:
        where+=' AND created_date < '+literal(end_date)
    session=requests.Session()
    retry=Retry(total=5, backoff_factor=2, status_forcelist=[429,500,502,503,504], allowed_methods=['GET'])
    session.mount('https://', HTTPAdapter(max_retries=retry))
    def query(parameters, client=None):
        response=(client or session).get(url,params=parameters,timeout=(30,180))
        response.raise_for_status()
        rows=response.json()
        if not isinstance(rows,list) or any(not isinstance(row,dict) for row in rows):
            raise ValueError('Expected a JSON list of observations')
        return rows
    with open_cache(cache_path) as connection:
        metadata=read_metadata(connection)
        if metadata and (metadata['where']!=where or metadata['fields']!=DOWNLOAD_FIELDS):
            raise ValueError('Cache scope differs: use a separate --cache for a different date range')
        if metadata and metadata['complete']:
            print('Complete cache exists; no API requests made.',flush=True)
            return
        if metadata is None:
            # The global key index is fast; filtered MAX/count aggregates and
            # rare-complaint descending scans are not. Bound the entire source
            # once, then page only the selected complaint/date subset.
            highest=query({'$select':'unique_key','$order':'unique_key DESC','$limit':1})
            metadata=dict(dataset_id='erm2-nwe9',where=where,fields=DOWNLOAD_FIELDS,
                maximum_key=highest[0]['unique_key'] if highest else '',cursor='',
                complete=False,retrieved_rows=0,duplicate_keys=0,
                started_utc=datetime.now(timezone.utc).isoformat())
            with connection:store_metadata(connection,metadata)
        print('Resuming filtered keyset retrieval.',flush=True)
        download_ranges(connection,metadata,where,page_size,workers,query,retry)
        actual=dict(connection.execute("SELECT json_extract(payload,'$.complaint_type'),count(*) FROM observations GROUP BY 1"))
        assert sum(actual.values())==metadata['retrieved_rows']-metadata['duplicate_keys']
        metadata['cached_by_complaint']=actual
        metadata['completion_validation']='All disjoint key ranges exhausted through source upper bound; unique rows equal retrieved rows minus duplicates'
        metadata['complete']=True
        metadata['completed_utc']=datetime.now(timezone.utc).isoformat()
        metadata['cached_unique_rows']=sum(actual.values())
        with connection:store_metadata(connection,metadata)
        (cache_path.with_suffix('.metadata.json')).write_text(json.dumps(metadata,indent=2)+'\n')
        print('Download validated:',metadata['cached_unique_rows'],'unique observations.',flush=True)
    session.close()


def cached_batches(path, batch_size):
    if not path.exists():
        raise FileNotFoundError(f'Cache missing: {path}; run download first')
    with sqlite3.connect(f'file:{path}?mode=ro',uri=True) as connection:
        metadata=read_metadata(connection)
        if not metadata or not metadata['complete']:
            raise ValueError('Cache is incomplete; finish downloading before assignment')
        cursor=connection.execute('SELECT payload FROM observations ORDER BY unique_key')
        while rows:=cursor.fetchmany(batch_size):
            frame=pd.DataFrame([json.loads(row[0]) for row in rows]).reindex(columns=DOWNLOAD_FIELDS).fillna('')
            # Nested location objects remain JSON text in audits, as in samples.
            frame['location']=frame.location.map(lambda v:json.dumps(v,sort_keys=True) if isinstance(v,dict) else v)
            yield frame.astype(str)


def process_cache(cache_path, output, batch_size):
    from collections import Counter
    # Lightweight scan to build blockface lookup only for names actually needed.
    requested=set()
    for frame in cached_batches(cache_path,batch_size):
        requested.update(frame.loc[frame.address_type.eq('BLOCKFACE'),'street_name'].map(normalize_name))
    context=build_context(requested-{''})
    output.mkdir(parents=True,exist_ok=True)
    counts=Counter();by_complaint=Counter();by_unit=Counter();reasons=Counter();stages=Counter();targets_by_unit=Counter()
    observations=0;assigned_count=0
    temporary=output/'assignment_audit.csv.partial'
    for number,frame in enumerate(cached_batches(cache_path,batch_size),1):
        audit,batch_stages=process(frame,context)
        # Retain all requested source fields, including created_date, in the audit.
        for field in DOWNLOAD_FIELDS:
            if field not in audit:audit[field]=frame[field].to_numpy()
        success=audit.outcome.eq('assigned')
        audit['assignment_distance_m']=audit.candidate_spatial_distance_m.where(
            audit.candidate_spatial_result.eq('assigned'),audit.distance_m)
        audit.to_csv(temporary,index=False,mode='w' if number==1 else 'a',header=number==1)
        stages.update(batch_stages);observations+=len(audit);assigned_count+=int(success.sum())
        targets_by_unit.update(audit.target_unit_type.value_counts().to_dict())
        by_complaint.update(audit.groupby(['complaint_type','outcome']).size().to_dict())
        by_unit.update(audit.loc[success].groupby(['complaint_type','assigned_unit_type']).size().to_dict())
        counts.update(audit.loc[success].groupby(['assigned_unit_type','assigned_unit_id','complaint_type']).size().to_dict())
        reasons.update(audit.loc[~success].groupby(['complaint_type','target_unit_type','remaining_failure_reason']).size().to_dict())
        print(f'Processed {observations:,}: {assigned_count:,} assigned ({100*assigned_count/observations:.2f}%)',flush=True)
    with sqlite3.connect(f'file:{cache_path}?mode=ro',uri=True) as connection:
        metadata=read_metadata(connection)
        assert observations==connection.execute('SELECT count(*) FROM observations').fetchone()[0]
    # Publish complete audit only after all batches finish successfully.
    if observations:
        temporary.replace(output/'assignment_audit.csv')
    else:
        pd.DataFrame(columns=INPUT_FIELDS+['outcome','assigned_unit_type','assigned_unit_id']).to_csv(output/'assignment_audit.csv',index=False)
    unit_ids={
        'GenericID':sorted(set(str(int(v)) for v in context['network']['ordinary'].GenericID)),
        'NODEID':sorted(set(str(int(v)) for v in context['network']['nodes'].NODEID)),
        'CorridorID':sorted(set(context['network']['lookup'].CorridorID))}
    for unit,ids in unit_ids.items():
        index=pd.MultiIndex.from_product([ids,COMPLAINT_TYPES],names=[unit,'complaint_type'])
        series=pd.Series({(gid,complaint):n for (kind,gid,complaint),n in counts.items() if kind==unit},dtype='int64')
        if len(series):series.index=pd.MultiIndex.from_tuples(series.index,names=index.names)
        table=series.reindex(index,fill_value=0).rename('observation_count').reset_index()
        assert table.observation_count.sum()==sum(n for (kind,gid,c),n in counts.items() if kind==unit)
        assert not table.duplicated([unit,'complaint_type']).any()
        table.to_csv(output/f'{unit.lower()}_311_counts.csv',index=False)
    unit_summary=[]
    for unit in unit_ids:
        n=sum(v for (c,u),v in by_unit.items() if u==unit)
        routed=targets_by_unit[unit]
        unit_summary.append(dict(geographic_unit=unit,assigned=n,targeted_observations=routed,
            percent_of_all_observations=100*n/observations if observations else 0,
            percent_assigned_among_targeted=100*n/routed if routed else 0))
    pd.DataFrame(unit_summary).to_csv(output/'summary_by_geographic_unit.csv',index=False)
    reports=[];unit_reports=[]
    for complaint in COMPLAINT_TYPES:
        total=sum(n for (c,o),n in by_complaint.items() if c==complaint)
        assigned=sum(by_unit[(complaint,unit)] for unit in unit_ids)
        reports.append(dict(complaint_type=complaint,observations=total,assigned=assigned,unassigned=total-assigned,
                            assignment_rate_percent=100*assigned/total if total else 0))
        for unit in unit_ids:
            n=by_unit[(complaint,unit)]
            unit_reports.append(dict(complaint_type=complaint,geographic_unit=unit,assigned=n,
                                     percent_of_complaint_observations=100*n/total if total else 0))
    pd.DataFrame(reports).to_csv(output/'summary_by_complaint_type.csv',index=False)
    pd.DataFrame(unit_reports).to_csv(output/'summary_by_complaint_and_unit.csv',index=False)
    pd.DataFrame([dict(complaint_type=c,target_unit_type=u,reason=r,observations=n)
        for (c,u,r),n in reasons.items()],columns=['complaint_type','target_unit_type','reason','observations']).to_csv(output/'unassigned_reasons.csv',index=False)
    assert sum(counts.values())==assigned_count and sum(reasons.values())==observations-assigned_count
    summary=dict(observations=observations,assigned=assigned_count,unassigned=observations-assigned_count,
        assignment_rate_percent=100*assigned_count/observations if observations else 0,
        assigned_by_unit={unit:sum(n for (c,u),n in by_unit.items() if u==unit) for unit in unit_ids},
        stage_assignments=dict(stages),geographic_unit_counts={u:len(ids) for u,ids in unit_ids.items()},
        source_cache=str(cache_path),cache_metadata=metadata,assignment_api_requests=0,
        completed_utc=datetime.now(timezone.utc).isoformat())
    (output/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(json.dumps({k:v for k,v in summary.items() if k!='cache_metadata'},indent=2),flush=True)


def main():
    # Preserve the original sample CLI; full processing is explicitly requested.
    import sys
    if len(sys.argv)<2 or sys.argv[1] not in ['download','assign','full']:
        return sample_main()
    parser=argparse.ArgumentParser(description='Cached full 311 retrieval and approved assignment')
    parser.add_argument('action',choices=['download','assign','full'])
    parser.add_argument('--cache',type=Path,default=DEFAULT_CACHE)
    parser.add_argument('--output',type=Path,default=FULL_OUTPUT)
    parser.add_argument('--start-date',default='2020-01-01T00:00:00')
    parser.add_argument('--end-date',default=None,help='Optional exclusive created_date bound')
    parser.add_argument('--page-size',type=int,default=50000)
    parser.add_argument('--workers',type=int,default=4,help='Concurrent download requests (1–4)')
    parser.add_argument('--batch-size',type=int,default=25000)
    args=parser.parse_args()
    if not 1<=args.page_size<=50000 or args.batch_size<1 or not 1<=args.workers<=4:
        parser.error('page-size must be 1–50000, workers 1–4, batch-size positive')
    if args.action in ['download','full']:
        retrieve(args.cache,args.start_date,args.end_date,args.page_size,args.workers)
    if args.action in ['assign','full']:
        process_cache(args.cache,args.output,args.batch_size)


if __name__=='__main__':
    main()
