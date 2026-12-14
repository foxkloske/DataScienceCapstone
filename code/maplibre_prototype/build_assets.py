"""Build display-only PMTiles from existing production files; no assignments/builds."""
from pathlib import Path
import gzip
import hashlib
import json
import mmap
import os
import re
import subprocess
import sys
import tempfile
import geopandas as gpd
import pandas as pd
from shapely.geometry import box
from pmtiles.reader import Reader, all_tiles

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
ASSETS = HERE / 'assets'
MIN_ZOOM, MAX_ZOOM = 7, 15


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def add_friction_totals(lookups):
    """Enrich display lookups from aggregates, ranking only positive-count units, just like crashes."""
    for identifier, table in lookups.items():
        fields, rows = table['fields'], table['rows']
        for prefix in (['Parking', 'Service'] if identifier != 'CorridorID' else ['Service']):
            if prefix == 'Parking':
                frame = pd.read_csv(PROJECT/'parking_counts/combined'/f'{identifier.lower()}_parking_counts.csv', dtype={identifier:str})
                assert frame[identifier].is_unique
                columns = [c for c in frame if c.startswith('code_') and c.endswith('_count')]
                totals = frame[columns].sum(axis=1)
                assert totals.eq(frame['total_selected_violations']).all()
            else:
                frame = pd.read_csv(PROJECT/'311_counts/2020_present'/f'{identifier.lower()}_311_counts.csv', dtype={identifier:str})
                assert not frame.duplicated([identifier, 'complaint_type']).any()
                frame = frame.groupby(identifier, as_index=False)['observation_count'].sum()
                totals = frame['observation_count']
            values = dict(zip(frame[identifier], totals.astype(int)))
            # Missing-ID display pieces are not separate analysis units.
            units = [key for key in rows if not key.startswith('missing:')]
            assert set(values).issubset(set(units))
            counts = pd.Series({key:values.get(key, 0) for key in units})
            positive = counts[counts > 0]
            # Same positive-only distribution, minimum-rank ties, and single-unit
            # case as map.py's ranked_counts. Zero units remain in the lookup.
            ranks = 100*(positive.rank(method='min')-1)/(len(positive)-1) if len(positive)>1 else positive*0.0
            category_indices = [i for i,field in enumerate(fields) if field.startswith(prefix) and field not in {prefix+'Total',prefix+'PercentileLabel'}]
            for field in [prefix+'Total', prefix+'PercentileLabel']:
                if field not in fields:
                    fields.append(field)
                    for row in rows.values():row.append(None)
            for key,row in rows.items():
                total = int(values.get(key,0))
                assert sum(int(row[i] or 0) for i in category_indices)==total, (identifier,key,prefix)
                row[fields.index(prefix+'Total')] = total
                row[fields.index(prefix+'PercentileLabel')] = f'{ranks[key]:.2f}' if total > 0 else 'Not ranked (0 counts)'
    return lookups


def shared_lookups():
    # Retain the exact existing lookup tables, including per-piece name variants.
    # Read the JSON literal only; never import or execute map.py.
    with (PROJECT/'nyc_lion_map.html').open('rb') as stream, mmap.mmap(stream.fileno(),0,access=mmap.ACCESS_READ) as content:
        prefix=b'const mapTooltipTables = '
        start=content.find(prefix)
        if start<0:raise ValueError('Shared analytical lookup tables not found in existing HTML')
        start+=len(prefix);end=content.find(b'\n',start)
        payload=content[start:end].strip()
        if payload.endswith(b';'):payload=payload[:-1]
        lookups=json.loads(payload)
    add_friction_totals(lookups)
    with gzip.open(ASSETS/'tooltip-lookups.json.gz','wb',compresslevel=6) as target:
        target.write(json.dumps(lookups,separators=(',',':'),ensure_ascii=False).encode())
    return lookups


def counts(filename, identifier):
    frame=pd.read_csv(PROJECT/'crash_counts'/filename)
    assert frame[identifier].is_unique and 'CrashColor' in frame
    return frame.set_index(identifier)


def write_features(frame, path, identifiers=None):
    # Stable IDs distinguish retained geometry pieces even when SegmentID repeats.
    # Every analytical ID is also kept as a property in the vector tiles.
    ids=list(identifiers) if identifiers is not None else list(range(1,len(frame)+1))
    assert len(ids)==len(set(ids))==len(frame)
    with path.open('w') as target:
        for fid,feature in zip(ids,frame.iterfeatures(drop_id=True)):
            if feature['geometry'] is None:raise ValueError('Missing display geometry')
            feature['id']=int(fid);feature['properties']['PieceID']=int(fid)
            target.write(json.dumps(feature,separators=(',',':'),ensure_ascii=False)+'\n')
    return set(map(int,ids))


