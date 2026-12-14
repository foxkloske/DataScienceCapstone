"""Coordinate-free baseline assignment of the saved 21-type 311 sample."""
from pathlib import Path
from collections import defaultdict
from functools import lru_cache
import hashlib
import json
import re
import pandas as pd
import geopandas as gpd
from ParkingProcessing import make_matcher, make_node_matcher, house_key
from CrashCountProcessing import normalize_name, BOROUGHS

FOLDER = Path(__file__).resolve().parent
SAMPLES = FOLDER / '311_samples/selected_21_complaint_types'
OUTPUT = SAMPLES / 'assignment_experiment'
# Coordinates, location geometry and ZIP are deliberately not loaded for matching.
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

    @lru_cache(maxsize=None)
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


def main():
    OUTPUT.mkdir(exist_ok=True)
    source = SAMPLES / 'all_samples.csv'
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    sample = pd.read_csv(source, dtype=str, keep_default_na=False, usecols=INPUT_FIELDS)
    assert len(sample)==15115 and sample.unique_key.is_unique
    aliases, roads = name_metadata()
    corridors = corridor_index(aliases)
    address, nodes = make_matcher(), make_node_matcher()
    requested = set(sample.loc[sample.address_type.eq('BLOCKFACE'),'street_name'].map(normalize_name)) - {''}
    blockface = blockface_matcher(aliases, roads, requested)
    results = []
    for row in sample.itertuples(index=False):
        raw_type = row.address_type.strip().upper()
        corridor_name = row.bridge_highway_name.strip()
        # No sample record simultaneously supplies corridor data and a supported
        # address type. Do not invent a priority for overlapping future records.
        assert not (corridor_name and raw_type in ['ADDRESS','INTERSECTION','BLOCKFACE'])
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
    audit.to_csv(OUTPUT/'assignment_audit.csv',index=False)
    summaries={}
    for name,columns in [('complaint_type',['complaint_type']),('address_type',['address_type']),
                         ('geographic_unit',['target_unit_type']),('baseline_rule',['baseline_rule']),
                         ('complaint_address_unit',['complaint_type','address_type','target_unit_type'])]:
        rows=[]
        for key,group in audit.groupby(columns,dropna=False,sort=False):
            keys=key if isinstance(key,tuple) else (key,)
            item=dict(zip(columns,keys));n=len(group);assigned=int(group.outcome.eq('assigned').sum());eligible=int(group.eligible.sum())
            item.update(observations=n,eligible=eligible,assigned=assigned,
                percent_of_observations=100*assigned/n,percent_of_eligible=100*assigned/eligible if eligible else None,
                no_matching_candidate=int(group.outcome.eq('no_matching_candidate').sum()),
                multiple_matching_candidates=int(group.outcome.eq('multiple_matching_candidates').sum()),
                insufficient_location_information=int(group.outcome.eq('insufficient_location_information').sum()))
            rows.append(item)
        report=pd.DataFrame(rows);assert report.observations.sum()==len(audit)
        assert (report[['assigned','no_matching_candidate','multiple_matching_candidates','insufficient_location_information']].sum(axis=1)==report.observations).all()
        report.to_csv(OUTPUT/f'summary_by_{name}.csv',index=False);summaries[name]=report
    audit.groupby(['complaint_type','address_type','baseline_rule','outcome','reason'],dropna=False).size().reset_index(name='observations').to_csv(OUTPUT/'reasons.csv',index=False)
    summary={'sample_observations':len(audit),'outcomes':audit.outcome.value_counts().to_dict(),
        'assigned_by_unit':audit.loc[audit.outcome.eq('assigned'),'assigned_unit_type'].value_counts().to_dict(),
        'assignment_rate_percent':100*audit.outcome.eq('assigned').mean(),
        'sample_sha256':before,'coordinates_used':False,'api_requests':0}
    assert hashlib.sha256(source.read_bytes()).hexdigest()==before
    (OUTPUT/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(json.dumps(summary,indent=2))
    for key in ['complaint_type','address_type','geographic_unit','baseline_rule']:
        print('\n'+key+'\n'+summaries[key].to_string(index=False))


if __name__=='__main__':
    main()
