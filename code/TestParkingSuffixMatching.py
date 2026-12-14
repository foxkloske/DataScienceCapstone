"""Test an omitted final street type on saved exact-name failures only."""
from collections import defaultdict
import hashlib
import json
import pandas as pd
from TestParkingAddressMatching import OUTPUT, COUNTIES, house_key, range_check, load_address_index

# Only these final street-type words may be omitted. Directions and all other
# name words must remain identical after the existing normalization.
STREET_TYPES = {'STREET', 'AVENUE', 'BOULEVARD', 'ROAD', 'DRIVE', 'LANE', 'PLACE',
                'COURT', 'TERRACE', 'PARKWAY', 'HIGHWAY', 'EXPRESSWAY', 'SQUARE',
                'CIRCLE', 'WAY', 'TURNPIKE', 'CONCOURSE'}


def main():
    baseline_file = OUTPUT / 'address_assignment_results.csv'
    # Read saved files directly: this experiment cannot request another API sample.
    sample_file = OUTPUT / 'sample.csv'
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
              for p in [sample_file, baseline_file]}
    baseline = pd.read_csv(baseline_file, dtype=str, keep_default_na=False)
    sample = pd.read_csv(sample_file, dtype=str, keep_default_na=False)
    assert baseline[sample.columns].equals(sample), 'Saved baseline and sample differ'
    revised = baseline.copy()
    revised['suffix_candidate_names'] = ''
    revised['suffix_test_reason'] = 'not tested'
    index = load_address_index()
    suffix_index = defaultdict(list)
    for full_name, pieces in index.items():
        words = full_name.split()
        if len(words) > 1 and words[-1] in STREET_TYPES:
            suffix_index[' '.join(words[:-1])].extend((full_name, piece) for piece in pieces)

    eligible_rows = baseline.index[
        baseline.reason.eq('no exact normalized street or verified alias')
        & baseline.assigned_genericid.eq('')]
    for i in eligible_rows:
        row = baseline.loc[i]
        key = row.normalized_street
        named = suffix_index.get(key, []) if key.split()[-1] not in STREET_TYPES else []
        county = row.violation_county.upper()
        borough = COUNTIES.get(county)
        constrained = [(name, piece) for name, piece in named
                       if not county or piece[3] == borough]
        matches, evidence, names = set(), set(), set()
        if not named:
            reason = 'no name obtained by omitting one final street type'
        elif county and borough is None:
            reason = 'unrecognized county code'
        elif not constrained:
            reason = 'suffix candidate names outside reported county'
        else:
            house = house_key(row.house_number)
            comparable = False
            inside_any = False
            for name, (gid, sid, side, boro, low, high) in constrained:
                if low is not None and high is not None and len(low) == len(high) == len(house):
                    comparable = True
                inside, qualifies = range_check(house, low, high)
                inside_any |= inside
                if qualifies:
                    matches.add(gid)
                    evidence.add((gid, sid, side))
                    names.add(name)
            reason = ('range contains number but parity not established/matched' if inside_any else
                      'house number outside comparable suffix-candidate ranges' if comparable else
                      'missing or incompatible suffix-candidate ranges')
            if len(matches) == 1:
                revised.at[i, 'assigned_genericid'] = str(next(iter(matches)))
                reason = 'unique GenericID after omitted street type'
            elif len(matches) > 1:
                reason = 'multiple candidate GenericIDs after omitted street type'
        revised.at[i, 'suffix_test_reason'] = reason
        revised.at[i, 'suffix_candidate_names'] = '; '.join(sorted(names))
        revised.at[i, 'candidate_count'] = str(len(matches))
        revised.at[i, 'candidate_genericids'] = ';'.join(map(str, sorted(matches)))
        revised.at[i, 'matching_evidence_json'] = json.dumps(sorted(evidence))
        revised.at[i, 'reason'] = reason

    old_success = baseline.assigned_genericid.ne('')
    assert revised.loc[old_success, baseline.columns].equals(baseline.loc[old_success])
    assert revised.loc[~revised.index.isin(eligible_rows), baseline.columns].equals(
        baseline.loc[~baseline.index.isin(eligible_rows)])
    new_success = revised.assigned_genericid.ne('') & ~old_success
    total = int(revised.assigned_genericid.ne('').sum())
    eligible = baseline.eligible.str.lower().eq('true')
    summary = {'sample_rows': len(sample), 'address_eligible': int(eligible.sum()),
               'previous_matches_preserved': int(old_success.sum()), 'name_failures_tested': len(eligible_rows),
               'additional_assignments': int(new_success.sum()), 'total_assignments': total,
               'assignment_percent_all_sample': 100 * total / len(sample),
               'assignment_percent_address_eligible': 100 * total / eligible.sum(),
               'unassigned_all_sample': len(sample) - total,
               'unassigned_address_eligible': int(eligible.sum()) - total,
               'remaining_unassigned_of_106': int((~new_success.loc[eligible_rows]).sum()),
               'secondary_reason_counts': revised.loc[eligible_rows, 'suffix_test_reason'].value_counts().to_dict(),
               'allowed_omitted_final_types': sorted(STREET_TYPES), 'baseline_sha256': hashes}
    for path in [sample_file, baseline_file]:
        assert hashlib.sha256(path.read_bytes()).hexdigest() == hashes[path.name]
    revised.to_csv(OUTPUT / 'suffix_assignment_results.csv', index=False)
    (OUTPUT / 'suffix_summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary, indent=2))
    for title, mask in [('RECOVERED', new_success),
                        ('UNRESOLVED', revised.index.isin(eligible_rows) & ~new_success)]:
        print(title)
        print(revised.loc[mask, ['house_number', 'street_name', 'violation_county',
              'assigned_genericid', 'suffix_candidate_names', 'suffix_test_reason']].head(10).to_string(index=False))


if __name__ == '__main__':
    main()
