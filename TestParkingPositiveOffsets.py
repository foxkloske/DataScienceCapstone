"""Evaluate 10/20/30-foot intersection offsets in one saved-sample pass."""
import re
import json
import hashlib
import pandas as pd
from TestParkingIntersectionPrefixes import STREET_SIDE, RELATIVE_REMAINDER
from TestParkingUnitSamples import make_node_matcher, OUTPUT as BASELINE

THRESHOLDS = [10, 20, 30]
# Feet must be stated explicitly as ft or the conventional single-quote symbol.
# Anchoring excludes offsets embedded in text or split across the two fields.
OFFSET = re.compile(r"^(\d+(?:\.\d+)?)\s*(?:FT|')\s*([NSEW])\s*/\s*O(?:F)?\s+(.+)$", re.I)


def main():
    source = BASELINE / 'prefix_normalization_experiment/assignment_results.csv'
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    old = pd.read_csv(source, dtype=str, keep_default_na=False)
    assigned_before = old.status.eq('assigned')
    matcher = make_node_matcher()
    tests = []
    targets = old.index[old.violation_code.isin(['9', '50', '52']) & ~assigned_before]
    # Match each explicit positive offset <=30 once, not once per threshold.
    for i in targets:
        row = old.loc[i]
        parsed = OFFSET.match(row.intersecting_street.strip())
        if not parsed:
            continue
        distance = float(parsed[1])
        if not 0 < distance <= max(THRESHOLDS):
            continue
        first = STREET_SIDE.sub('', row.street_name.strip(), count=1)
        second = parsed[3].strip()
        record = {'baseline_row': i, 'violation_code': row.violation_code,
                  'sample_row': row.sample_row, 'street_name': row.street_name,
                  'intersecting_street': row.intersecting_street,
                  'violation_county': row.violation_county, 'distance_feet': distance,
                  'direction': parsed[2].upper(), 'tested_street_name': first,
                  'tested_intersecting_street': second, 'assigned_nodeid': '',
                  'method': 'unassigned', 'reason': 'unsupported relative or split text remains',
                  'candidate_ids': '', 'candidate_count': 0}
        if not RELATIVE_REMAINDER.search(first) and not RELATIVE_REMAINDER.search(second):
            result = matcher(first, second, row.violation_county)
            for key, value in zip(['assigned_nodeid', 'method', 'reason', 'candidate_ids', 'candidate_count'], result):
                record[key] = value
        tests.append(record)
    columns = ['baseline_row', 'violation_code', 'sample_row', 'street_name',
               'intersecting_street', 'violation_county', 'distance_feet', 'direction',
               'tested_street_name', 'tested_intersecting_street', 'assigned_nodeid',
               'method', 'reason', 'candidate_ids', 'candidate_count']
    tested = pd.DataFrame(tests, columns=columns)
    summary = []
    for threshold in THRESHOLDS:
        recovered = tested[tested.assigned_nodeid.ne('') & tested.distance_feet.le(threshold)]
        revised = old.copy()
        for row in recovered.itertuples():
            i = row.baseline_row
            assert not assigned_before.at[i]
            revised.at[i, 'assigned_unit_id'] = str(row.assigned_nodeid)
            revised.at[i, 'status'] = 'assigned'
            revised.at[i, 'method'] = 'positive_offset_then_' + row.method
            revised.at[i, 'reason'] = 'assigned'
            revised.at[i, 'candidate_ids'] = row.candidate_ids
            revised.at[i, 'candidate_count'] = str(row.candidate_count)
        assert revised.loc[assigned_before].equals(old.loc[assigned_before])
        assert revised.loc[~old.violation_code.isin(['9','50','52'])].equals(
            old.loc[~old.violation_code.isin(['9','50','52'])])
        for code in ['9', '50', '52']:
            subset = old.violation_code.eq(code)
            before = int((subset & assigned_before).sum())
            added = int(recovered.violation_code.eq(code).sum())
            n = int(subset.sum())
            eligible = int(old.loc[subset, 'eligible'].str.lower().eq('true').sum())
            summary.append({'threshold_feet': threshold, 'violation_code': code,
                'sample_size': n, 'eligible': eligible, 'zero_foot_assignments': before,
                'additional_assignments': added, 'updated_assignments': before+added,
                'percent_of_sample': 100*(before+added)/n,
                'percent_of_eligible': 100*(before+added)/eligible})
    output = BASELINE / 'positive_offset_experiment'
    output.mkdir(exist_ok=True)
    tested.to_csv(output/'evaluated_positive_offsets.csv', index=False)
    # One audited result per <=30ft candidate plus distance is sufficient to
    # reconstruct each threshold without three redundant copies of all samples.
    pd.DataFrame(summary).to_csv(output/'threshold_summary_by_code.csv', index=False)
    assert hashlib.sha256(source.read_bytes()).hexdigest() == digest
    report = {'thresholds_feet': THRESHOLDS, 'matching_passes': 1,
              'positive_offset_candidates_up_to_30_feet': len(tested),
              'all_previous_successful_rows_preserved_at_every_threshold': True,
              'previous_successful_sample_rows_all_codes': int(assigned_before.sum()),
              'baseline_sha256': digest, 'baseline_unchanged': True,
              'offset_pattern': OFFSET.pattern, 'api_requests': 0}
    (output/'validation.json').write_text(json.dumps(report, indent=2)+'\n')
    print(pd.DataFrame(summary).to_string(index=False))
    print('\n', json.dumps(report, indent=2))
    print('\nRecovered positive offsets:')
    print(tested[tested.assigned_nodeid.ne('')].groupby(['violation_code','distance_feet']).size().to_string())


if __name__ == '__main__':
    main()
