"""Aggregate saved assignments only. Run with the project Python environment.

Outputs are sparse: a missing unit/year/category means zero within available
coverage. Inventories and coverage metadata distinguish zero from unavailable.
No matching code is imported and no original outputs are modified.
"""
from pathlib import Path
from collections import Counter
import argparse
import json
import pandas as pd

ROOT = Path(__file__).resolve().parent
PARKING_CATEGORIES = {'45':'Traffic obstruction','46':'Double parking','47':'Double parking',
                      '48':'Bike lane obstruction','49':'Traffic obstruction','51':'Sidewalk obstruction',
                      '9':'Intersection obstruction','50':'Crosswalk obstruction','52':'Intersection obstruction'}
CRASH_FILES = {'GenericID':'genericid_crash_counts.csv','NODEID':'node_crash_counts.csv',
               'CorridorID':'corridor_crash_counts.csv'}


def canonical(series, unit):
    return series if unit == 'CorridorID' else pd.to_numeric(series, errors='raise').astype('int64').astype(str)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT/'calendar_year_counts')
    parser.add_argument('--crashes-only', action='store_true', help='Refresh crash files/metadata only; require existing inventory and other aggregates.')
    args = parser.parse_args()
    output = args.output
    if output.exists() and not args.crashes_only:
        raise FileExistsError(f'Refusing to overwrite existing output: {output}')
    inventories = {}
    for unit, filename in CRASH_FILES.items():
        frame = pd.read_csv(ROOT/'crash_counts'/filename, dtype=str)
        inventories[unit] = set(canonical(frame[unit], unit))
        assert len(inventories[unit]) == len(frame)

    # Use the saved decisions, not a newly inferred deduplication rule. Identical
    # duplicates retain the earliest fiscal year/source ID; conflicts retain none.
    duplicate_rules = {}
    if not args.crashes_only:
        report = pd.read_csv(ROOT/'parking_counts/combined/duplicate_summons_report.csv', dtype=str, keep_default_na=False)
        duplicate_rules = dict(zip(report.summons_number, report.decision))
    kept_duplicates = set()
    summary = {}
    if args.crashes_only:
        summary = json.loads((output/'summary.json').read_text())
        saved = pd.read_csv(output/'geographic_unit_inventory.csv', dtype=str)
        assert set(saved.unit_type) == set(inventories)
        for unit, ids in inventories.items():
            assert set(saved.loc[saved.unit_type.eq(unit),'unit_id']) == ids
    all_counts = {}
    for dataset in (['crashes'] if args.crashes_only else ['crashes','parking','311']):
        counts, excluded = Counter(), Counter()
        annual_observations = Counter()
        low = high = None
        input_low = input_high = None
        duplicate_exclusions = 0
        if dataset == 'crashes':
            paths = [ROOT/'crash_counts/crash_assignment_audit.csv']
            date, status, category = 'crash_date','status','category'
            columns = [date,status,category,'analysis_unit_type','assigned_genericid','assigned_nodeid','assigned_corridorid']
        elif dataset == 'parking':
            paths = sorted((ROOT/'parking_counts').glob('FY[0-9][0-9][0-9][0-9]_*/parking_assignment_audit.csv'))
            assert len(paths) == 8
            date,status,category = 'issue_date','status','violation_code'
            columns = [date,status,category,'analysis_unit_type','assigned_genericid','assigned_nodeid','summons_number','source_row_id']
        else:
            paths = [ROOT/'311_counts/2020_present/assignment_audit.csv']
            date,status,category = 'created_date','outcome','complaint_type'
            columns = [date,status,category,'assigned_unit_type','assigned_unit_id']
        for path in paths:
            for chunk in pd.read_csv(path, usecols=columns, dtype=str, keep_default_na=False, chunksize=100000):
                # Saved duplicate decisions are applied before date filtering so a
                # retained copy is identical to the combined production decisions.
                if dataset == 'parking' and duplicate_rules:
                    candidates = chunk[chunk.summons_number.isin(duplicate_rules)]
                    drop = []
                    for summons, group in candidates.groupby('summons_number', sort=False):
                        decision = duplicate_rules[summons]
                        if decision == 'all conflicting contributions withheld':
                            drop.extend(group.index)
                        elif decision == 'one identical observation retained':
                            ordered = group.sort_values('source_row_id')
                            drop.extend(ordered.index if summons in kept_duplicates else ordered.index[1:])
                            kept_duplicates.add(summons)
                        else:
                            raise ValueError(f'Unknown saved duplicate decision: {decision}')
                    duplicate_exclusions += len(drop)
                    chunk = chunk.drop(index=drop)
                dates = pd.to_datetime(chunk[date], format='ISO8601', errors='raise')
                assert dates.notna().all(), f'Missing {date}: {path}'
                if len(dates):
                    input_low = min(input_low, dates.min()) if input_low is not None else dates.min()
                    input_high = max(input_high, dates.max()) if input_high is not None else dates.max()
                chunk = chunk.assign(year=dates.dt.year, _date=dates)
                annual_observations.update({int(y):int(n) for y,n in chunk.loc[chunk.year.ge(2020)].groupby('year').size().items()})
                chunk = chunk[chunk[status].eq('assigned')].copy()
                if dataset == '311':
                    chunk['unit_type'] = chunk.assigned_unit_type
                    chunk['unit_id'] = chunk.assigned_unit_id
                else:
                    chunk['unit_type'] = chunk.analysis_unit_type
                    chunk['unit_id'] = ''
                    for unit in inventories:
                        selected = chunk.unit_type.eq(unit)
                        if selected.any():
                            chunk.loc[selected,'unit_id'] = chunk.loc[selected,'assigned_'+unit.lower()]
                assert chunk.unit_type.isin(inventories).all()
                for unit, ids in inventories.items():
                    selected = chunk.unit_type.eq(unit)
                    chunk.loc[selected,'unit_id'] = canonical(chunk.loc[selected,'unit_id'], unit)
                    assert set(chunk.loc[selected,'unit_id']) <= ids
                before = chunk.year.lt(2020)
                for (unit,gid,cat), n in chunk.loc[before].groupby(['unit_type','unit_id',category]).size().items():
                    excluded[(unit,gid,cat)] += int(n)
                chunk = chunk.loc[~before]
                if len(chunk):
                    low = min(low, chunk._date.min()) if low is not None else chunk._date.min()
                    high = max(high, chunk._date.max()) if high is not None else chunk._date.max()
                counts.update({key:int(n) for key,n in chunk.groupby(['year','unit_type','unit_id',category]).size().items()})
        # Reconcile every geographic unit (and category where baseline provides it).
        observed = Counter()
        for (_,unit,gid,cat), n in counts.items():observed[(unit,gid,cat)] += n
        observed.update(excluded)
        expected = Counter()
        if dataset == 'crashes':
            collapsed = Counter()
            for (unit,gid,_), n in observed.items():collapsed[(unit,gid)] += n
            for unit,filename in CRASH_FILES.items():
                frame = pd.read_csv(ROOT/'crash_counts'/filename, dtype=str)
                for gid,n in zip(canonical(frame[unit],unit),frame.crashes):
                    if int(n):expected[(unit,gid)] = int(n)
            assert collapsed == expected, 'Crash reconciliation failed'
        elif dataset == 'parking':
            for unit in ['GenericID','NODEID']:
                frame = pd.read_csv(ROOT/'parking_counts/combined'/f'{unit.lower()}_parking_counts.csv',dtype=str)
                for row in frame.to_dict('records'):
                    gid = str(int(float(row[unit])))
                    for col,value in row.items():
                        if col.startswith('code_') and int(value):expected[(unit,gid,col.split('_')[1])] = int(value)
            assert observed == expected, 'Parking reconciliation failed'
        else:
            for unit in inventories:
                frame = pd.read_csv(ROOT/'311_counts/2020_present'/f'{unit.lower()}_311_counts.csv',dtype=str)
                for gid,cat,n in zip(canonical(frame[unit],unit),frame.complaint_type,frame.observation_count):
                    if int(n):expected[(unit,gid,cat)] = int(n)
            assert observed == expected, '311 reconciliation failed'
        all_counts[dataset] = counts
        annual = Counter()
        for (year,unit,gid,cat), n in counts.items():annual[year] += n
        summary[dataset] = dict(annual_observation_totals=dict(sorted(annual_observations.items())), annual_assigned_totals=dict(sorted(annual.items())), assigned_since_2020=sum(counts.values()),
            assigned_before_2020_excluded=sum(excluded.values()), duplicate_rows_excluded=duplicate_exclusions,
            input_date_min=str(input_low),input_date_max=str(input_high),
            assigned_included_date_min=str(low),assigned_included_date_max=str(high),
            reconciliation='Passed: all unit/category baseline counts equal annual counts plus excluded pre-2020 assignments',
            input_files=[str(p.relative_to(ROOT)) for p in paths])

    # Write only after all reconciliations pass.
    if args.crashes_only:
        assert summary['crashes']['assigned_since_2020'] == json.loads((ROOT/'crash_counts/overall_assignment_summary.json').read_text())['total_assigned']
    output.mkdir(parents=True, exist_ok=args.crashes_only)
    inventory_rows = [(unit,gid) for unit,ids in inventories.items() for gid in sorted(ids)]
    if not args.crashes_only:
        pd.DataFrame(inventory_rows,columns=['unit_type','unit_id']).to_csv(output/'geographic_unit_inventory.csv',index=False)
    for dataset,counts in all_counts.items():
        frame = pd.DataFrame([(*key,n) for key,n in sorted(counts.items())],columns=['calendar_year','unit_type','unit_id','category','observation_count'])
        frame.to_csv(output/f'{dataset}_annual_category_counts.csv',index=False)
        frame.groupby(['calendar_year','unit_type','unit_id'],as_index=False).observation_count.sum().to_csv(output/f'{dataset}_annual_totals.csv',index=False)
        if dataset == 'parking':
            frame['category'] = frame.category.map(PARKING_CATEGORIES)
            frame.groupby(['calendar_year','unit_type','unit_id','category'],as_index=False).observation_count.sum().to_csv(output/'parking_annual_display_category_counts.csv',index=False)
    summary['interpretation'] = dict(sparse_counts='Absent rows mean zero only within dataset coverage; use inventory to expand.',
        parking_corridors='Not measured, not zero.',
        categories='Crash location category; parking violation code plus separate six-category display table; 311 exact complaint_type.',
        coverage='Min/max dates are observed snapshot coverage, not a guarantee of complete calendar years. Parking FY2020 includes 2019, excluded here.')
    summary['files_bytes'] = {p.name:p.stat().st_size for p in output.iterdir() if p.name != 'summary.json'}
    (output/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(json.dumps(summary,indent=2))


if __name__ == '__main__':
    main()
