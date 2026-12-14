"""Reusable parking assignments to independent streets and qualifying intersections."""
from pathlib import Path
from collections import defaultdict
from functools import lru_cache
from datetime import datetime, timezone
import argparse
import hashlib
import json
import re
import time
import sqlite3
import csv
import os
from concurrent.futures import ThreadPoolExecutor
import geopandas as gpd
import pandas as pd
import requests
from ParkingTest import DATASET_ID
from CrashCountProcessing import normalize_name

FOLDER = Path(__file__).resolve().parent
COUNTIES = {'NY': 1, 'BX': 2, 'K': 3, 'Q': 4, 'R': 5}
COUNTY_ALIASES = {'BRONX': 'BX', 'KINGS': 'K', 'QNS': 'Q'}
SEGMENT_CODES = [45, 46, 47, 48, 49, 51]
NODE_CODES = [9, 50, 52]
NEW_CODES = [9, 45, 48, 49, 50, 51, 52]
MAX_OFFSET_FEET = 10
FISCAL_DATASETS = {2020: 'p7t3-5i9s', 2021: 'kvfd-bves', 2022: '7mxj-7a6y',
                   2023: '869v-vr48', 2024: '8zf9-spf8', 2025: 'm5vz-tzqv',
                   2026: '9mwx-gamw', 2027: 'pvqr-7yc4'}
BATCH_SIZE = 50000
FIELDS = ['summons_number', 'violation_code', 'house_number', 'street_name',
          'intersecting_street', 'violation_location', 'violation_precinct',
          'violation_county', 'issuer_precinct']

STREET_TYPES = {'STREET', 'AVENUE', 'BOULEVARD', 'ROAD', 'DRIVE', 'LANE', 'PLACE',
                'COURT', 'TERRACE', 'PARKWAY', 'HIGHWAY', 'EXPRESSWAY', 'SQUARE',
                'CIRCLE', 'WAY', 'TURNPIKE', 'CONCOURSE'}


HISTORICAL_FIELDS = ['source_row_id', 'issue_date'] + FIELDS


def house_key(value):
    """Keep plain and hyphenated numbers distinct; do not strip a Queens hyphen."""
    text = str(value).strip()
    if not re.fullmatch(r'\d+(?:\s*-\s*\d+)?', text):
        return None
    parts = tuple(int(part.strip()) for part in text.split('-'))
    return parts if any(parts) else None


def range_check(house, low, high):
    """Return range inclusion and parity inclusion independently for diagnosis."""
    if low is None or high is None or len(house) != len(low) or len(low) != len(high):
        return False, False
    # Compare components rather than concatenating digits or using decimals.
    inside = min(low, high) <= house <= max(low, high)
    # The final number determines odd/even parity for both address formats.
    # If endpoint parity is inconsistent, do not assume a parity rule.
    parity = low[-1] % 2 == high[-1] % 2 == house[-1] % 2
    return inside, inside and parity


def load_address_index():
    # Load only existing independent roadway pieces; corridors are not candidates.
    columns = ['GenericID', 'SegmentID', 'Street', 'SAFStreetName', 'SpecAddr', 'Join_ID',
               'LBoro', 'RBoro', 'LLo_Hyphen', 'LHi_Hyphen', 'RLo_Hyphen', 'RHi_Hyphen']
    roads = gpd.read_file(FOLDER / 'geographic_framework_ramps_v2/geographic_framework.gpkg',
                          layer='independent_streets', columns=columns, read_geometry=False)
    alternatives = gpd.read_file(FOLDER / 'lion/lion.gdb', layer='altnames', read_geometry=False)
    aliases = defaultdict(set)
    for row in alternatives.itertuples():
        if pd.notna(row.Join_ID) and pd.notna(row.Street):
            aliases[str(row.Join_ID).strip()].add(normalize_name(row.Street))
    index = defaultdict(list)
    for row in roads.itertuples():
        names = {normalize_name(row.Street)}
        # Reuse the existing allowed SpecAddr policy for verified LION alternatives.
        # An alias only inherits the ranges of its associated roadway record.
        if str(row.SpecAddr).strip() in ['', 'A', 'B', 'C']:
            names.update(aliases.get(str(row.Join_ID).strip(), set()))
            if pd.notna(row.SAFStreetName):
                names.add(normalize_name(row.SAFStreetName))
        for side in ['L', 'R']:
            borough = getattr(row, side + 'Boro')
            if pd.isna(borough):
                continue
            piece = (int(row.GenericID), str(row.SegmentID), side, int(borough),
                     house_key(getattr(row, side + 'Lo_Hyphen')),
                     house_key(getattr(row, side + 'Hi_Hyphen')))
            for name in names - {''}:
                index[name].append(piece)
    return index


def api_get(session, url, parameters=None):
    """Retry temporary server/network errors; never treat an error as an empty page."""
    for attempt in range(3):
        try:
            response = session.get(url, params=parameters, timeout=120)
            response.raise_for_status()
            return response.json()
        except (requests.RequestException, ValueError):
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))


