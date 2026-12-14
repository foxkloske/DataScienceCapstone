"""Authoritative physical intersection builder, using the retained v2 network.
Run BuildIntersections.py, or RunPipeline.py for geography + assignments + map.
No experimental output is an input. All original LION/v2 geometries stay unchanged.
"""
from pathlib import Path
from itertools import combinations
from collections import defaultdict,deque
import json
import re
import geopandas as gpd
import pandas as pd
from CrashCountProcessing import normalize_name
from PhysicalIntersectionDiscovery import discover_physical_pairs

folder=Path(__file__).resolve().parent
output=folder/'geographic_framework'
output.mkdir(exist_ok=True)
lookup=pd.read_csv(folder/'geographic_framework_ramps_v2'/'corridor_lookup.csv')
corridor_names=set(lookup.CorridorName.map(normalize_name))
ramp_hint=r'\b(?:ENTRANCE|EXIT|RAMP|EN|ET)\b'

def classify(name,rw,segment_type,cid=''):
    # Intersection scope is exactly the retained v2 roadway network. There are
    # no park/airport/driveway lists, exceptions, rectangles or NonPed restrictions.
    name=normalize_name(name);rw=str(rw).strip()
    if pd.notna(cid) and str(cid).strip():return 'Mainline','Approved CorridorID geometry'
    # RW_TYPE=2 alone is not a mainline rule. Independent streets retain
    # street eligibility, while explicit ramp attributes/names still take priority.
    if rw=='9' or segment_type=='E':return 'Ramp','Explicit RW_TYPE=9 / SegmentTyp=E'
    if re.search(ramp_hint,name) and rw in {'1','2','3','4'}:
        return 'Ramp','Explicit entrance/exit/ramp roadway name'
    if rw=='4':return 'Mainline','RW_TYPE=4 tunnel mainline, not an entrance/exit'
    if rw in {'1','3'} and re.search(r'\b(?:BRIDGE|TUNNEL)(?: (?:UPPER|LOWER|INNER|OUTER)(?: (?:LEVEL|ROADWAY|DECK))?)?(?: (?:NORTH|SOUTH|EAST|WEST)(?:BOUND)?)?$',name):
        return 'Mainline','Named bridge/tunnel mainline; street-named structures remain ordinary'
    if name in corridor_names or name in {'LINCOLN TUNNEL','HOLLAND TUNNEL'}:
        return 'Mainline','Named mainline facility'
    if rw in {'1','2','3'}:return 'Ordinary street','Independent street function; NonPed ignored'
    return 'Unresolved roadway role','Roadway function not established by applicable rules'

columns=['SegmentID','PhysicalID','GenericID','Street','SpecAddr','FeatureTyp','RB_Layer',
 'RW_TYPE','SegmentTyp','NonPed','TrafDir','NodeIDFrom','NodeIDTo','NodeLevelF','NodeLevelT','LBoro']
retained=gpd.read_file(folder/'geographic_framework_ramps_v2'/'geographic_framework.gpkg',layer='retained_network',columns=columns+['CorridorID'])
def add_roles(table):
    table=table.copy()
    table['NameKey']=table.Street.fillna('').map(normalize_name)
    table['RWCode']=table.RW_TYPE.fillna('').str.strip()
    classification=[classify(row.Street,row.RWCode,row.SegmentTyp,getattr(row,'CorridorID','')) for row in table.itertuples()]
    table[['Role','RoleReason']]=pd.DataFrame(classification,index=table.index)
    # Do not let conflicting street-name records turn one geometry into two roles.
    conflicts=table.groupby('SegmentID').Role.nunique()
    conflict_ids=set(conflicts[conflicts.gt(1)].index)
    table.loc[table.SegmentID.isin(conflict_ids),['Role','RoleReason']]=['Unresolved roadway role','Conflicting functional roles among records of one SegmentID']
    return table
retained=add_roles(retained)

node_points=gpd.read_file(folder/'lion'/'lion.gdb',layer='node',columns=['NODEID','VIntersect'])
virtual=node_points.set_index('NODEID').VIntersect.fillna('')
ends=[]
for node,level,end in [('NodeIDFrom','NodeLevelF','F'),('NodeIDTo','NodeLevelT','T')]:
    table=retained[['SegmentID','GenericID','PhysicalID','Street','NameKey','Role','RoleReason','RWCode','SegmentTyp','NonPed',node,level]].rename(columns={node:'NODEID',level:'Level'}).copy()
    table['NODEID']=pd.to_numeric(table.NODEID,errors='coerce')
    table['Level']=table.Level.fillna('').str.strip();table['End']=end
    ends.append(table)
