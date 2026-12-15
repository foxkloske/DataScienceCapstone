"""Precompute citywide assignment-rate denominators from saved summaries/audits.
No API calls, matching, geometry reads, or tile/lookup generation.
"""
from pathlib import Path
from collections import Counter
import json
import pandas as pd

HERE=Path(__file__).resolve().parent
PROJECT=HERE.parent


def main():
    summary=json.loads((PROJECT/'calendar_year_counts/summary.json').read_text())
    manifest=json.loads((HERE/'assets/period-lookups-manifest.json').read_text())
    observed={'crashes':Counter({int(y):int(n) for y,n in summary['crashes']['annual_observation_totals'].items()})}
    provenance={'crashes':'calendar_year_counts/summary.json: annual_observation_totals'}
    duplicate_report=pd.read_csv(PROJECT/'parking_counts/combined/duplicate_summons_report.csv',dtype=str,keep_default_na=False)
    # Saved identical-copy decisions can be applied without geographic matching.
    # Stop for conflicting dates rather than inventing a calendar-year allocation.
    assert not duplicate_report.conflict.str.lower().eq('true').any(),'Conflicting summons require an explicit year-allocation review'
    duplicates=set(duplicate_report.summons_number);seen=set();removed=0
    sources={'parking':sorted((PROJECT/'parking_counts').glob('FY[0-9][0-9][0-9][0-9]_*/parking_assignment_audit.csv')),
             '311':[PROJECT/'311_counts/2020_present/assignment_audit.csv']}
    assert len(sources['parking'])==8
    raw_totals={};out_of_period={}
    for dataset,paths in sources.items():
        counts=Counter();raw=0;outside=0
        date='issue_date' if dataset=='parking' else 'created_date'
        for path in paths:
            columns=[date,'summons_number'] if dataset=='parking' else [date]
            for chunk in pd.read_csv(path,usecols=columns,dtype=str,keep_default_na=False,chunksize=100000):
                raw+=len(chunk)
                if dataset=='parking':
                    drop=[]
                    for index,summons in chunk.loc[chunk.summons_number.isin(duplicates),'summons_number'].items():
                        if summons in seen:drop.append(index)
                        else:seen.add(summons)
                    removed+=len(drop);chunk=chunk.drop(index=drop)
                dates=pd.to_datetime(chunk[date],format='ISO8601',errors='raise')
                assert dates.notna().all()
                years=dates.dt.year;inside=years.between(2020,2026);outside+=int((~inside).sum())
                counts.update({int(y):int(n) for y,n in years[inside].value_counts().items()})
        observed[dataset]=counts;raw_totals[dataset]=raw;out_of_period[dataset]=outside
        provenance[dataset]=[str(p.relative_to(PROJECT)) for p in paths]
    assert removed==int(pd.to_numeric(duplicate_report.duplicate_extra_rows).sum())
    assert raw_totals['parking']-removed==json.loads((PROJECT/'parking_counts/combined/deduplication_summary.json').read_text())['combined_observations']
    assert sum(observed['311'].values())==json.loads((PROJECT/'311_cache/retrieval_validation.json').read_text())['unique_observations']
    result={'definition':'Assigned / all selected observations in the active calendar-year period; includes unmatched and insufficient-location records in denominator. Parking preserves saved summons deduplication.',
            'annual_observations':{d:dict(sorted(c.items())) for d,c in observed.items()},'periods':{},'sources':provenance,
            'parking_duplicate_rows_excluded':removed,'observations_outside_2020_2026':out_of_period}
    for year in range(2020,2027):
        result['periods'][str(year)]={}
        for dataset in ['crashes','parking','311']:
            assigned=sum(unit['total'] for unit in manifest['periods'][str(year)]['datasets'][dataset].values())
            annual_assigned=sum(int(n) for y,n in summary[dataset]['annual_assigned_totals'].items() if year<=int(y)<=2026)
            assert assigned==annual_assigned
            total=sum(n for y,n in observed[dataset].items() if year<=y<=2026)
            assert 0<=assigned<=total
            result['periods'][str(year)][dataset]={'observations':total,'assigned':assigned,'assignment_percent':assigned/total*100 if total else None}
    path=HERE/'assets/assignment-rate-totals.json';path.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result['periods'],indent=2));print('Saved',path,path.stat().st_size,'bytes')


if __name__=='__main__':main()