def load_observations(dataset, folder, codes=(46, 47)):
    """Reuse a complete cache. A new fiscal-year/dataset pair gets its own folder."""
    folder.mkdir(parents=True, exist_ok=True)
    where = 'violation_code in (' + ','.join(map(str, codes)) + ')'
    cache = folder / 'observations.csv'
    metadata_file = folder / 'snapshot_metadata.json'
    if cache.exists():
        metadata = json.loads(metadata_file.read_text())
        assert metadata['dataset_id'] == dataset and metadata['complete']
        assert metadata['filter'] == where, 'Cached code selection differs'
        assert hashlib.sha256(cache.read_bytes()).hexdigest() == metadata['sha256']
        data = pd.read_csv(cache, dtype=str, keep_default_na=False)
        assert len(data) == metadata['rows'] and data.source_row_id.is_unique
        print(f'Using cached observations: {len(data):,}', flush=True)
        return data
    api = f'https://data.cityofnewyork.us/resource/{dataset}.json'
    metadata_api = f'https://data.cityofnewyork.us/api/views/{dataset}.json'
    with requests.Session() as session:
        before = api_get(session, metadata_api)
        counts = api_get(session, api, {'$select': 'violation_code,count(*) as n',
                        '$where': where, '$group': 'violation_code'})
        expected = {row['violation_code']: int(row['n']) for row in counts}
        total = sum(expected.values())
        records = []
        # Stable source-row ordering preserves observations even if summons numbers
        # repeat. Check the dataset update marker again before accepting all pages.
        while len(records) < total:
            page = api_get(session, api, {
                '$select': ':id as source_row_id,' + ','.join(FIELDS),
                '$where': where, '$order': ':id ASC',
                '$limit': 50000, '$offset': len(records)})
            if not page:
                raise ValueError('Download ended before the expected number of rows')
            records.extend(page)
            print(f'Downloaded {len(records):,} / {total:,}', flush=True)
        after = api_get(session, metadata_api)
    assert before.get('rowsUpdatedAt') == after.get('rowsUpdatedAt'), 'Dataset changed during paging; cache not accepted'
    data = pd.DataFrame(records).reindex(columns=['source_row_id'] + FIELDS).fillna('')
    assert data.source_row_id.ne('').all() and data.source_row_id.is_unique
    assert data.violation_code.value_counts().to_dict() == expected
    # Write only a completed, validated snapshot; a partial file is never reused.
    temporary = folder / 'observations.download.csv'
    data.to_csv(temporary, index=False)
    metadata = {'dataset_id': dataset, 'dataset_title': before.get('name'),
                'retrieved_utc': datetime.now(timezone.utc).isoformat(),
                'rowsUpdatedAt': before.get('rowsUpdatedAt'), 'api': api,
                'filter': where, 'rows': len(data),
                'counts_by_code': expected, 'complete': True,
                'sha256': hashlib.sha256(temporary.read_bytes()).hexdigest(),
                'note': 'Live pagination is not transactional; stable row order, update marker, unique row IDs and counts checked.'}
    metadata_file.write_text(json.dumps(metadata, indent=2) + '\n')
    temporary.replace(cache)
    return data


def make_matcher():
    index = load_address_index()
    # Identical names/addresses recur. Deduplicate side records, then cache each
    # address/name/county decision rather than repeating the same range searches.
    index = {name: list(set(pieces)) for name, pieces in index.items()}
    suffix_index = defaultdict(list)
    for name, pieces in index.items():
        words = name.split()
        if len(words) > 1 and words[-1] in STREET_TYPES:
            suffix_index[' '.join(words[:-1])].extend(pieces)
    suffix_index = {name: list(set(pieces)) for name, pieces in suffix_index.items()}

    @lru_cache(maxsize=100000)
    def match(house_text, street_text, county_text):
        if not house_text or not street_text:
            return '', 'unassigned', 'missing house number or street name', '', 0
        house = house_key(house_text)
        county = county_text.strip().upper()
        county = COUNTY_ALIASES.get(county, county)
        borough = COUNTIES.get(county)
        if house is None:
            return '', 'unassigned', 'unsupported house-number format', '', 0
        if county and borough is None:
            return '', 'unassigned', 'unrecognized county code', '', 0
        name = normalize_name(street_text)
        named = index.get(name, [])
        method = 'exact_name'
        if not named:
            # Preserve the tested hierarchy: suffix recovery is for missing exact
            # names, never a way to override exact-name ambiguity/range/county failure.
            named = suffix_index.get(name, []) if name and name.split()[-1] not in STREET_TYPES else []
            method = 'omitted_suffix'
        if not named:
            return '', 'unassigned', 'no exact or omitted-suffix street name', '', 0
        constrained = [p for p in named if not county or p[3] == borough]
        if not constrained:
            return '', 'unassigned', 'street exists but not in reported county', '', 0
        matches = set()
        comparable = False
        inside_any = False
        for gid, sid, side, boro, low, high in constrained:
            if low is not None and high is not None and len(low) == len(high) == len(house):
                comparable = True
            inside, qualifies = range_check(house, low, high)
            inside_any |= inside
            if qualifies:
                matches.add(gid)
        ids = ';'.join(map(str, sorted(matches)))
        if len(matches) == 1:
            return str(next(iter(matches))), method, 'assigned', ids, 1
        if len(matches) > 1:
            return '', 'unassigned', 'multiple candidate GenericIDs', ids, len(matches)
        reason = ('range contains number but parity not established/matched' if inside_any else
                  'house number outside comparable address ranges' if comparable else
                  'missing or incompatible address-range formats')
        return '', 'unassigned', reason, '', 0
    return match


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

    @lru_cache(maxsize=100000)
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


ZERO_OFFSET = re.compile(r"^0\s*(?:FT|')\s*[NSEW]\s*/\s*O(?:F)?\s+", re.I)
STREET_SIDE = re.compile(r'^([NSEW])\s*/\s*S(?:\s+OF|\s*/\s*O(?:F)?)?\s+', re.I)
# These indicators remaining after the permitted removals mean the record still
# contains unsupported relative-location/split text. Do not try to interpret it.
RELATIVE_REMAINDER = re.compile(r"(?:\b\d+\s*(?:FT|')|(?:^|\s)'\s*[NSEW]/|\b[NSEW]\s*/\s*(?:O|OF)\b)", re.I)


OFFSET = re.compile(r"^(\d+(?:\.\d+)?)\s*(?:FT|')\s*([NSEW])\s*/\s*O(?:F)?\s+(.+)$", re.I)