ends=pd.concat(ends,ignore_index=True).dropna(subset=['NODEID'])
ends.NODEID=ends.NODEID.astype(int)
ends=ends.drop_duplicates(['NODEID','SegmentID','NameKey','Role','Level','End'])
roles={'Ordinary street','Ramp'}
qualified=[];pending=[];rejected=[]
for node,group in ends.groupby('NODEID',sort=False):
    for a,b in combinations(group.itertuples(index=False),2):
        if a.SegmentID==b.SegmentID:continue
        record={'NODEID':node,'SegmentIDA':a.SegmentID,'SegmentIDB':b.SegmentID,
         'GenericIDA':a.GenericID,'GenericIDB':b.GenericID,'StreetA':a.Street,'StreetB':b.Street,
         'NormalizedNameA':a.NameKey,'NormalizedNameB':b.NameKey,
         'RoleA':a.Role,'RoleB':b.Role,'LevelA':a.Level,'LevelB':b.Level}
        pair_roles={a.Role,b.Role}
        if not a.NameKey or not b.NameKey:continue
        same_physical=pd.notna(a.PhysicalID) and a.PhysicalID>0 and a.PhysicalID==b.PhysicalID
        same_unit=pd.notna(a.GenericID) and a.GenericID>0 and a.GenericID==b.GenericID
        if same_physical or same_unit or (a.NameKey==b.NameKey and 'Ramp' not in pair_roles):
            continue
        # Access roads and mainline interchanges are decided exclusions, not
        # missing-level cases. Uncertain functions are kept as an explicit queue.
        if not pair_roles<=roles:
            if 'Unresolved roadway role' in pair_roles and pair_roles<={'Unresolved roadway role','Ordinary street','Ramp'}:
                record['Decision']='Unresolved roadway function';pending.append(record)
            continue
        if 'Ordinary street' not in pair_roles:continue
        known_a=bool(re.fullmatch('[A-Z]',a.Level));known_b=bool(re.fullmatch('[A-Z]',b.Level))
        if known_a and known_b and a.Level!=b.Level:
            record['Decision']='Rejected known level conflict';rejected.append(record)
        elif known_a and known_b and virtual.get(node,'')!='VirtualIntersection':
            record['Decision']='Qualified compatible retained endpoints'
            record['PhysicalLevel']=a.Level
            record['EvidenceMethod']='known compatible retained endpoints'
            qualified.append(record)
        else:
            record['Decision']='Physical verification required: unknown levels or virtual flag'
            pending.append(record)
print('Function-based endpoint evaluation complete',flush=True)
pending=pd.DataFrame(pending).drop_duplicates()
qualified=pd.DataFrame(qualified).drop_duplicates()
rejected=pd.DataFrame(rejected).drop_duplicates()
# Only unresolved connectivity with known eligible roles may be recovered.
pairs=pending[pending.RoleA.isin(roles)&pending.RoleB.isin(roles)].copy()
source=gpd.read_file(folder/'lion'/'lion.gdb',layer='lion',columns=columns)
source=add_roles(source[source.SpecAddr.fillna('').str.strip().eq('')])
source['EvidenceRole']=source.Role
# Keep representation-only rows for association. They are not vehicular witnesses.
association_source=source.copy()
faux_source=source[source.FeatureTyp.eq('0')&source.SegmentTyp.eq('F')&source.GenericID.gt(0)].copy()
source=source[source.FeatureTyp.eq('0')&source.EvidenceRole.isin(roles)&~source.TrafDir.fillna('').str.strip().isin(['P',''])].copy()
for col in ['NodeIDFrom','NodeIDTo']:
    source[col]=pd.to_numeric(source[col],errors='coerce').astype('Int64')
    faux_source[col]=pd.to_numeric(faux_source[col],errors='coerce').astype('Int64')

# Index genuine physical endpoint witnesses by (node, name, function, level).
# A positive PhysicalID and physical representation are mandatory. No generic
# or faux geometry is accepted as a physical connection by itself.
physical=source[source.RB_Layer.isin(['R','B']) & source.PhysicalID.gt(0) &
                source.SegmentTyp.isin(['R','S','U','B','E','T','C'])]
witnesses=defaultdict(list)
for row in physical.itertuples():
    for node,level,end in [(row.NodeIDFrom,row.NodeLevelF,'F'),(row.NodeIDTo,row.NodeLevelT,'T')]:
        level=str(level).strip()
        if pd.notna(node) and re.fullmatch('[A-Z]',level):
            key=(int(node),row.NameKey,row.EvidenceRole,level)
            evidence=(str(row.SegmentID),int(row.PhysicalID),str(row.RWCode),end)
            if evidence not in witnesses[key]:witnesses[key].append(evidence)

