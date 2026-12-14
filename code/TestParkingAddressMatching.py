"""Small, reusable parking address experiment; never changes production files."""
from pathlib import Path
from collections import defaultdict
from datetime import datetime, timezone
import json
import re
import geopandas as gpd
import pandas as pd
import requests
from ParkingTest import API_URL, DATASET_ID
from CrashCountProcessing import normalize_name

FOLDER = Path(__file__).resolve().parent
OUTPUT = FOLDER / 'parking_address_experiment'
# Standard county abbreviations, mapped to LION borough numbers.
# Blank county means no borough constraint. Unknown codes are not guessed.
COUNTIES = {'NY': 1, 'BX': 2, 'K': 3, 'Q': 4, 'R': 5}
FIELDS = ['violation_code', 'house_number', 'street_name', 'intersecting_street',
          'violation_location', 'violation_precinct', 'violation_county', 'issuer_precinct']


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


def load_sample():
    OUTPUT.mkdir(exist_ok=True)
    path = OUTPUT / 'sample.csv'
    if not path.exists():
        parameters = {'$select': ','.join(FIELDS), '$where': 'violation_code in (46,47)', '$limit': 1000}
        response = requests.get(API_URL, params=parameters, timeout=45)
        response.raise_for_status()
        rows = response.json()
        if not isinstance(rows, list) or len(rows) > 1000:
            raise ValueError('Unexpected sample response')
        pd.DataFrame(rows).reindex(columns=FIELDS).fillna('').to_csv(path, index=False)
        (OUTPUT / 'sample_metadata.json').write_text(json.dumps({
            'dataset_id': DATASET_ID, 'api': API_URL, 'parameters': parameters,
            'retrieved_utc': datetime.now(timezone.utc).isoformat(), 'rows': len(rows),
            'sampling': 'First API-returned rows; not random or balanced.'}, indent=2) + '\n')
    metadata = json.loads((OUTPUT / 'sample_metadata.json').read_text())
    if metadata['dataset_id'] != DATASET_ID:
        raise ValueError('Cached sample belongs to a different dataset; preserve it and choose another output folder.')
    return pd.read_csv(path, dtype=str, keep_default_na=False).apply(lambda col: col.str.strip())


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


def main():
    sample = load_sample()
    index = load_address_index()
    results = []
    for sample_row, row in enumerate(sample.itertuples(index=False), start=1):
        record = {'sample_row': sample_row, 'eligible': bool(row.house_number and row.street_name),
                  'normalized_street': normalize_name(row.street_name), 'assigned_genericid': '',
                  'candidate_count': 0, 'candidate_genericids': '', 'matching_evidence_json': '[]'}
        reason = 'missing house number or street name'
        matches = set()
        evidence = set()
        if record['eligible']:
            house = house_key(row.house_number)
            named = index.get(record['normalized_street'], [])
            county = row.violation_county.upper()
            borough = COUNTIES.get(county)
            constrained = [p for p in named if not county or p[3] == borough]
            if house is None:
                reason = 'unsupported house-number format'
            elif county and borough is None:
                reason = 'unrecognized county code'
            elif not named:
                reason = 'no exact normalized street or verified alias'
            elif not constrained:
                reason = 'street exists but not in reported county'
            else:
                comparable = False
                inside_any = False
                for gid, sid, side, boro, low, high in constrained:
                    if low is not None and high is not None and len(low) == len(high) == len(house):
                        comparable = True
                    inside, qualifies = range_check(house, low, high)
                    inside_any |= inside
                    if qualifies:
                        matches.add(gid)
                        evidence.add((gid, sid, side))
                reason = ('range contains number but parity not established/matched' if inside_any else
                          'house number outside comparable address ranges' if comparable else
                          'missing or incompatible address-range formats')
                if len(matches) == 1:
                    record['assigned_genericid'] = next(iter(matches))
                    reason = 'unique GenericID'
                elif len(matches) > 1:
                    reason = 'multiple candidate GenericIDs'
        record.update(reason=reason, candidate_count=len(matches),
                      candidate_genericids=';'.join(str(gid) for gid in sorted(matches)),
                      matching_evidence_json=json.dumps(sorted(evidence)))
        results.append(record)
    details = pd.concat([sample, pd.DataFrame(results)], axis=1)
    assert details.loc[details.assigned_genericid.ne(''), 'candidate_count'].eq(1).all()
    details.to_csv(OUTPUT / 'address_assignment_results.csv', index=False)
    eligible = details[details.eligible]
    unique = int(eligible.candidate_count.eq(1).sum())
    summary = {'sample_rows': len(sample), 'eligible': len(eligible), 'unique_matches': unique,
               'unique_percent_of_eligible': 100 * unique / len(eligible) if len(eligible) else 0,
               'multiple_candidates': int(eligible.candidate_count.gt(1).sum()),
               'no_candidates': int(eligible.candidate_count.eq(0).sum()),
               'reason_counts_eligible': eligible.reason.value_counts().to_dict(),
               'county_mapping': COUNTIES, 'sample_violation_codes': sample.violation_code.value_counts().to_dict()}
    (OUTPUT / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary, indent=2))
    print('\nRepresentative unsuccessful eligible records:')
    for reason, group in eligible[eligible.candidate_count.ne(1)].groupby('reason'):
        print(reason)
        print(group[['house_number', 'street_name', 'violation_county', 'candidate_genericids']].head(3).to_string(index=False))


if __name__ == '__main__':
    main()