def make_intersection_matcher():
    pair_match = make_node_matcher()

    @lru_cache(maxsize=100000)
    def match(street, cross, county):
        # Preserve every successful original street-pair assignment first.
        original = pair_match(street, cross, county)
        if original[0]:
            return original
        first = STREET_SIDE.sub('', street, count=1)
        second = ZERO_OFFSET.sub('', cross, count=1)
        changed = first != street or second != cross
        if changed and not RELATIVE_REMAINDER.search(first) and not RELATIVE_REMAINDER.search(second):
            result = pair_match(first, second, county)
            if result[0]:
                return (result[0], 'prefix_removal_then_' + result[1], *result[2:])
            original = result
        parsed = OFFSET.match(cross)
        if parsed and 0 < float(parsed[1]) <= MAX_OFFSET_FEET:
            first = STREET_SIDE.sub('', street, count=1)
            second = parsed[3].strip()
            if not RELATIVE_REMAINDER.search(first) and not RELATIVE_REMAINDER.search(second):
                result = pair_match(first, second, county)
                if result[0]:
                    return (result[0], 'positive_offset_then_' + result[1], *result[2:])
                original = result
        return original
    return match


def verify_adopted_samples(address, intersection):
    """Optional local comparisons; saved assignments never supply production matches."""
    reports = {}
    parking_sample = FOLDER / 'parking_address_experiment/suffix_assignment_results.csv'
    if parking_sample.exists():
        data = pd.read_csv(parking_sample, dtype=str, keep_default_na=False)
        actual = [address(r.house_number, r.street_name, r.violation_county)[0] for r in data.itertuples()]
        assert actual == data.assigned_genericid.tolist()
        reports['double_parking_sample_rows_identical'] = len(data)
    base = FOLDER / 'parking_samples/FY2027_pvqr-7yc4/assignment_experiment'
    zero = base / 'prefix_normalization_experiment/assignment_results.csv'
    positives = base / 'positive_offset_experiment/evaluated_positive_offsets.csv'
    if zero.exists() and positives.exists():
        expected = pd.read_csv(zero, dtype=str, keep_default_na=False)
        positive = pd.read_csv(positives, dtype=str, keep_default_na=False)
        added = positive[positive.assigned_nodeid.ne('') & positive.distance_feet.astype(float).le(MAX_OFFSET_FEET)]
        for row in added.itertuples():
            expected.at[int(row.baseline_row), 'assigned_unit_id'] = row.assigned_nodeid
        actual = []
        for row in expected.itertuples():
            result = (address(row.house_number, row.street_name, row.violation_county)
                      if int(row.violation_code) in SEGMENT_CODES else
                      intersection(row.street_name, row.intersecting_street, row.violation_county))
            actual.append(result[0])
        assert actual == expected.assigned_unit_id.tolist(), 'Adopted sample outcomes changed'
        reports['seven_code_sample_rows_identical_at_10ft'] = len(expected)
        reports['seven_code_sample_assignments'] = sum(bool(v) for v in actual)
    print('Sample comparisons: ' + json.dumps(reports), flush=True)
    return reports


# Historical orchestration stays in this module; matchers above remain unchanged.
def write_json(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, indent=2) + '\n')
    temporary.replace(path)


def year_folder(year):
    return FOLDER / 'parking_counts' / f'FY{year}_{FISCAL_DATASETS[year]}'


def date_filter(year):
    return (f"violation_code in (9,45,46,47,48,49,50,51,52) AND "
            f"issue_date >= '{year-1}-07-01T00:00:00' AND issue_date < '{year}-07-01T00:00:00'")


def source_audits(years=None):
    path = FOLDER / 'parking_counts/fiscal_year_source_audit.json'
    saved = json.loads(path.read_text()) if path.exists() else {}
    with requests.Session() as session:
        for year in (list(FISCAL_DATASETS) if years is None else years):
            dataset = FISCAL_DATASETS[year]
            if str(year) in saved and isinstance(saved[str(year)].get('audit'), list):
                continue
            metadata = api_get(session, f'https://data.cityofnewyork.us/api/views/{dataset}.json')
            columns = {c['fieldName']: c['dataTypeName'] for c in metadata['columns']}
            assert set(FIELDS + ['issue_date']) <= set(columns), f'Missing required fields in FY{year}'
            # Date-filtered aggregates avoid an expensive CASE/GROUP BY scan on
            # older Socrata backends. These return only counts, never observations.
            periods = {'before':f"issue_date < '{year-1}-07-01T00:00:00'",
                       'within':f"issue_date >= '{year-1}-07-01T00:00:00' AND issue_date < '{year}-07-01T00:00:00'",
                       'after':f"issue_date >= '{year}-07-01T00:00:00'", 'missing':'issue_date is null'}
            def count_period(item):
                period, condition = item
                with requests.Session() as query_session:
                    values = api_get(query_session, f'https://data.cityofnewyork.us/resource/{dataset}.json', {
                        '$select':'violation_code,count(*) as n',
                        '$where':'violation_code in (9,45,46,47,48,49,50,51,52) AND ('+condition+')',
                        '$group':'violation_code'})
                return [dict(row,period=period) for row in values]
            with ThreadPoolExecutor(max_workers=3) as pool:
                audit = [row for group in pool.map(count_period,periods.items()) for row in group]
            saved[str(year)] = {'dataset_id':dataset,'title':metadata['name'],
                'rowsUpdatedAt':metadata.get('rowsUpdatedAt'),'columns':columns,'audit':audit}
            write_json(path, saved)
            print(f'FY{year} boundary audit: {audit}', flush=True)
    rows = []
    for year, item in saved.items():
        for row in item['audit']:
            rows.append({'fiscal_year':int(year),'violation_code':row['violation_code'],
                         'period':row['period'],'observations':int(row['n'])})
    pd.DataFrame(rows).to_csv(FOLDER/'parking_counts/fiscal_year_boundary_audit.csv',index=False)
    return saved