# Faux edges establish the explicit relation from a generic node to roadbed
# nodes. Restrict each traversal to the retained street's own GenericID/name,
# and enforce every known level constraint along that nonphysical chain.
faux=faux_source
graph=defaultdict(lambda:defaultdict(list))
for row in faux.itertuples():
    lf=str(row.NodeLevelF).strip();lt=str(row.NodeLevelT).strip()
    known = {level for level in [lf,lt] if re.fullmatch('[A-Z]',level)}
    if len(known)>1:continue
    constraint = next(iter(known)) if known else None
    if pd.isna(row.NodeIDFrom) or pd.isna(row.NodeIDTo):continue
    key=(int(row.GenericID),row.NameKey)
    n1=int(row.NodeIDFrom);n2=int(row.NodeIDTo)
    graph[key][n1].append((n2,constraint,str(row.SegmentID),'Faux'))
    graph[key][n2].append((n1,constraint,str(row.SegmentID),'Faux'))

# PhysicalID can span several granular SegmentIDs, including pieces on either
# side of an imaginary generic centerline. Extend only the SAME named physical
# stretch associated with the retained GenericID. Never walk the whole street.
identity_pids=defaultdict(set)
physical_rows=defaultdict(list)
for row in physical.itertuples():
    physical_rows[(int(row.PhysicalID),row.NameKey)].append(row)
    if pd.notna(row.GenericID) and row.GenericID>0:
        identity_pids[(int(row.GenericID),row.NameKey)].add(int(row.PhysicalID))
for key,pids in identity_pids.items():
    for pid in pids:
        for row in physical_rows[(pid,key[1])]:
            lf=str(row.NodeLevelF).strip();lt=str(row.NodeLevelT).strip()
            if not re.fullmatch('[A-Z]',lf) or lf!=lt:continue
            if pd.isna(row.NodeIDFrom) or pd.isna(row.NodeIDTo):continue
            n1=int(row.NodeIDFrom);n2=int(row.NodeIDTo)
            graph[key][n1].append((n2,lf,str(row.SegmentID),'PhysicalID'))
            graph[key][n2].append((n1,lf,str(row.SegmentID),'PhysicalID'))
physical_names=defaultdict(set)
for node,name,role,level in witnesses:
    physical_names[(node,level)].add(name)

def generic_number(value):
    try:return int(float(value)) if value!='' else None
    except (ValueError,TypeError):return None

cache={}
def reachable(node,gid,name):
    key=(node,gid,name)
    if key in cache:return cache[key]
    found={(node,None):[]}
    todo=deque([(node,None,[])])
    adjacency=graph.get((gid,name),{})
    while todo:
        current,level,path=todo.popleft()
        # Do not walk past a physical junction to search another intersection.
        # A generic node in the median often has only its cross-street name;
        # the first roadbed endpoint supplies the actual two-street junction.
        levels=[level] if level else list('ABCDEFGHIJKLMNOPQRSTUVWXYZ')
        if any(name in physical_names[(current,l)] and len(physical_names[(current,l)])>1 for l in levels):
            continue
        for other,edge_level,sid,kind in adjacency.get(current,[]):
            if level is not None and edge_level is not None and edge_level!=level:continue
            next_level = level or edge_level
            state=(other,next_level)
            if state not in found:
                found[state]=path+[(sid,kind)]
                todo.append((other,next_level,path+[(sid,kind)]))
    cache[key]=found
    return found

