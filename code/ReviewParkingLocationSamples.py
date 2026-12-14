# Retrieve small location samples for review, without assigning violations.
# Run from the workspace: .venv-1/bin/python -B DataScienceCapstone/code/ReviewParkingLocationSamples.py
# Existing saved counts and samples are reused without downloading them again.
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import pandas as pd
import requests
from ParkingTest import API_URL, DATASET_ID
codes=[9,45,48,49,50,51,52]
fields=['summons_number','violation_code','house_number','street_name','intersecting_street',
        'violation_location','violation_precinct','violation_county','issuer_precinct']
folder=Path(__file__).resolve().parent / 'parking_samples' / f'FY2027_{DATASET_ID}'
folder.mkdir(parents=True,exist_ok=True)
countfile=folder/'new_code_observation_counts.csv'
if countfile.exists():
 counts=pd.read_csv(countfile,dtype=str,keep_default_na=False)
else:
 parameters={'$select':'violation_code,count(*) as observations',
             '$where':'violation_code in (9,45,48,49,50,51,52)','$group':'violation_code'}
 r=requests.get(API_URL,params=parameters,timeout=90);r.raise_for_status()
 counts=pd.DataFrame(r.json());counts.violation_code=counts.violation_code.astype(int)
 counts.sort_values('violation_code').to_csv(countfile,index=False)
print('POPULATION COUNTS\n'+counts.to_string(index=False),flush=True)

def fetch(code):
 path=folder/f'code_{code}_sample.csv'
 if path.exists():return code,pd.read_csv(path,dtype=str,keep_default_na=False),False
 params={'$select':','.join(fields),'$where':f'violation_code = {code}','$limit':1000}
 r=requests.get(API_URL,params=params,timeout=90);r.raise_for_status();rows=r.json()
 assert isinstance(rows,list) and len(rows)<=1000
 data=pd.DataFrame(rows).reindex(columns=fields).fillna('')
 assert data.empty or data.violation_code.eq(str(code)).all()
 data.to_csv(path,index=False)
 return code,data,True
# Limit concurrent calls to keep the API workload small.
with ThreadPoolExecutor(max_workers=3) as pool: samples=list(pool.map(fetch,codes))
labels=['House number and street, no intersecting street','Street and intersecting street, no house number',
        'All three fields','Street name only','Missing street name']
results=[]
for code,raw,new in samples:
 data=raw.apply(lambda c:c.astype(str).str.strip());h=data.house_number.ne('');s=data.street_name.ne('');i=data.intersecting_street.ne('')
 groups=[h&s&~i,~h&s&i,h&s&i,~h&s&~i,~s]
 assert sum(int(g.sum()) for g in groups)==len(data)
 for label,g in zip(labels,groups):
  results.append({'violation_code':code,'sample_size':len(data),'combination':label,
                  'observations':int(g.sum()),'percent':100*g.sum()/len(data) if len(data) else 0})
 if code in [9,50,52]:
  print(f'\nCODE {code} EXAMPLES',flush=True)
  for label,g in zip(labels,groups):
   if g.any():print(label+'\n'+data.loc[g,['house_number','street_name','intersecting_street','violation_county']].head(2).to_string(index=False),flush=True)
report=pd.DataFrame(results);report.to_csv(folder/'location_combinations_by_code.csv',index=False)
print('\nCOMBINATIONS\n'+report.to_string(index=False),flush=True)
(folder/'sample_metadata.json').write_text(json.dumps({'dataset_id':DATASET_ID,'api':API_URL,
 'retrieved_utc':datetime.now(timezone.utc).isoformat(),'codes':codes,'selected_fields':fields,
 'limit_per_code':1000,'sampling':'First API-returned records per code; no randomization or ordering; not population estimates.',
 'geographic_classification':{'GenericID':[45,46,47,48,49,51],'NODEID':[9,50,52]},
 'count_query':'SELECT violation_code, count(*) WHERE violation_code in (9,45,48,49,50,51,52) GROUP BY violation_code',
 'sample_rows':{str(c):len(d) for c,d,n in samples},
 'missing_definition':'Missing/null or whitespace-only; populated strings are not validated as real addresses.'},indent=2)+'\n')