def download_historical(year, audit, folder=None):
    """Append a bounded page, then commit its byte-offset checkpoint atomically."""
    folder = year_folder(year) if folder is None else Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    cache, metadata_path = folder/'observations.csv', folder/'snapshot_metadata.json'
    if cache.exists():
        metadata = json.loads(metadata_path.read_text())
        assert metadata['filter'] == date_filter(year) and metadata['complete']
        assert hashlib.sha256(cache.read_bytes()).hexdigest() == metadata['sha256']
        return cache, metadata
    dataset = FISCAL_DATASETS[year]
    expected = {r['violation_code']:int(r['n']) for r in audit['audit'] if r['period']=='within'}
    total = sum(expected.values())
    part, checkpoint = folder/'observations.partial.csv', folder/'download_checkpoint.json'
    state = json.loads(checkpoint.read_text()) if checkpoint.exists() else {'rows':0,'bytes':0}
    # Discard only an uncommitted tail after an interrupted append.
    if part.exists():
        with part.open('r+b') as stream:
            stream.truncate(state['bytes'])
    with requests.Session() as session:
        info = api_get(session, f'https://data.cityofnewyork.us/api/views/{dataset}.json')
        assert info.get('rowsUpdatedAt') == audit['rowsUpdatedAt'], f'FY{year} changed since its count audit'
        # Keyset continuation avoids the increasingly expensive OFFSET scans on
        # older datasets. A one-time local scan recovers the cursor for an older
        # offset checkpoint, without redownloading its committed observations.
        if state['rows'] and 'last_id' not in state:
            for existing in pd.read_csv(part,dtype=str,keep_default_na=False,chunksize=BATCH_SIZE):
                state['last_id'] = existing.source_row_id.iloc[-1]
            write_json(checkpoint,state)
        while state['rows'] < total:
            where = date_filter(year)
            if state.get('last_id'):
                cursor = state['last_id'].replace("'", "''")
                where += f" AND :id > '{cursor}'"
            records = api_get(session,f'https://data.cityofnewyork.us/resource/{dataset}.json',{
                '$select':':id as source_row_id,issue_date,'+','.join(FIELDS),
                '$where':where,'$order':':id ASC','$limit':BATCH_SIZE})
            assert records, 'API returned an incomplete keyset sequence'
            page=pd.DataFrame(records).reindex(columns=HISTORICAL_FIELDS).fillna('')
            page.to_csv(part,mode='a',header=state['rows']==0,index=False)
            state={'rows':state['rows']+len(page),'bytes':part.stat().st_size,
                   'last_id':str(page.source_row_id.iloc[-1])}
            write_json(checkpoint,state)
            print(f'FY{year} download {state["rows"]:,}/{total:,}',flush=True)
        after = api_get(session,f'https://data.cityofnewyork.us/api/views/{dataset}.json')
    assert after.get('rowsUpdatedAt') == info.get('rowsUpdatedAt'), 'Source changed during download'
    if not total:
        pd.DataFrame(columns=HISTORICAL_FIELDS).to_csv(part,index=False)
    # One local pass checks row identities, population, and fiscal dates.
    seen, codes = set(), defaultdict(int)
    for chunk in pd.read_csv(part,dtype=str,keep_default_na=False,chunksize=BATCH_SIZE):
        assert chunk.source_row_id.ne('').all() and chunk.source_row_id.is_unique
        ids=set(chunk.source_row_id); assert not seen & ids; seen.update(ids)
        dates=pd.to_datetime(chunk.issue_date,format='ISO8601',errors='raise')
        assert dates.ge(pd.Timestamp(year-1,7,1)).all() and dates.lt(pd.Timestamp(year,7,1)).all()
        for code,n in chunk.violation_code.value_counts().items(): codes[code]+=int(n)
    assert dict(codes)==expected and len(seen)==total
    metadata={'fiscal_year':year,'dataset_id':dataset,'complete':True,'filter':date_filter(year),
        'rows':total,'counts_by_code':expected,'rowsUpdatedAt':info.get('rowsUpdatedAt'),
        'retrieved_utc':datetime.now(timezone.utc).isoformat(),
        'sha256':hashlib.sha256(part.read_bytes()).hexdigest(),
        'validation':'Unique source IDs, counts by code, fiscal bounds and unchanged source update marker.',
        'limitation':'API pagination is not transactional.'}
    write_json(metadata_path,metadata);part.replace(cache)
    return cache, metadata


def registry_connection(path=None):
    db=sqlite3.connect(FOLDER/'parking_counts/summons_registry.sqlite' if path is None else path)
    db.execute('''CREATE TABLE IF NOT EXISTS records (
        year INTEGER, source_row_id TEXT, summons TEXT, signature TEXT, issue_date TEXT,
        code TEXT, unit TEXT, assigned_id TEXT DEFAULT '', status TEXT DEFAULT '',
        PRIMARY KEY(year,source_row_id))''')
    db.execute('CREATE INDEX IF NOT EXISTS summons_index ON records(summons)')
    db.execute('CREATE TABLE IF NOT EXISTS checkpoints (year INTEGER PRIMARY KEY, cache_hash TEXT, complete INTEGER)')
    return db