recoveries=[]
for row in pairs.itertuples():
    # A known incompatible generic endpoint level is never overridden by proof
    # of some other nearby connection. No spatial-nearest or distance heuristic.
    la=str(row.LevelA);lb=str(row.LevelB)
    known_a=bool(re.fullmatch('[A-Z]',la));known_b=bool(re.fullmatch('[A-Z]',lb))
    if known_a and known_b and la!=lb:continue
    # Explore each side's explicit faux chain; zero-hop direct witnesses also
    # qualify when the original physical endpoints share the generic NODEID.
    sites=[]
    for label,gid,name in [('A',generic_number(row.GenericIDA),row.NormalizedNameA),
                           ('B',generic_number(row.GenericIDB),row.NormalizedNameB)]:
        for (node,level),path in reachable(row.NODEID,gid,name).items():
            levels=[level] if level else list('ABCDEFGHIJKLMNOPQRSTUVWXYZ')
            for physical_level in levels:
                if known_a and la!=physical_level:continue
                if known_b and lb!=physical_level:continue
                left=witnesses.get((node,row.NormalizedNameA,row.RoleA,physical_level),[])
                right=witnesses.get((node,row.NormalizedNameB,row.RoleB,physical_level),[])
                for l in left:
                    for r in right:
                        # Different names on the identical physical piece can be
                        # address aliases rather than two connected roadways.
                        if l[0]==r[0] or l[1]==r[1]:continue
                        sites.append((node,physical_level,label,path,l,r))
    # Keep all distinct witnesses; choose no arbitrary nearest geometry.
    seen=set()
    for node,level,side,path,left,right in sites:
        signature=(node,level,left[0],right[0],tuple(path))
        if signature in seen:continue
        seen.add(signature)
        record={k:getattr(row,k) for k in pairs.columns}
        record.update({'PhysicalNODEID':node,'PhysicalLevel':level,
         'PhysicalSegmentIDA':left[0],'PhysicalIDA':left[1],
         'PhysicalSegmentIDB':right[0],'PhysicalIDB':right[1],
         'TopologyPathSide':side,'TopologyPathSegmentIDsJSON':json.dumps([p[0] for p in path]),
         'PathKindsJSON':json.dumps([p[1] for p in path]),
         'FauxPathSegmentIDsJSON':json.dumps([p[0] for p in path if p[1]=='Faux']),
         'EvidenceMethod':('identifier-linked physical stretch + compatible roadbeds' if any(p[1]=='PhysicalID' for p in path) else 'explicit faux chain + compatible physical roadbeds') if path else 'shared physical endpoint',
         'OriginalUnresolvedReason':row.Decision,'Decision':'Recovered physical connection'})
        recoveries.append(record)

# Build nodes from qualifying pairs, not the union of names at a shared NODEID.
recovered=pd.DataFrame(recoveries).drop_duplicates()
all_qualified=pd.concat([qualified,recovered],ignore_index=True).drop_duplicates()
base_qualified=all_qualified.copy()
base_nodes=set(all_qualified.NODEID)
physical_additions,association_audit=discover_physical_pairs(retained,association_source,physical)
if not physical_additions.empty:
    all_qualified=pd.concat([all_qualified,physical_additions],ignore_index=True).drop_duplicates()
# Existing qualifying evidence is regenerated, never replaced by the new discovery.
# Previous files are regression references only, not data used to create matches.
def evidence_signature(table,cols):
    def canonical(value):
        if pd.isna(value):return ''
        text=str(value)
        return re.sub(r'\.0+$','',text) if re.fullmatch(r'-?\d+\.0+',text) else text
    return {tuple(canonical(v) for v in row) for row in table[cols].itertuples(index=False,name=None)}
previous_pair_file=output/'qualifying_roadway_pairs.csv'
if previous_pair_file.exists():
    previous_pairs=pd.read_csv(previous_pair_file,dtype=str,keep_default_na=False)
    # Compare final regenerated evidence, including physical-first discoveries
    # on subsequent builds. A different valid association path is not a lost
    # connection; retain the node/unit/physical-witness evidence contract.
    path_columns={'TopologyPathSide','TopologyPathSegmentIDsJSON','PathKindsJSON','FauxPathSegmentIDsJSON','AssociationSide'}
    common_columns=[c for c in previous_pairs.columns if c not in path_columns]
    assert set(common_columns)<=set(all_qualified.columns), 'Existing evidence schema unexpectedly changed'
    assert evidence_signature(previous_pairs,common_columns)<=evidence_signature(all_qualified,common_columns), 'Existing qualifying evidence lost'
print(f'Physical-first discovery: {len(physical_additions):,} associated unit-pair evidence rows',flush=True)

def pair_key(row):
    return int(row.NODEID),tuple(sorted([(str(row.SegmentIDA),row.NormalizedNameA),(str(row.SegmentIDB),row.NormalizedNameB)]))
resolved_keys={pair_key(row) for row in all_qualified.itertuples()}
remaining=pending[~pending.apply(lambda row:pair_key(row) in resolved_keys,axis=1)].copy()
pending_counts=remaining.groupby('NODEID').size()
new_rows=[]
for node,g in all_qualified.groupby('NODEID'):
    names=set(g.StreetA)|set(g.StreetB)
    namepairs={tuple(sorted([row.NormalizedNameA,row.NormalizedNameB]))+(row.PhysicalLevel,) for row in g.itertuples()}
    new_rows.append({'NODEID':node,'IntersectingStreets':'; '.join(sorted(names)),
      'StreetNameCount':len(names),'QualifyingPairCount':len({pair_key(row) for row in g.itertuples()}),
      'QualifyingLevels':'; '.join(sorted(set(g.PhysicalLevel))),
      'AcceptedNamePairsJSON':json.dumps(sorted(namepairs)),
      'UnresolvedPairCount':int(pending_counts.get(node,0))})