def proto_fields(data):
    # Small protobuf reader for the one required check: native feature IDs at
    # maximum zoom. Geometry decoding and analytical matching are not performed.
    pos=0
    def varint():
        nonlocal pos
        value=shift=0
        while True:
            byte=data[pos];pos+=1;value|=(byte&127)<<shift
            if byte<128:return value
            shift+=7
    while pos<len(data):
        tag=varint();field,wire=tag>>3,tag&7
        if wire==0:value=varint()
        elif wire==2:
            length=varint();value=data[pos:pos+length];pos+=length
        elif wire==1:value=data[pos:pos+8];pos+=8
        elif wire==5:value=data[pos:pos+4];pos+=4
        else:raise ValueError(f'Unsupported protobuf wire {wire}')
        yield field,wire,value


def verify_ids(path, expected):
    seen={name:set() for name in expected}
    with path.open('rb') as stream:
        def get_bytes(offset,length):stream.seek(offset);return stream.read(length)
        reader=Reader(get_bytes);header=reader.header();metadata=reader.metadata()
        for (z,x,y),data in all_tiles(get_bytes):
            if z!=MAX_ZOOM:continue
            if data[:2]==b'\x1f\x8b':data=gzip.decompress(data)
            for field,wire,layer in proto_fields(data):
                if field!=3 or wire!=2:continue
                name=None;features=[]
                for f,w,value in proto_fields(layer):
                    if f==1:name=value.decode()
                    elif f==2:features.append(value)
                if name not in seen:continue
                for feature in features:
                    for f,w,value in proto_fields(feature):
                        if f==1 and w==0:seen[name].add(value);break
    report={name:{'input_features':len(expected[name]),'maxzoom_unique_ids':len(seen[name]),
                  'missing_ids':len(expected[name]-seen[name])} for name in expected}
    missing={name:sorted(expected[name]-seen[name])[:12] for name in expected if expected[name]-seen[name]}
    if missing:raise ValueError(f'Maximum-zoom feature IDs missing: {missing}')
    return report,header,metadata