def register_cache(year, paths, db):
    """Keep a disk-backed identity ledger; no full multiyear observations in RAM."""
    digest=hashlib.sha256(''.join(hashlib.sha256(p.read_bytes()).hexdigest() for p in paths).encode()).hexdigest()
    old=db.execute('SELECT cache_hash,complete FROM checkpoints WHERE year=?',(year,)).fetchone()
    if old and old==(digest,1): return
    db.execute('DELETE FROM records WHERE year=?',(year,));db.commit()
    for path in paths:
        for chunk in pd.read_csv(path,dtype=str,keep_default_na=False,chunksize=BATCH_SIZE):
            rows=[]
            for record in chunk.to_dict('records'):
                summons=record.get('summons_number','').strip()
                # Compare the selected raw location/code fields after whitespace trim.
                payload=[record.get(k,'').strip() for k in FIELDS if k!='summons_number']
                signature=hashlib.sha256(json.dumps(payload,separators=(',',':')).encode()).hexdigest()
                date=record.get('issue_date','').strip()
                if date: date=pd.Timestamp(date).isoformat()
                code=record['violation_code'].strip()
                rows.append((year,record['source_row_id'],summons,signature,date,code,
                             'GenericID' if int(code) in SEGMENT_CODES else 'NODEID'))
            db.executemany('INSERT INTO records(year,source_row_id,summons,signature,issue_date,code,unit) VALUES(?,?,?,?,?,?,?)',rows)
            db.commit()
    db.execute('INSERT OR REPLACE INTO checkpoints VALUES(?,?,1)',(year,digest));db.commit()


def annual_duplicate_decisions(year,db,folder=None):
    """Exact copies can collapse; conflicting raw records are never assigned a winner."""
    decisions={}
    duplicates=db.execute("SELECT summons,count(*),count(distinct signature),count(distinct issue_date) FROM records WHERE year=? AND summons not in ('','0') GROUP BY summons HAVING count(*)>1",(year,)).fetchall()
    reports=[]
    for summons,n,signatures,dates in duplicates:
        ids=[r[0] for r in db.execute('SELECT source_row_id FROM records WHERE year=? AND summons=? ORDER BY source_row_id',(year,summons))]
        conflict=signatures>1 or dates>1
        for i,sid in enumerate(ids):
            if conflict: decisions[sid]='conflicting duplicate summons'
            elif i: decisions[sid]='identical duplicate summons excluded'
        reports.append({'summons_number':summons,'rows':n,'conflict':conflict,'excluded_assignment_rows':n if conflict else n-1})
    pd.DataFrame(reports,columns=['summons_number','rows','conflict','excluded_assignment_rows']).to_csv((year_folder(year) if folder is None else Path(folder))/'within_year_duplicate_summons.csv',index=False)
    return decisions


def unit_populations():
    roads=gpd.read_file(FOLDER/'geographic_framework_ramps_v2/geographic_framework.gpkg',layer='independent_streets',columns=['GenericID'],read_geometry=False)
    nodes=gpd.read_file(FOLDER/'geographic_framework/intersections.gpkg',layer='physical_intersections',columns=['NODEID'],read_geometry=False)
    return sorted(set(roads.GenericID.astype(int))),sorted(set(nodes.NODEID.astype(int)))


def annual_process(year,cache,metadata,address,intersection,populations,db,folder=None):
    folder=year_folder(year) if folder is None else Path(folder)
    marker=folder/'processing_checkpoint.json'
    state=json.loads(marker.read_text()) if marker.exists() else {'completed_batches':0,'processing_seconds':0}
    completed=folder/'annual_completion.json'
    if completed.exists():
        done=json.loads(completed.read_text());assert done['cache_sha256']==metadata['sha256']
        # Rehydrate a lost/rebuilt identity ledger from saved audits only when needed.
        if db.execute("SELECT count(*) FROM records WHERE year=? AND status=''",(year,)).fetchone()[0]:
            for chunk in pd.read_csv(folder/'parking_assignment_audit.csv',dtype=str,keep_default_na=False,chunksize=BATCH_SIZE):
                db.executemany('UPDATE records SET assigned_id=?,status=? WHERE year=? AND source_row_id=?',
                    [(r.assigned_genericid or r.assigned_nodeid,r.status,year,r.source_row_id) for r in chunk.itertuples()])
                db.commit()
        print(f'FY{year} completed results reused',flush=True);return done
    started=time.monotonic(); duplicates=annual_duplicate_decisions(year,db,folder)
    batches=folder/'assignment_batches';batches.mkdir(exist_ok=True)
    for batch_no,chunk in enumerate(pd.read_csv(cache,dtype=str,keep_default_na=False,chunksize=BATCH_SIZE)):
        if batch_no < state['completed_batches']:continue
        clean=chunk.apply(lambda c:c.str.strip());rows=[]
        for row in clean.itertuples():
            segment=int(row.violation_code) in SEGMENT_CODES
            if row.source_row_id in duplicates:
                result=('', 'unassigned',duplicates[row.source_row_id],'',0)
            elif not row.summons_number or row.summons_number=='0':
                result=('', 'unassigned','missing usable summons number','',0)
            else:
                result=address(row.house_number,row.street_name,row.violation_county) if segment else intersection(row.street_name,row.intersecting_street,row.violation_county)
            rows.append({'assigned_genericid':result[0] if segment else '',
                'assigned_nodeid':'' if segment else result[0], 'analysis_unit_type':'GenericID' if segment else 'NODEID',
                'method':result[1],'reason':result[2], 'candidate_genericids':result[3] if segment else '',
                'candidate_nodeids':'' if segment else result[3], 'candidate_count':result[4],
                'status':'assigned' if result[0] else 'unassigned'})
        result=pd.concat([clean.reset_index(drop=True),pd.DataFrame(rows)],axis=1)
        path=batches/f'{batch_no:05d}.csv';temporary=path.with_suffix('.tmp')
        result.to_csv(temporary,index=False);temporary.replace(path)
        state['completed_batches']=batch_no+1
        state['processing_seconds']+=time.monotonic()-started;started=time.monotonic()
        write_json(marker,state)
        print(f'FY{year} assigned batch {batch_no+1}',flush=True)
    return finalize_annual(year,metadata,populations,db,state['processing_seconds'],folder)