intersections=node_points.merge(pd.DataFrame(new_rows),on='NODEID',how='inner',validate='one_to_one')
new_ids=set(intersections.NODEID)
unresolved_ids=set(remaining.NODEID)-new_ids
assert intersections.NODEID.is_unique
assert (all_qualified.RoleA.eq('Ordinary street') | all_qualified.RoleB.eq('Ordinary street')).all()
assert all_qualified.RoleA.isin(roles).all() and all_qualified.RoleB.isin(roles).all()
for row in all_qualified.itertuples():
    if re.fullmatch('[A-Z]',str(row.LevelA)):assert row.LevelA==row.PhysicalLevel
    if re.fullmatch('[A-Z]',str(row.LevelB)):assert row.LevelB==row.PhysicalLevel
assert not {pair_key(row) for row in rejected.itertuples()} & resolved_keys
assert not {12364,10180,10470}&new_ids
for node in [14593,14535,15165,71636,91893,28331]:assert node in new_ids
assert set(intersections.loc[intersections.NODEID.eq(14593),'IntersectingStreets'].iloc[0].split('; '))=={'3 AVENUE','24 STREET'}
# Unambiguous generic IDs deduplicate separate carriageways at the node level.
# Missing/ambiguous associations remain evidence-only reports, never new IDs.
site=lambda frame:set(zip(frame.PhysicalNODEID,frame.PhysicalLevel))
mapped_sites=site(association_audit[association_audit.AssociationStatus.eq('Mapped uniquely')])
scope_sites=site(association_audit[association_audit.RetainedUnitScopeEstablished])
problem_sites=site(association_audit[association_audit.RetainedUnitScopeEstablished & ~association_audit.AssociationStatus.eq('Mapped uniquely')])
unknown_scope_sites=site(association_audit[~association_audit.RetainedUnitScopeEstablished])-scope_sites
unassociated_sites=problem_sites-mapped_sites
association_audit.to_csv(output/'physical_junction_associations.csv',index=False)
association_audit[~association_audit.AssociationStatus.eq('Mapped uniquely')].to_csv(output/'unassociated_physical_junctions.csv',index=False)
# Publish each completed file atomically. Previous versions are not read or changed.
temporary=output/'intersections.build.gpkg'
if temporary.exists():temporary.unlink()
intersections.to_file(temporary,layer='physical_intersections',driver='GPKG')
assert gpd.read_file(temporary,read_geometry=False).NODEID.nunique()==len(intersections)
temporary.replace(output/'intersections.gpkg')
for filename,table in [('qualifying_roadway_pairs.csv',all_qualified),
 ('physical_roadbed_evidence.csv',pd.concat([recovered,physical_additions],ignore_index=True)),('unresolved_roadway_pairs.csv',remaining)]:
    temp=output/(filename+'.tmp')
    table.to_csv(temp,index=False);temp.replace(output/filename)
summary={'intersection_count':len(intersections),
 'withheld_unresolved_nodes':len(unresolved_ids),
 'retained_nodes_with_other_unresolved_pairs':len(set(remaining.NODEID)&new_ids),
 'physical_roadbed_verified_nodes':int(pd.concat([recovered,physical_additions],ignore_index=True).NODEID.nunique()),
 'version':'retained-v2-generic-and-physical-discovery', 'builder':'BuildIntersections.py',
 'street_framework':'geographic_framework_ramps_v2/geographic_framework.gpkg',
 'additional_intersections_from_physical_discovery':len(new_ids-base_nodes),
 'verified_physical_junctions_without_unambiguous_generic_node':len(unassociated_sites),
 'physical_junctions_with_partially_unassociated_pairs':len(problem_sites & mapped_sites),
 'physical_junctions_with_unresolved_retained_unit_linkage':len(unknown_scope_sites),
 'physical_junctions_mapped_to_generic_nodes':len(mapped_sites),
 'existing_qualifying_evidence_preserved':True,
 'location_name_exclusions':False,'NonPed_restriction':False,
 'method':'Ordinary/ordinary distinct streets or ramp/ordinary; compatible known levels, otherwise verified physical roadbeds and bounded topology links. No mainline interchanges, continuations, or known grade conflicts.'}
(output/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
print(json.dumps(summary,indent=2),flush=True)
