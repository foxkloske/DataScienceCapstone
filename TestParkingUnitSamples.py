"""Assign saved parking samples experimentally; no API or production writes."""
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
import hashlib
import json
import geopandas as gpd
import pandas as pd
from ParkingProcessing import make_matcher, COUNTIES, COUNTY_ALIASES, STREET_TYPES
from CrashCountProcessing import normalize_name

FOLDER = Path(__file__).resolve().parent
SAMPLES = FOLDER / 'parking_samples/FY2027_pvqr-7yc4'
OUTPUT = SAMPLES / 'assignment_experiment'
SEGMENT_CODES = {45, 48, 49, 51}
NODE_CODES = {9, 50, 52}


def make_node_matcher():
    # Qualifying pairs remain individual connections: never pool all node names.
    pairs = pd.read_csv(FOLDER / 'geographic_framework/qualifying_roadway_pairs.csv',
                        usecols=['NODEID', 'SegmentIDA', 'SegmentIDB', 'StreetA', 'StreetB'],
                        dtype=str, keep_default_na=False).drop_duplicates()
    roads = gpd.read_file(FOLDER / 'geographic_framework_ramps_v2/geographic_framework.gpkg',
                         layer='retained_network', columns=['SegmentID', 'Street', 'SAFStreetName',
                         'SpecAddr', 'Join_ID', 'LBoro', 'RBoro'], read_geometry=False)
    alternatives = gpd.read_file(FOLDER / 'lion/lion.gdb', layer='altnames', read_geometry=False)
    aliases = defaultdict(set)
    for row in alternatives.itertuples():
        if pd.notna(row.Join_ID) and pd.notna(row.Street):
            aliases[str(row.Join_ID).strip()].add(normalize_name(row.Street))
    names_by_piece = defaultdict(set)
    boroughs_by_piece = defaultdict(set)
    for row in roads.itertuples():
        sid = str(row.SegmentID).strip()
        key = (sid, normalize_name(row.Street))
        if str(row.SpecAddr).strip() in ['', 'A', 'B', 'C']:
            names_by_piece[key].update(aliases.get(str(row.Join_ID).strip(), set()))
            if pd.notna(row.SAFStreetName):
                names_by_piece[key].add(normalize_name(row.SAFStreetName))
        for boro in [row.LBoro, row.RBoro]:
            if pd.notna(boro) and int(boro) in COUNTIES.values():
                boroughs_by_piece[sid].add(int(boro))

    sides = [defaultdict(set), defaultdict(set)]
    connections = []
    for row in pairs.itertuples():
        connection = len(connections)
        sid_a, sid_b = row.SegmentIDA.strip(), row.SegmentIDB.strip()
        connections.append((int(row.NODEID), boroughs_by_piece[sid_a] & boroughs_by_piece[sid_b]))
        for side, sid, raw in [(0, sid_a, row.StreetA), (1, sid_b, row.StreetB)]:
            name = normalize_name(raw)
            names = {name} | names_by_piece.get((sid, name), set())
            for accepted in names - {''}:
                sides[side][accepted].add(connection)
    suffixes = [defaultdict(set), defaultdict(set)]
    for side in [0, 1]:
        for name, ids in sides[side].items():
            words = name.split()
            if len(words) > 1 and words[-1] in STREET_TYPES:
                suffixes[side][' '.join(words[:-1])].update(ids)

    def connection_ids(first, second, omitted=False):
        ids = []
        for side in [0, 1]:
            first_ids = sides[side].get(first, set())
            second_ids = sides[1-side].get(second, set())
            if omitted:
                if first.split()[-1] not in STREET_TYPES:
                    first_ids = first_ids | suffixes[side].get(first, set())
                if second.split()[-1] not in STREET_TYPES:
                    second_ids = second_ids | suffixes[1-side].get(second, set())
            ids.append(first_ids & second_ids)
        return ids[0] | ids[1]

    @lru_cache(maxsize=None)
    def match(first_raw, second_raw, county_raw):
        if not first_raw or not second_raw:
            return '', 'unassigned', 'missing street name or intersecting street', '', 0
        first, second = normalize_name(first_raw), normalize_name(second_raw)
        if not first or not second:
            return '', 'unassigned', 'empty normalized street name', '', 0
        county = county_raw.strip().upper()
        county = COUNTY_ALIASES.get(county, county)
        if county and county not in COUNTIES:
            return '', 'unassigned', 'unrecognized county code', '', 0
        ids = connection_ids(first, second)
        method = 'exact_qualifying_pair'
        if not ids:
            ids = connection_ids(first, second, omitted=True)
            method = 'omitted_suffix_qualifying_pair'
        if not ids:
            return '', 'unassigned', 'no matching qualifying street pair', '', 0
        borough = COUNTIES.get(county)
        nodes = set()
        missing_borough = False
        for connection in ids:
            node, boroughs = connections[connection]
            if county and not boroughs:
                missing_borough = True
            if not county or borough in boroughs:
                nodes.add(node)
        candidates = ';'.join(map(str, sorted(nodes)))
        if len(nodes) == 1:
            return str(next(iter(nodes))), method, 'assigned', candidates, 1
        if len(nodes) > 1:
            return '', 'unassigned', 'multiple candidate NODEIDs', candidates, len(nodes)
        reason = ('pair borough evidence unavailable' if missing_borough else
                  'qualifying pair outside reported county')
        return '', 'unassigned', reason, '', 0
    return match