def finalize_annual(year,metadata,populations,db,seconds,folder=None):
    folder=year_folder(year) if folder is None else Path(folder)
    files=sorted((folder/'assignment_batches').glob('*.csv'))
    audit_path=folder/'parking_assignment_audit.csv';unassigned_path=folder/'unassigned_violations.csv'
    totals=defaultdict(int);methods=defaultdict(int);reasons=defaultdict(int);unit_counts=defaultdict(int)
    retrieved=0
    for n,path in enumerate(files):
        chunk=pd.read_csv(path,dtype=str,keep_default_na=False)
        chunk.to_csv(audit_path,mode='w' if n==0 else 'a',header=n==0,index=False)
        chunk[chunk.status.eq('unassigned')].to_csv(unassigned_path,mode='w' if n==0 else 'a',header=n==0,index=False)
        updates=[]
        for row in chunk.itertuples():
            code=int(row.violation_code);totals[(code,'total')]+=1;methods[(code,row.method)]+=1
            assigned=row.assigned_genericid or row.assigned_nodeid
            if assigned:totals[(code,'assigned')]+=1;unit_counts[(code,int(assigned))]+=1
            else:reasons[(code,row.reason)]+=1
            updates.append((assigned,row.status,year,row.source_row_id))
        db.executemany('UPDATE records SET assigned_id=?,status=? WHERE year=? AND source_row_id=?',updates);db.commit()
        retrieved+=len(chunk)
    assert retrieved==metadata['rows']
    summaries=[]
    for code in sorted(SEGMENT_CODES+NODE_CODES):
        total,assigned=totals[(code,'total')],totals[(code,'assigned')]
        summaries.append({'violation_code':code,'unit':'GenericID' if code in SEGMENT_CODES else 'NODEID',
                         'total':total,'assigned':assigned,'unassigned':total-assigned,
                         'assignment_rate_percent':100*assigned/total if total else 0})
    coverage=[]
    for unit,ids,codes,name in [('GenericID',populations[0],SEGMENT_CODES,'genericid_parking_counts.csv'),('NODEID',populations[1],NODE_CODES,'nodeid_parking_counts.csv')]:
        counts=pd.DataFrame({unit:ids})
        for code in codes:
            lookup={gid:n for (c,gid),n in unit_counts.items() if c==code}
            assert set(lookup)<=set(ids)
            counts[f'code_{code}_count']=counts[unit].map(lookup).fillna(0).astype(int)
            assert counts[f'code_{code}_count'].sum()==totals[(code,'assigned')]
            covered=int(counts[f'code_{code}_count'].gt(0).sum())
            coverage.append({'violation_code':code,'unit':unit,'total_units':len(ids),'units_with_violations':covered,'percent_with_violations':100*covered/len(ids)})
        counts['total_selected_violations']=counts[[f'code_{c}_count' for c in codes]].sum(axis=1)
        counts.to_csv(folder/name,index=False)
    pd.DataFrame(summaries).to_csv(folder/'assignment_summary_by_code.csv',index=False)
    pd.DataFrame([{'violation_code':c,'reason':r,'observations':n} for (c,r),n in sorted(reasons.items())]).to_csv(folder/'unassigned_reasons_by_code.csv',index=False)
    pd.DataFrame([{'violation_code':c,'method':m,'observations':n} for (c,m),n in sorted(methods.items())]).to_csv(folder/'assignment_methods_by_code.csv',index=False)
    pd.DataFrame(coverage).to_csv(folder/'geographic_coverage_by_code.csv',index=False)
    assigned=sum(r['assigned'] for r in summaries)
    summary={'fiscal_year':year,'dataset_id':FISCAL_DATASETS[year],'total':retrieved,'assigned':assigned,
             'unassigned':retrieved-assigned,'assignment_rate_percent':100*assigned/retrieved if retrieved else 0,
             'by_code':summaries,'processing_seconds':seconds,
             'note':'Annual totals describe retrieved raw records; identical duplicate copies excluded from assignments; conflicts unassigned. Combined totals count summons once.'}
    write_json(folder/'summary.json',summary)
    done={'cache_sha256':metadata['sha256'],'processing_seconds':seconds,'rows':retrieved,'assigned':assigned}
    write_json(folder/'annual_completion.json',done)
    print(f'FY{year}: {assigned:,}/{retrieved:,} assigned ({summary["assignment_rate_percent"]:.2f}%)',flush=True)
    return done
