"""Build cumulative tooltip assets from saved annual counts only."""
from pathlib import Path
import ast
import gzip
import json
import pandas as pd


def category_definitions(project):
    # Read literal display definitions without importing/executing map.py.
    wanted={'street_parking_categories','node_parking_categories','service_categories'}
    values={}
    for node in ast.parse((project/'map.py').read_text()).body:
        if isinstance(node,ast.Assign):
            for target in node.targets:
                if isinstance(target,ast.Name) and target.id in wanted:
                    values[target.id]=ast.literal_eval(node.value)
    assert set(values)==wanted
    return values


def build_period_lookups(project,assets):
    folder=project/'calendar_year_counts'
    template=json.load(gzip.open(assets/'tooltip-lookups.json.gz','rt'))
    inventory=pd.read_csv(folder/'geographic_unit_inventory.csv',dtype=str)
    assert not inventory.duplicated(['unit_type','unit_id']).any()
    for unit,table in template.items():
        assert {k for k in table['rows'] if not k.startswith('missing:')}==set(inventory.loc[inventory.unit_type.eq(unit),'unit_id'])
    definitions=category_definitions(project)
    parking={str(code):field for key in ['street_parking_categories','node_parking_categories'] for field,_,codes in definitions[key] for code in codes}
    services={name:field for field,_,names in definitions['service_categories'] for name in names}
    annual={};annual_totals={};outside={}
    for dataset in ['crashes','parking','311']:
        pieces=[];excluded=0
        for chunk in pd.read_csv(folder/f'{dataset}_annual_category_counts.csv',dtype={'unit_type':str,'unit_id':str,'category':str},chunksize=100000):
            assert chunk.observation_count.ge(0).all() and chunk.observation_count.mod(1).eq(0).all()
            inside=chunk.calendar_year.between(2020,2026)
            excluded+=int(chunk.loc[~inside,'observation_count'].sum());chunk=chunk.loc[inside].copy()
            chunk['field']='CrashCount' if dataset=='crashes' else chunk.category.map(parking if dataset=='parking' else services)
            assert chunk.field.notna().all(),'Unknown category; never silently discard counts'
            pieces.append(chunk.groupby(['calendar_year','unit_type','unit_id','field'],as_index=False).observation_count.sum())
        annual[dataset]=pd.concat(pieces,ignore_index=True).groupby(['calendar_year','unit_type','unit_id','field'],as_index=False).observation_count.sum()
        totals=pd.read_csv(folder/f'{dataset}_annual_totals.csv',dtype={'unit_type':str,'unit_id':str})
        totals=totals[totals.calendar_year.between(2020,2026)]
        actual=annual[dataset].groupby(['calendar_year','unit_type','unit_id']).observation_count.sum().sort_index()
        expected=totals.set_index(['calendar_year','unit_type','unit_id']).observation_count.sort_index()
        pd.testing.assert_series_equal(actual,expected,check_names=False)
        annual_totals[dataset]=totals;outside[dataset]=excluded
    report={'periods':{},'excluded_outside_2020_2026':outside,'ranking':'Positive units only, separately by period/dataset/unit type; 100*(minimum rank-1)/(positive units-1); single positive unit=0.',
            'measurement':{'parking_corridors':'Not measured: Parking fields absent, not zero.','missing_genericid_display_pieces':'Preserved for tile/name compatibility; no analysis-unit rank; gray #999999.','zeros':'Retained, percentile null, zero color #44ce1b; frontend may omit empty sections.'},
            'coverage':json.loads((folder/'summary.json').read_text()).get('interpretation'),
            'source_date_ranges':{d:{k:v for k,v in json.loads((folder/'summary.json').read_text())[d].items() if 'date_' in k} for d in annual}}
    for start in range(2020,2027):
        tables={unit:{'fields':list(t['fields']),'rows':{k:list(row) for k,row in t['rows'].items()}} for unit,t in template.items()}
        period_report={}
        for dataset,prefix in [('crashes','Crash'),('parking','Parking'),('311','Service')]:
            data=annual[dataset];period=data[data.calendar_year.ge(start)]
            expected=annual_totals[dataset];expected=expected[expected.calendar_year.ge(start)]
            period_report[dataset]={}
            for unit,table in tables.items():
                if dataset=='parking' and unit=='CorridorID':
                    assert not any(f.startswith('Parking') for f in table['fields'])
                    continue
                fields=table['fields'];rows=table['rows']
                count_field='CrashCount' if prefix=='Crash' else prefix+'Total'
                dynamic_counts=['CrashCount'] if dataset=='crashes' else [f for f in fields if f.startswith(prefix) and f not in [prefix+'Total',prefix+'PercentileLabel',prefix+'Percentile',prefix+'Color']]
                for field in [prefix+'Percentile',prefix+'Color']:
                    if field not in fields:
                        fields.append(field)
                        for row in rows.values():row.append(None)
                indices={name:i for i,name in enumerate(fields)}
                for row in rows.values():
                    for field in dynamic_counts+[count_field]:row[indices[field]]=0
                values=period.loc[period.unit_type.eq(unit)].groupby(['unit_id','field']).observation_count.sum()
                for (key,field),n in values.items():
                    assert key in rows and not key.startswith('missing:')
                    assert field in dynamic_counts
                    rows[key][indices[field]]=int(n)
                units=[key for key in rows if not key.startswith('missing:')]
                totals=pd.Series({key:sum(rows[key][indices[f]] for f in dynamic_counts) for key in units},dtype='int64')
                source_totals=expected.loc[expected.unit_type.eq(unit)].groupby('unit_id').observation_count.sum()
                pd.testing.assert_series_equal(totals.sort_index(),source_totals.reindex(totals.index,fill_value=0).sort_index(),check_names=False)
                positive=totals[totals.gt(0)]
                ranks=100*(positive.rank(method='min')-1)/(len(positive)-1) if len(positive)>1 else positive*0.0
                for key,row in rows.items():
                    n=int(totals.get(key,0));row[indices[count_field]]=n
                    percentile=float(ranks[key]) if n else None
                    row[indices[prefix+'Percentile']]=percentile
                    row[indices[prefix+'PercentileLabel']]=f'{percentile:.2f}' if n else ('Not ranked (0 crashes)' if dataset=='crashes' else 'Not ranked (0 counts)')
                    row[indices[prefix+'Color']]='#999999' if key.startswith('missing:') else '#44ce1b' if not n else '#e51f1f' if percentile>=75 else '#f2a134' if percentile>=50 else '#f7e379' if percentile>=25 else '#bbdb44'
                period_report[dataset][unit]={'total':int(totals.sum()),'units':len(units),'positive_units':len(positive),'zero_units':int(totals.eq(0).sum()),'reconciliation':'Passed at every unit, against annual totals and categories'}
        filename=f'tooltip-lookups-{start}-2026.json.gz';path=assets/filename
        with path.open('wb') as raw:
            with gzip.GzipFile(filename='',fileobj=raw,mode='wb',compresslevel=6,mtime=0) as stream:
                stream.write(json.dumps(tables,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode())
        # Roundtrip validates the stored asset, not only the in-memory calculations.
        saved=json.load(gzip.open(path,'rt'))
        assert saved==tables
        report['periods'][str(start)]={'filename':filename,'bytes':path.stat().st_size,'end_year':2026,'datasets':period_report}
        print(start,path.stat().st_size,{d:sum(v['total'] for v in u.values()) for d,u in period_report.items()},flush=True)
    (assets/'period-lookups-manifest.json').write_text(json.dumps(report,indent=2)+'\n')
    return report
