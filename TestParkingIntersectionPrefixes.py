"""Test two anchored prefix removals on saved, unmatched intersection samples."""
from pathlib import Path
import re
import json
import hashlib
import pandas as pd
from TestParkingUnitSamples import make_node_matcher, OUTPUT as BASELINE

# Anchored patterns remove only a complete, explicitly recognized prefix.
# No positive/missing distance, embedded offset, corner phrase, or suffix repair.
ZERO_OFFSET = re.compile(r"^0\s*(?:FT|')\s*[NSEW]\s*/\s*O(?:F)?\s+", re.I)
STREET_SIDE = re.compile(r'^([NSEW])\s*/\s*S(?:\s+OF|\s*/\s*O(?:F)?)?\s+', re.I)
# These indicators remaining after the permitted removals mean the record still
# contains unsupported relative-location/split text. Do not try to interpret it.
RELATIVE_REMAINDER = re.compile(r"(?:\b\d+\s*(?:FT|')|(?:^|\s)'\s*[NSEW]/|\b[NSEW]\s*/\s*(?:O|OF)\b)", re.I)


def main():
    source = BASELINE / 'all_sample_assignments.csv'
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    old = pd.read_csv(source, dtype=str, keep_default_na=False)
    revised = old.copy()
    revised['tested_street_name'] = old.street_name
    revised['tested_intersecting_street'] = old.intersecting_street
    revised['prefix_rules_applied'] = ''
    revised['prefix_test_status'] = 'not tested'
    match = make_node_matcher()
    targets = old.index[old.violation_code.isin(['9', '50', '52']) & old.status.eq('unassigned')]
    for i in targets:
        row = old.loc[i]
        first = row.street_name.strip()
        second = row.intersecting_street.strip()
        cleaned_first = STREET_SIDE.sub('', first, count=1)
        cleaned_second = ZERO_OFFSET.sub('', second, count=1)
        rules = []
        if first != cleaned_first:
            rules.append('street_side_prefix')
        if second != cleaned_second:
            rules.append('explicit_zero_offset')
        if not rules:
            revised.at[i, 'prefix_test_status'] = 'no permitted prefix'
            continue
        if RELATIVE_REMAINDER.search(cleaned_first) or RELATIVE_REMAINDER.search(cleaned_second):
            revised.at[i, 'prefix_test_status'] = 'unsupported relative or split text remains'
            continue
        revised.at[i, 'tested_street_name'] = cleaned_first
        revised.at[i, 'tested_intersecting_street'] = cleaned_second
        revised.at[i, 'prefix_rules_applied'] = ';'.join(rules)
        result = match(cleaned_first, cleaned_second, row.violation_county)
        revised.at[i, 'prefix_test_status'] = result[2]
        # Keep raw observations and the baseline outcomes of unsuccessful tests.
        # Save secondary diagnostics separately; replace assignment fields only on recovery.
        if result[0]:
            for column, value in zip(['assigned_unit_id','method','reason','candidate_ids','candidate_count'],result):
                revised.at[i, column] = str(value)
            revised.at[i, 'status'] = 'assigned'
            revised.at[i, 'method'] = 'prefix_removal_then_' + result[1]
    previous = old.status.eq('assigned')
    assert old.loc[previous].equals(revised.loc[previous, old.columns])
    assert old.loc[~old.violation_code.isin(['9','50','52'])].equals(
        revised.loc[~old.violation_code.isin(['9','50','52']),old.columns])
    recovered = ~previous & revised.status.eq('assigned')
    summary = []
    for code in ['9', '50', '52']:
        mask = old.violation_code.eq(code)
        n = int(mask.sum())
        eligible = int(old.loc[mask,'eligible'].str.lower().eq('true').sum())
        assigned = int(revised.loc[mask,'status'].eq('assigned').sum())
        summary.append({'violation_code':code,'sample_size':n,'eligible':eligible,
            'previous_assignments':int((mask & previous).sum()),'additional_assignments':int((mask & recovered).sum()),
            'updated_assignments':assigned,'percent_of_sample':100*assigned/n,
            'percent_of_eligible':100*assigned/eligible,'remaining_unassigned':n-assigned})
    out = BASELINE / 'prefix_normalization_experiment'
    out.mkdir(exist_ok=True)
    revised.to_csv(out/'assignment_results.csv',index=False)
    revised.loc[recovered].to_csv(out/'recovered_assignments.csv',index=False)
    pd.DataFrame(summary).to_csv(out/'summary_by_code.csv',index=False)
    revised.loc[targets].groupby(['violation_code','prefix_test_status']).size().reset_index(name='observations').to_csv(out/'test_outcomes.csv',index=False)
    assert hashlib.sha256(source.read_bytes()).hexdigest()==digest
    (out/'validation.json').write_text(json.dumps({'all_previous_successful_rows_unchanged':True,
        'previous_successes_all_codes':int(previous.sum()),'baseline_sha256':digest,
        'source_baseline_unchanged':True,'additional_assignments':int(recovered.sum()),
        'rules':{'zero_offset':ZERO_OFFSET.pattern,'street_side':STREET_SIDE.pattern},
        'no_api_requests':True},indent=2)+'\n')
    print(pd.DataFrame(summary).to_string(index=False))
    print('\nRECOVERED EXAMPLES')
    for code, group in revised.loc[recovered].groupby('violation_code'):
        print(code)
        print(group[['street_name','intersecting_street','tested_street_name','tested_intersecting_street','assigned_unit_id','prefix_rules_applied']].head(4).to_string(index=False))


if __name__ == '__main__':
    main()