def main():
    ASSETS.mkdir(exist_ok=True)
    protected=[PROJECT/'map.py',PROJECT/'nyc_lion_map.html',
               PROJECT/'geographic_framework_ramps_v2/geographic_framework.gpkg',
               PROJECT/'geographic_framework/intersections.gpkg']
    protected += list((PROJECT/'crash_counts').glob('*crash_counts.csv'))
    before={str(p.relative_to(PROJECT)):digest(p) for p in protected}
    lookups=shared_lookups()
    columns=['SegmentID','GenericID','CorridorID','NodeIDFrom','NodeIDTo','AnalysisUnitType',
             'Carto_Display_Level','Street','SAFStreetName']
    roads=gpd.read_file(PROJECT/'geographic_framework_ramps_v2/geographic_framework.gpkg',
                        layer='retained_network',columns=columns).to_crs(4326)
    nodes=gpd.read_file(PROJECT/'geographic_framework/intersections.gpkg',layer='physical_intersections',
                        columns=['NODEID']).to_crs(4326)
    generic=counts('genericid_crash_counts.csv','GenericID')
    corridor=counts('corridor_crash_counts.csv','CorridorID')
    node=counts('node_crash_counts.csv','NODEID')
    is_corridor=roads.CorridorID.notna() & roads.CorridorID.ne('')
    roads['CrashColor']=roads.GenericID.map(generic.CrashColor)
    roads['CrashCount']=roads.GenericID.map(generic.crashes)
    roads.loc[is_corridor,'CrashColor']=roads.loc[is_corridor,'CorridorID'].map(corridor.CrashColor)
    roads.loc[is_corridor,'CrashCount']=roads.loc[is_corridor,'CorridorID'].map(corridor.crashes)
    roads['CrashColor']=roads.CrashColor.fillna('#999999')
    roads['CrashCount']=roads.CrashCount.astype('Int64')
    nodes['CrashColor']=nodes.NODEID.map(node.CrashColor)
    nodes['CrashCount']=nodes.NODEID.map(node.crashes).astype('Int64')
    assert nodes.CrashColor.notna().all()
    # Restore the existing NameVariant indices from the retained lookup, without
    # rebuilding any analytical table or changing its name policy.
    name_field=lookups['GenericID']['fields'].index('_Names')
    name_index={key:{tuple(pair):i for i,pair in enumerate(values[name_field])}
                for key,values in lookups['GenericID']['rows'].items()}
    variants=[]
    for row in roads.itertuples():
        if pd.notna(row.CorridorID) and row.CorridorID:
            variants.append(None);continue
        key=str(int(row.GenericID)) if pd.notna(row.GenericID) and row.GenericID>0 else 'missing:'+str(row.SegmentID or '').strip()
        pair=tuple(None if pd.isna(v) else v for v in [row.Street,row.SAFStreetName])
        variants.append(name_index[key][pair])
    roads['NameVariant']=pd.array(variants,dtype='Int64')
    fit_bounds=roads.total_bounds.tolist()
    roads=roads.drop(columns=['Street','SAFStreetName'])
    # IDs in string form retain their exact identity through vector-tile clients.
    for col in ['GenericID','NodeIDFrom','NodeIDTo']:
        roads[col]=roads[col].map(lambda v:str(int(v)) if pd.notna(v) else '')
    roads['CorridorID']=roads.CorridorID.fillna('')
    roads['Carto_Display_Level']=roads.Carto_Display_Level.fillna('').astype(str).str.strip()
    nodes['NODEID']=nodes.NODEID.map(lambda v:str(int(v)))
    layer_file=PROJECT/'lion/LION - Generic.lyr'
    strings=[m.group().decode('utf-16le') for m in re.finditer(rb'(?:[\x20-\x7e]\x00){5,}',layer_file.read_bytes())]
    query=[t for t in strings if re.fullmatch(r'SegmentTyp\s+in\s*\(.+\)',t,re.I)]
    if len(query)!=1:raise ValueError('Cannot read LION Generic definition query')
    background=gpd.read_file(PROJECT/'lion/lion.gdb',layer='lion',
        columns=['SegmentID','SegmentTyp','FeatureTyp'],where=query[0])
    retained_ids=set(roads.SegmentID.dropna().astype(str).str.strip())
    background=background.loc[background.FeatureTyp.str.strip().isin(['0','2','6','8','A','W','C'])
        & background.SegmentTyp.str.strip().ne('F')
        & ~background.SegmentID.astype(str).str.strip().isin(retained_ids)].copy()
    background=background.to_crs(32618)
    background.geometry=background.geometry.simplify(1,preserve_topology=True)
    background=background.to_crs(4326)
    land=gpd.read_file(PROJECT.parent.parent/'borough_boundaries/nybb.shp').to_crs(32618)
    west,south,east,north=land.total_bounds
    nav=gpd.GeoSeries([box(west-5000,south-5000,east+5000,north+5000)],crs=land.crs).to_crs(4326).total_bounds.tolist()
    land.geometry=land.geometry.simplify(1,preserve_topology=True)
    land=land.to_crs(4326)[['BoroCode','BoroName','geometry']]
    output=ASSETS/'nyc.pmtiles'
    executable=Path(sys.executable).parent/'tippecanoe'
    if not executable.exists():raise FileNotFoundError('Install requirements.txt in the existing venv first')
    expected={}
    with tempfile.TemporaryDirectory(prefix='maplibre_tiles_') as temp:
        files={name:Path(temp)/(name+'.geojsonseq') for name in ['roadways','intersections','lion_background','borough_land']}
        expected['roadways']=write_features(roads,files['roadways'])
        expected['intersections']=write_features(nodes,files['intersections'],nodes.NODEID.astype(int))
        expected['lion_background']=write_features(background,files['lion_background'])
        expected['borough_land']=write_features(land,files['borough_land'],land.BoroCode.astype(int))
        command=[str(executable),'-o',str(output),'-Z',str(MIN_ZOOM),'-z',str(MAX_ZOOM),
                 '--force','--read-parallel','--no-feature-limit','--no-tile-size-limit',
                 '--drop-rate=1','--base-zoom=7','--gamma=0','--no-line-simplification',
                 '--no-tiny-polygon-reduction','--preserve-input-order',
                 '--full-detail=16','--low-detail=14','--minimum-detail=14','--buffer=8']
        for name,path in files.items():command+=['-L',f'{name}:{path}']
        env=os.environ.copy();env['TIPPECANOE_MAX_THREADS']='4'
        print('Building four display layers with no density/size-based dropping.',flush=True)
        with (ASSETS/'tile-build.log').open('w') as log:
            subprocess.run(command,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
    print('Checking maximum-zoom feature ID coverage once.',flush=True)
    coverage,header,metadata=verify_ids(output,expected)
    config=dict(fitBounds=[[fit_bounds[0],fit_bounds[1]],[fit_bounds[2],fit_bounds[3]]],
                navigationBounds=[[nav[0],nav[1]],[nav[2],nav[3]]],minTileZoom=MIN_ZOOM,
                maxTileZoom=MAX_ZOOM,counts={name:len(ids) for name,ids in expected.items()},
                lookups='assets/tooltip-lookups.json.gz')
    (ASSETS/'config.json').write_text(json.dumps(config,separators=(',',':'))+'\n')
    assert all(digest(PROJECT/path)==sha for path,sha in before.items())
    report=dict(feature_coverage_at_maximum_zoom=coverage,header=header,
                protected_sha256=before,protected_files_unchanged=True,
                tippecanoe_version=subprocess.check_output([str(executable),'--version'],text=True,stderr=subprocess.STDOUT).strip(),
                tile_options=command[3:-8],lookup_unit_counts={k:len(v['rows']) for k,v in lookups.items()},
                assets={p.name:p.stat().st_size for p in ASSETS.iterdir() if p.is_file()})
    # Header enum fields are int subclasses and serialize as numbers.
    (ASSETS/'manifest.json').write_text(json.dumps(report,indent=2,default=lambda value:value.value)+'\n')
    print(json.dumps({'feature_coverage':coverage,'asset_bytes':report['assets']},indent=2),flush=True)


if __name__=='__main__':
    if sys.argv[1:] == ['--period-lookups-only']:
        from period_lookups import build_period_lookups
        build_period_lookups(PROJECT, ASSETS)
    elif sys.argv[1:] == ['--lookups-only']:
        tables=shared_lookups()
        print('Updated tooltip lookup only; no tile generation:', {k:len(v['rows']) for k,v in tables.items()})
    else:
        main()