def main():
    OUTPUT.mkdir(exist_ok=True)
    address_match = make_matcher()
    node_match = make_node_matcher()
    reports, tables = [], []
    hashes = {}
    for code in sorted(SEGMENT_CODES | NODE_CODES):
        source = SAMPLES / f'code_{code}_sample.csv'
        hashes[source.name] = hashlib.sha256(source.read_bytes()).hexdigest()
        raw = pd.read_csv(source, dtype=str, keep_default_na=False)
        sample = raw.apply(lambda col: col.str.strip())
        unit = 'GenericID' if code in SEGMENT_CODES else 'NODEID'
        if unit == 'GenericID':
            eligible = sample.house_number.ne('') & sample.street_name.ne('')
            decisions = [address_match(r.house_number, r.street_name, r.violation_county)
                         for r in sample.itertuples()]
        else:
            # House number is intentionally ignored, including relative directions.
            eligible = sample.street_name.ne('') & sample.intersecting_street.ne('')
            decisions = [node_match(r.street_name, r.intersecting_street, r.violation_county)
                         for r in sample.itertuples()]
        audit = pd.concat([raw, pd.DataFrame(decisions, columns=[
            'assigned_unit_id', 'method', 'reason', 'candidate_ids', 'candidate_count'])], axis=1)
        audit['sample_row'] = range(1, len(audit)+1)
        audit['analysis_unit_type'] = unit
        audit['eligible'] = eligible
        audit['status'] = audit.assigned_unit_id.ne('').map({True: 'assigned', False: 'unassigned'})
        assigned = audit.status.eq('assigned')
        assert eligible[assigned].all() and audit.loc[assigned, 'candidate_count'].eq(1).all()
        summary = {'violation_code': code, 'unit': unit, 'sample_size': len(audit),
                   'eligible': int(eligible.sum()), 'assigned': int(assigned.sum()),
                   'percent_of_eligible': 100*assigned.sum()/eligible.sum() if eligible.any() else 0,
                   'percent_of_sample': 100*assigned.mean(), 'unassigned': int((~assigned).sum())}
        reports.append(summary)
        tables.append(audit)
        audit.to_csv(OUTPUT / f'code_{code}_assignments.csv', index=False)
        assert hashlib.sha256(source.read_bytes()).hexdigest() == hashes[source.name]
    combined = pd.concat(tables, ignore_index=True)
    combined.to_csv(OUTPUT / 'all_sample_assignments.csv', index=False)
    report = pd.DataFrame(reports)
    report.to_csv(OUTPUT / 'assignment_summary_by_code.csv', index=False)
    reasons = combined[combined.status.eq('unassigned')].groupby(['violation_code','reason']).size().reset_index(name='observations')
    reasons.to_csv(OUTPUT / 'unassigned_reasons_by_code.csv', index=False)
    (OUTPUT / 'sample_hashes.json').write_text(json.dumps(hashes, indent=2)+'\n')
    print(report.to_string(index=False))
    print('\nUNASSIGNED REASONS\n'+reasons.to_string(index=False))


if __name__ == '__main__':
    main()