def duplicate_adjustments(db):
    """Persist small corrections so routine combined rebuilds read annual counts only."""
    folder=FOLDER/'parking_counts/combined';folder.mkdir(exist_ok=True)
    corrections=defaultdict(int);reports=[];conflict_records=[]
    groups=db.execute("SELECT summons,count(*),count(distinct signature),count(distinct nullif(issue_date,'')) FROM records WHERE summons not in ('','0') GROUP BY summons HAVING count(*)>1").fetchall()
    for summons,n,signatures,dates in groups:
        rows=db.execute('SELECT year,source_row_id,issue_date,signature,code,unit,assigned_id,status FROM records WHERE summons=? ORDER BY year,source_row_id',(summons,)).fetchall()
        conflict=signatures>1 or dates>1
        excluded=rows if conflict else rows[1:]
        for year,sid,date,signature,code,unit,assigned,status in excluded:
            if assigned:corrections[(unit,int(assigned),int(code))]+=1
        reports.append({'summons_number':summons,'rows':n,'years':';'.join(map(str,sorted({r[0] for r in rows}))),
                        'conflict':conflict,'duplicate_extra_rows':n-1,
                        'unknown_issue_date_present':any(not r[2] for r in rows),
                        'decision':'all conflicting contributions withheld' if conflict else 'one identical observation retained'})
        if conflict:
            for row in rows:
                conflict_records.append(dict(zip(['fiscal_year','source_row_id','issue_date','signature','violation_code','unit','assigned_id','annual_status'],row),summons_number=summons))
    pd.DataFrame(reports,columns=['summons_number','rows','years','conflict','duplicate_extra_rows','unknown_issue_date_present','decision']).to_csv(folder/'duplicate_summons_report.csv',index=False)
    pd.DataFrame(conflict_records,columns=['summons_number','fiscal_year','source_row_id','issue_date','signature','violation_code','unit','assigned_id','annual_status']).to_csv(folder/'conflicting_duplicate_records.csv',index=False)
    pd.DataFrame([{'unit':unit,'geographic_id':gid,'violation_code':code,'remove_count':n} for (unit,gid,code),n in corrections.items()],columns=['unit','geographic_id','violation_code','remove_count']).to_csv(folder/'duplicate_count_adjustments.csv',index=False)
    unique=db.execute("SELECT count(distinct summons) FROM records WHERE summons not in ('','0')").fetchone()[0]
    missing=db.execute("SELECT count(*) FROM records WHERE summons in ('','0')").fetchone()[0]
    count_hashes = {}
    for year in FISCAL_DATASETS:
        for name in ['genericid_parking_counts.csv','nodeid_parking_counts.csv','assignment_summary_by_code.csv']:
            path = year_folder(year)/name
            count_hashes[str(path.relative_to(FOLDER))] = hashlib.sha256(path.read_bytes()).hexdigest()
    write_json(folder/'annual_count_hashes.json',count_hashes)
    identity={'retrieved_raw_records':db.execute('SELECT count(*) FROM records').fetchone()[0],
              'unique_summons':unique,'records_without_usable_summons':missing,
              'combined_observations':unique+missing,'duplicate_summons_groups':len(groups),
              'duplicate_extra_records':sum(r['duplicate_extra_rows'] for r in reports),
              'conflicting_summons_groups':sum(r['conflict'] for r in reports),
              'rule':'Identical selected records collapse to one; conflicting summons contribute no assigned counts and one unresolved summons. Earliest year/source ID is retained only for identical copies.',
              'fiscal_year_filtering':'All FY2020–FY2027 snapshots include issue dates and enforce July-to-July boundaries.'}
    write_json(folder/'deduplication_summary.json',identity)
    return identity


def rebuild_combined():
    """Use saved annual count tables and duplicate corrections, not observation audits."""
    folder=FOLDER/'parking_counts/combined';corrections=pd.read_csv(folder/'duplicate_count_adjustments.csv')
    identity=json.loads((folder/'deduplication_summary.json').read_text())
    for relative, expected in json.loads((folder/'annual_count_hashes.json').read_text()).items():
        assert hashlib.sha256((FOLDER/relative).read_bytes()).hexdigest()==expected, 'Annual counts changed; rebuild duplicate corrections before combining'

    annual_summaries=[];coverage=[];assigned=0;category_rows=[]
    for unit,codes,filename in [('GenericID',SEGMENT_CODES,'genericid_parking_counts.csv'),('NODEID',NODE_CODES,'nodeid_parking_counts.csv')]:
        combined=None;raw_totals=defaultdict(int)
        for year in FISCAL_DATASETS:
            path=year_folder(year)/filename
            table=pd.read_csv(path).set_index(unit)
            columns=[f'code_{code}_count' for code in codes]
            assert table.index.is_unique
            if combined is None:combined=table[columns].copy()
            else:
                assert set(table.index)==set(combined.index)
                combined=combined.add(table[columns],fill_value=0)
            for code in codes:raw_totals[code]+=int(table[f'code_{code}_count'].sum())
        for row in corrections[corrections.unit.eq(unit)].itertuples():
            combined.at[row.geographic_id,f'code_{row.violation_code}_count']-=row.remove_count
        assert combined.ge(0).all().all()
        for code in codes:
            column=f'code_{code}_count';n=int(combined[column].sum())
            removed=int(corrections[corrections.unit.eq(unit)&corrections.violation_code.eq(code)].remove_count.sum())
            assert n==raw_totals[code]-removed
            assigned+=n
            covered=int(combined[column].gt(0).sum())
            coverage.append({'violation_code':code,'unit':unit,'assigned':n,'total_units':len(combined),
                             'units_with_violations':covered,'percent_with_violations':100*covered/len(combined)})
        combined['total_selected_violations']=combined.sum(axis=1)
        combined.astype(int).to_csv(folder/filename)
        categories=([('Double parking',[46,47]),('Traffic obstruction',[45,49]),('Bike lane obstruction',[48]),('Sidewalk obstruction',[51])]
                    if unit=='GenericID' else [('Crosswalk obstruction',[50]),('Intersection obstruction',[9,52])])
        for name,group in categories:
            totals=combined[[f'code_{c}_count' for c in group]].sum(axis=1)
            covered=int(totals.gt(0).sum())
            category_rows.append({'category':name,'unit':unit,'assigned':int(totals.sum()),'total_units':len(combined),
                                  'units_with_violations':covered,'percent_with_violations':100*covered/len(combined)})
    for year in FISCAL_DATASETS:
        table=pd.read_csv(year_folder(year)/'assignment_summary_by_code.csv');table.insert(0,'fiscal_year',year);annual_summaries.append(table)
    pd.concat(annual_summaries).to_csv(folder/'annual_assignment_summary_by_code.csv',index=False)
    pd.DataFrame(coverage).to_csv(folder/'geographic_coverage_by_code.csv',index=False)
    pd.DataFrame(category_rows).to_csv(folder/'friction_category_summary.csv',index=False)
    summary=dict(identity,assigned=assigned,unassigned=identity['combined_observations']-assigned,
                 assignment_rate_percent=100*assigned/identity['combined_observations'],
                 annual_counts_reconciled_after_duplicate_adjustments=True)
    assert summary['unassigned']>=0
    write_json(folder/'summary.json',summary)
    print('Combined: '+json.dumps(summary),flush=True)
    return summary


def overlap_review(db):
    """Compare excluded FY2023 IDs dated in FY2024 with retained FY2024 summons."""
    folder=FOLDER/'parking_counts/overlap_review';folder.mkdir(exist_ok=True)
    path=folder/'FY2023_excluded_within_FY2024.csv'
    where="violation_code in (9,45,46,47,48,49,50,51,52) AND issue_date >= '2023-07-01T00:00:00' AND issue_date < '2024-07-01T00:00:00'"
    if not path.exists():
        records=[]
        with requests.Session() as session:
            api='https://data.cityofnewyork.us/resource/869v-vr48.json'
            total=int(api_get(session,api,{'$select':'count(*) as n','$where':where})[0]['n'])
            while len(records)<total:
                page=api_get(session,api,{'$select':':id as source_row_id,summons_number,issue_date,violation_code',
                    '$where':where,'$order':':id ASC','$limit':BATCH_SIZE,'$offset':len(records)})
                assert page;records.extend(page)
                print(f'FY2023 overlap IDs {len(records):,}/{total:,}',flush=True)
        data=pd.DataFrame(records).fillna('');assert len(data)==total and data.source_row_id.is_unique
        data.to_csv(path,index=False)
    data=pd.read_csv(path,dtype=str,keep_default_na=False)
    db.execute('CREATE TEMP TABLE IF NOT EXISTS overlap_ids(summons TEXT PRIMARY KEY)')
    db.execute('DELETE FROM overlap_ids')
    db.executemany('INSERT OR IGNORE INTO overlap_ids VALUES(?)',[(v.strip(),) for v in data.summons_number if v.strip() not in ['','0']])
    missing=[r[0] for r in db.execute('SELECT summons FROM overlap_ids o WHERE NOT EXISTS (SELECT 1 FROM records r WHERE r.year=2024 AND r.summons=o.summons)')]
    data[data.summons_number.isin(missing)].to_csv(folder/'not_represented_in_FY2024.csv',index=False)
    unique=db.execute('SELECT count(*) FROM overlap_ids').fetchone()[0]
    report={'excluded_FY2023_records_dated_in_FY2024':len(data),'unique_summons':unique,
            'represented_in_filtered_FY2024':unique-len(missing),'not_represented':len(missing),
            'missing_percent':100*len(missing)/unique if unique else 0,
            'policy':'Report gaps without automatically importing excluded records into the FY2024 source snapshot.'}
    # Resolve the small remaining coverage question with identifier-only lookups,
    # never by adding out-of-period records to an assignment cache.
    lookup_path = folder/'FY2024_missing_identifier_lookup.csv'
    if missing:
        if lookup_path.exists():
            lookup=pd.read_csv(lookup_path,dtype=str,keep_default_na=False)
        else:
            found=[]
            with requests.Session() as session:
                for start in range(0,len(missing),400):
                    ids=missing[start:start+400]
                    assert all(value.isdigit() for value in ids)
                    rows=api_get(session,'https://data.cityofnewyork.us/resource/8zf9-spf8.json',{
                        '$select':'summons_number,issue_date,violation_code',
                        '$where':'summons_number in ('+','.join(ids)+')','$limit':50000})
                    assert len(rows)<50000
                    found.extend(rows)
            lookup=pd.DataFrame(found,columns=['summons_number','issue_date','violation_code']).fillna('')
            lookup.to_csv(lookup_path,index=False)
        represented=set(lookup.summons_number)&set(missing)
        report['missing_from_filtered_cache_but_present_in_full_source']=len(represented)
        report['absent_from_full_FY2024_source']=len(set(missing)-represented)
        report['identifier_lookup_note']='Targeted identifier-only source check; no additional assignment observations or date-filter exceptions.'
    write_json(folder/'summary.json',report);print('Overlap review: '+json.dumps(report),flush=True)


def historical_main(years,combine_only=False):
    if combine_only:return rebuild_combined()
    audits=source_audits(years)
    db=registry_connection()
    # One geographic index population and bounded matcher cache per run.
    pending = any(not (year_folder(y)/'annual_completion.json').exists() for y in years)
    address, intersection, populations = None, None, None
    if pending:
        address,intersection=make_matcher(),make_intersection_matcher()
        verify_adopted_samples(address,intersection)
        populations=unit_populations()
    timings=[]
    for year in years:
        began=time.monotonic()
        cache,metadata=download_historical(year,audits[str(year)])
        register_cache(year,[cache],db)
        annual_process(year,cache,metadata,address,intersection,populations,db)
        timings.append({'fiscal_year':year,'run_elapsed_seconds':time.monotonic()-began})
        pd.DataFrame(timings).to_csv(FOLDER/'parking_counts/processing_times_this_run.csv',index=False)
    if set(years)==set(FISCAL_DATASETS):
        duplicate_adjustments(db)
        overlap_review(db)
        rebuild_combined()
    db.close()


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fiscal-year',type=int,choices=sorted(FISCAL_DATASETS),default=2027)
    parser.add_argument('--all-years',action='store_true')
    parser.add_argument('--combine-only',action='store_true')
    args=parser.parse_args()
    historical_main(list(FISCAL_DATASETS) if args.all_years else [args.fiscal_year],args.combine_only)
