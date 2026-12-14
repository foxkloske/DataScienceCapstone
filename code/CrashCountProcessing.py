"""Authoritative crash processing: v2 geography and approved staged assignment.
Run CrashTest.py; this module creates no map. Production entry points are
load_processed_network, assign_crashes, and save_production_results.
"""
from pathlib import Path
from collections import defaultdict
from functools import lru_cache
import json
import re
import time
import unicodedata

import geopandas as gpd
import numpy as np
import pandas as pd
import requests

FOLDER = Path(__file__).resolve().parent
OUTPUT = FOLDER / "crash_counts"
API = "https://data.cityofnewyork.us/resource/h9gi-nx95.json"
BOROUGHS = {"MANHATTAN": 1, "BRONX": 2, "BROOKLYN": 3, "QUEENS": 4, "STATEN ISLAND": 5}
# Whole-word replacements preserve street numbers and directional distinctions.
WORDS = {
    "ST": "STREET", "AVE": "AVENUE", "AV": "AVENUE", "BLVD": "BOULEVARD",
    "BL": "BOULEVARD", "RD": "ROAD", "DR": "DRIVE", "PKWY": "PARKWAY",
    "PKY": "PARKWAY", "PWAY": "PARKWAY", "EXPY": "EXPRESSWAY",
    "EXPWY": "EXPRESSWAY", "EXP": "EXPRESSWAY", "HWY": "HIGHWAY",
    "PL": "PLACE", "CT": "COURT", "TER": "TERRACE", "TERR": "TERRACE",
    "LN": "LANE", "SQ": "SQUARE", "CIR": "CIRCLE", "BR": "BRIDGE",
    "BRG": "BRIDGE", "BRDG": "BRIDGE", "EXT": "EXTENSION", "EXTN": "EXTENSION",
    "PLZ": "PLAZA", "TPKE": "TURNPIKE", "CONC": "CONCOURSE", "VLG": "VILLAGE",
    "BWAY": "BROADWAY", "N": "NORTH", "S": "SOUTH", "E": "EAST", "W": "WEST",
    "NB": "NORTHBOUND", "SB": "SOUTHBOUND", "EB": "EASTBOUND", "WB": "WESTBOUND"
}

@lru_cache(maxsize=None)
def normalize_name(value):
    """Standardize names on both sides of a match; do not guess misspellings."""
    text = unicodedata.normalize("NFKD", str(value)).upper()
    text = re.sub(r"\b(\d+)(ST|ND|RD|TH)\b", r"\1", text)
    text = re.sub(r"[^A-Z0-9 ]", " ", text)
    return " ".join(str(int(t)) if t.isdigit() else WORDS.get(t, t) for t in text.split())


def api_get(params):
    # Retry transient network/server failures, but never quietly accept errors.
    for attempt in range(4):
        try:
            response = requests.get(API, params=params, timeout=180)
            response.raise_for_status()
            return response.json()
        except requests.RequestException:
            if attempt == 3:
                raise
            time.sleep(2 * (attempt + 1))


def load_crashes():
    """Download every 2020-onward row once; subsequent runs use the snapshot."""
    OUTPUT.mkdir(exist_ok=True)
    cache = OUTPUT / "crashes_2020_onward_snapshot.csv"
    fields = ["collision_id", "crash_date", "borough", "zip_code", "on_street_name",
              "off_street_name", "cross_street_name", "latitude", "longitude"]
    if cache.exists():
        data = pd.read_csv(cache, dtype=str, keep_default_na=False)
        print(f"Using saved snapshot: {len(data):,} crashes", flush=True)
    else:
        where = "crash_date >= '2020-01-01T00:00:00'"
        expected = int(api_get({"$select": "count(*) as n", "$where": where})[0]["n"])
        records = []
        last_id = -1
        # collision_id is unique and numeric. Keyset paging avoids duplicate rows
        # that can arise when offset pages shift while the live dataset changes.
        while True:
            page = api_get({"$select": ",".join(fields),
                            "$where": where + f" AND collision_id > {last_id}",
                            "$order": "collision_id ASC", "$limit": 50000})
            if not page:
                break
            records.extend(page)
            last_id = int(page[-1]["collision_id"])
            print(f"Downloaded {len(records):,} / approximately {expected:,}", flush=True)
        data = pd.DataFrame(records).reindex(columns=fields).fillna("")
        data.to_csv(cache, index=False)
        (OUTPUT / "snapshot_metadata.json").write_text(json.dumps({
            "retrieved_at_utc": pd.Timestamp.now(tz="UTC").isoformat(),
            "api": API, "where": where, "pre_download_count": expected,
            "downloaded_rows": len(data),
            "note": "Live API pages are not an atomic snapshot; subsequent runs reuse this file."
        }, indent=2))
    assert data.collision_id.is_unique, "Duplicate collision IDs in snapshot"
    assert pd.to_datetime(data.crash_date).ge(pd.Timestamp("2020-01-01")).all()
    # IMPORTANT: NYC's API names are reversed relative to the displayed labels.
    # Rename to unambiguous working names immediately, then use those below.
    data = data.rename(columns={"off_street_name": "cross_street",
                                "cross_street_name": "street_address",
                                "on_street_name": "on_street"})
    for name in ["on_street", "cross_street", "street_address"]:
        data[name] = data[name].fillna("").str.strip()
    for name in ["latitude", "longitude"]:
        data[name] = pd.to_numeric(data[name], errors="coerce")
    data["valid_coordinates"] = (
        data.latitude.between(-90, 90) & data.longitude.between(-180, 180)
        & data.latitude.ne(0) & data.longitude.ne(0)
    )
    data["borough_code"] = data.borough.str.strip().str.upper().map(BOROUGHS)
    # np.select takes the FIRST true rule, making categories mutually exclusive.
    data["category"] = np.select([
        data.cross_street.ne(""), data.street_address.ne(""), data.on_street.ne("")
    ], ["Intersection", "Street address", "Street only"], default="No street information")
    return data


def load_processed_network():
    """Load retained geometries; never rebuild candidates from unfiltered LION."""
    node_file = FOLDER / "geographic_framework" / "intersections.gpkg"
    pair_file = FOLDER / "geographic_framework" / "qualifying_roadway_pairs.csv"
    corridor_folder = FOLDER / "corridors"
    for path in [node_file, pair_file, corridor_folder / "lion_corridor_segments.gpkg"]:
        if not path.exists():
            raise FileNotFoundError(f"Required processed dataset missing: {path}")
    nodes = gpd.read_file(node_file, layer="physical_intersections")
    corridor_rows = gpd.read_file(corridor_folder / "lion_corridor_segments.gpkg")
    lookup = pd.read_csv(corridor_folder / "corridor_lookup.csv", dtype=str)

    # Existing CrashCount columns are old outputs, NOT inputs to assignment.
    nodes = nodes.drop(columns=["CrashCount"], errors="ignore")
    assert nodes.NODEID.is_unique
    assert lookup.CorridorID.is_unique and lookup.CorridorName.is_unique

    # Recreate the existing verified corridor-name/alias policy unchanged. The
    # original corridor records here provide name metadata, never candidate lines.
    aliases = gpd.read_file(FOLDER / "lion" / "lion.gdb", layer="altnames")
    alias_by_join = defaultdict(set)
    for row in aliases.itertuples():
        if pd.notna(row.Join_ID) and pd.notna(row.Street):
            alias_by_join[str(row.Join_ID).strip()].add(normalize_name(str(row.Street)))
    aliases_by_segment_name = defaultdict(set)
    corridor_names = defaultdict(set)
    approved = dict(zip(lookup.CorridorID, lookup.CorridorName))
    for cid, name in approved.items():
        corridor_names[cid].add(normalize_name(name))
    for row in corridor_rows.itertuples():
        key = (str(row.SegmentID).strip(), str(row.Street).strip())
        names = {normalize_name(str(row.Street))}
        if str(row.SpecAddr).strip() in ["", "A", "B", "C"]:
            names.update(alias_by_join.get(str(row.Join_ID).strip(), set()))
            if pd.notna(row.SAFStreetName) and str(row.SAFStreetName).strip():
                names.add(normalize_name(str(row.SAFStreetName)))
        names.discard("")
        aliases_by_segment_name[key].update(names)
        corridor_names[row.CorridorID].update(names)

    # Validate names on opposite sides of an ACTUAL qualifying roadway pair.
    # Never combine names from unrelated connections/levels at the same NODEID.
    pairs = pd.read_csv(pair_file, usecols=["NODEID","SegmentIDA","SegmentIDB","StreetA","StreetB"],
                        dtype={"SegmentIDA":str,"SegmentIDB":str}, keep_default_na=False)
    node_pairs = defaultdict(set)
    node_names = defaultdict(set)
    for row in pairs.itertuples():
        side_a = {normalize_name(row.StreetA)}
        side_b = {normalize_name(row.StreetB)}
        side_a.update(aliases_by_segment_name.get((row.SegmentIDA, row.StreetA.strip()), set()))
        side_b.update(aliases_by_segment_name.get((row.SegmentIDB, row.StreetB.strip()), set()))
        side_a.discard(""); side_b.discard("")
        node_pairs[int(row.NODEID)].add((frozenset(side_a),frozenset(side_b)))
        node_names[int(row.NODEID)].update(side_a | side_b)
    assert set(node_pairs) == set(nodes.NODEID)

    # Candidate lines remain exactly the role-partitioned approved v2 layers.
    package = FOLDER / "geographic_framework_ramps_v2" / "geographic_framework.gpkg"
    ordinary = gpd.read_file(package, layer="independent_streets")
    corridors = gpd.read_file(package, layer="corridor_segments")
    generic_names = defaultdict(set)
    for row in ordinary.itertuples():
        generic_names[int(row.GenericID)].add(normalize_name(row.Street))
    assert not corridors.RW_TYPE.str.strip().eq("9").any()
    assert ordinary.CorridorID.isna().all()
    assert corridors.CorridorID.nunique() == 54
    # Activate Table 1 approvals only for corridor crash-name validation. The
    # approved corridor geometries/names remain unchanged; Table 2/3 are not added.
    additions = json.loads((corridor_folder / "proposed_additional_corridor_names.json").read_text())
    for name, entry in additions["AdditionalCorridorNames"].items():
        assert all(normalize_name(raw) == name for raw in entry["ApprovedReportedNames"])
        corridor_names[entry["CorridorID"]].add(name)
    rules = json.loads((corridor_folder / "independent_ramp_matching_rules.json").read_text())
    nodes = nodes.to_crs(32618)
    ordinary = ordinary.to_crs(32618)
    corridors = corridors.to_crs(32618)
    for table in [nodes, ordinary, corridors]:
        assert not table.geometry.isna().any() and not table.geometry.is_empty.any()
    print(f"Candidates: {len(nodes):,} physical intersection nodes; {len(ordinary):,} independent pieces; "
          f"{len(corridors):,} non-ramp corridor pieces", flush=True)
    return {"nodes": nodes, "ordinary": ordinary, "corridors": corridors,
            "node_names": node_names, "node_pairs": node_pairs, "generic_names": generic_names,
            "corridor_names": corridor_names, "lookup": lookup, "ramp_rules": rules,
            "missing_generic_rows": 9}


def address_street_name(address):
    """Remove a leading house number; do NOT use address ranges in this algorithm.

    Accept ordinary, Queens hyphenated, suffixed, and fractional house numbers.
    A non-address in the OFF field remains unmatched rather than guessed.
    """
    text = str(address).strip().upper()
    match = re.fullmatch(r"\d+(?:\s*-\s*\d+)?[A-Z]?(?:\s+\d+/\d+)?\s+(.+)", text)
    return normalize_name(match.group(1)) if match else ""


def nearest_units(points, features, unit_id):
    """One nearest geometric unit, selected WITHOUT looking at names or boroughs.

    sjoin_nearest returns exact geometric ties. Multiple pieces of ONE GenericID
    or CorridorID are one unit, not ambiguous. Distinct tied units remain unresolved.
    There is no distance cutoff and no fallback to a second-nearest unit.
    """
    if points.empty or features.empty:
        return pd.DataFrame(columns=["CrashRow", unit_id, "distance_m", "nearest_unit_count"])
    candidates = features[[unit_id, "geometry"]].copy().reset_index(drop=True)
    joined = gpd.sjoin_nearest(points[["CrashRow", "geometry"]], candidates,
                               how="left", distance_col="distance_m")
    # The same unit may have overlapping or adjacent pieces. Deduplicate by unit.
    joined = joined.dropna(subset=[unit_id]).sort_values(["CrashRow", "distance_m", unit_id])
    joined = joined.drop_duplicates(["CrashRow", unit_id])
    joined["nearest_unit_count"] = joined.groupby("CrashRow")[unit_id].transform("nunique")
    # Keep one audit row. For a tie, this ID is only a display candidate; never
    # validate names or assign it, since choosing by names would violate nearest-first.
    return joined.drop_duplicates("CrashRow")[["CrashRow", unit_id, "distance_m", "nearest_unit_count"]]


def qualifying_pair_matches(on, cross, pairs):
    """Names must match opposite sides of one qualifying physical connection."""
    return bool(on and cross) and any(
        (on in left and cross in right) or (cross in left and on in right)
        for left,right in pairs
    )


def assign_crashes(crashes, network):
    """Recompute all stages from crash observations, never assignment CSVs.

    Stage order prevents double counting: intersections, addresses, corridors,
    then explicitly approved ramp/exit-name matching within 50 meters.
    """
    import shapely
    audit = crashes.copy()
    for name in ['assigned_nodeid', 'assigned_genericid']:
        audit[name] = pd.Series(pd.NA, index=audit.index, dtype='Int64')
    audit['assigned_corridorid'] = ''
    audit['status'] = 'unmatched'
    audit['reason'] = 'no eligible name/location match'
    audit['method'] = 'unassigned'
    audit['street_piece_role'] = ''
    audit['distance_m'] = np.nan
    audit['ambiguous'] = False
    audit['matching_corridorids'] = ''
    valid = audit.valid_coordinates
    points = gpd.GeoDataFrame({'CrashRow': audit.index[valid]},
        geometry=gpd.points_from_xy(audit.loc[valid, 'longitude'], audit.loc[valid, 'latitude']),
        crs=4326).to_crs(32618)
    # Preserve original crash-row indices for later spatial corridor/ramp lookup.
    points = points.set_index('CrashRow', drop=False)
    points.index.name = None

    # Preserve nearest-node-first selection; validate the two reported names
    # against a qualifying pair rather than the pooled names of this node.
    # Do not search another node if the nearest fails validation.
    node_points = points[points.CrashRow.isin(audit.index[audit.category.eq('Intersection')])]
    for row in nearest_units(node_points, network['nodes'], 'NODEID').itertuples(index=False):
        i = row.CrashRow
        if row.nearest_unit_count > 1:
            audit.at[i, 'ambiguous'] = True
            audit.at[i, 'reason'] = 'tied nearest NODEIDs'
            continue
        on = normalize_name(audit.at[i, 'on_street'])
        cross = normalize_name(audit.at[i, 'cross_street'])
        if qualifying_pair_matches(on, cross, network['node_pairs'].get(row.NODEID, ())):
            audit.at[i, 'assigned_nodeid'] = int(row.NODEID)
            audit.at[i, 'method'] = 'nearest physical node passed qualifying roadway-pair validation'
            audit.at[i, 'distance_m'] = row.distance_m

    # Existing address rule on v2 independent pieces only. No address ranges,
    # borough restriction, or second-nearest fallback is introduced.
    ordinary = network['ordinary']
    address_points = points[points.CrashRow.isin(audit.index[audit.category.eq('Street address')])]
    joined = gpd.sjoin_nearest(address_points, ordinary[['GenericID', 'SegmentID', 'RW_TYPE', 'geometry']],
                              how='left', distance_col='meters')
    for i, group in joined.groupby('CrashRow', sort=False):
        ids = group.GenericID.dropna().unique()
        if len(ids) != 1:
            audit.at[i, 'ambiguous'] = len(ids) > 1
            audit.at[i, 'reason'] = 'tied nearest GenericIDs' if len(ids) > 1 else 'no independent street'
            continue
        gid = int(ids[0])
        name = address_street_name(audit.at[i, 'street_address'])
        if name and name in network['generic_names'][gid]:
            audit.at[i, 'assigned_genericid'] = gid
            audit.at[i, 'method'] = 'address nearest-first on v2 independent network'
            audit.at[i, 'distance_m'] = float(group.meters.min())
            ramp = group.RW_TYPE.str.strip().eq('9')
            audit.at[i, 'street_piece_role'] = ('ramp' if ramp.all() else
                'non-ramp' if not ramp.any() else 'mixed nearest pieces')
    print('Intersection and address matching complete', flush=True)

    # Corridor experiment 3: name FIRST. A unique accepted name needs no
    # coordinates. Multiple name-matching corridors require spatial resolution.
    frozen = audit.assigned_nodeid.notna() | audit.assigned_genericid.notna()
    inverse = defaultdict(set)
    for cid, names in network['corridor_names'].items():
        for name in names:
            if name: inverse[name].add(cid)
    normalized = audit.on_street.map(normalize_name)
    eligible = ~frozen & audit.on_street.ne('')
    candidates = normalized.map(lambda name: tuple(sorted(inverse.get(name, set()))))
    count = candidates.map(len)
    audit.loc[eligible, 'matching_corridorids'] = candidates[eligible].map(lambda ids: '; '.join(ids))
    unique = eligible & count.eq(1)
    audit.loc[unique, 'assigned_corridorid'] = candidates[unique].map(lambda ids: ids[0])
    audit.loc[unique, 'method'] = 'unique accepted corridor name; coordinates not required'
    multiple = eligible & count.gt(1)
    audit.loc[multiple, 'reason'] = 'multiple accepted corridors; invalid coordinates'
    audit.loc[multiple, 'ambiguous'] = True
    spatial = multiple & valid
    geometry = {cid: group.geometry.union_all() for cid, group in network['corridors'].groupby('CorridorID')}
    for names, indices in candidates[spatial].groupby(candidates[spatial]).groups.items():
        distances = np.column_stack([shapely.distance(points.loc[indices].geometry.array, geometry[cid]) for cid in names])
        order = np.argsort(distances, axis=1)
        best = distances[np.arange(len(indices)), order[:, 0]]
        second = distances[np.arange(len(indices)), order[:, 1]]
        tied = np.isclose(best, second, atol=1e-6, rtol=0)
        good = indices[~tied]
        audit.loc[good, 'assigned_corridorid'] = np.array(names)[order[~tied, 0]]
        audit.loc[good, 'method'] = 'accepted corridor names spatially disambiguated on v2'
        audit.loc[good, 'distance_m'] = best[~tied]
        audit.loc[good, 'ambiguous'] = False
        audit.loc[indices[tied], 'reason'] = 'tied nearest name-matching corridors'
    print('Name-first corridor matching complete', flush=True)

    # Independent ramp rule: original exact reported Table 2 ramp/exit labels
    # identify highway families. Search RW9 pieces only, then apply <=50m.
    # Candidate names/geometry are recomputed here, not read from an experiment.
    ramp_pieces = ordinary[ordinary.RW_TYPE.str.strip().eq('9')].copy()
    ramp_pieces['NameKey'] = ramp_pieces.Street.map(normalize_name)
    rules = network['ramp_rules']
    remaining = ~frozen & audit.assigned_corridorid.eq('')
    for name, rule in rules['rules'].items():
        indices = audit.index[remaining & audit.category.eq('Street only') & audit.on_street.eq(name)]
        hit = pd.Series(False, index=ramp_pieces.index)
        for pattern in rule['normalized_lion_name_patterns']:
            hit |= ramp_pieces.NameKey.str.contains(pattern, regex=True, na=False)
        ramps = ramp_pieces[hit].drop_duplicates(['SegmentID', 'GenericID'])
        for i in indices:
            if not valid.at[i]:
                audit.at[i, 'reason'] = 'invalid coordinates for independent ramp matching'
                continue
            if ramps.empty:
                audit.at[i, 'reason'] = 'no eligible independent ramp'
                continue
            distances = np.asarray(shapely.distance(ramps.geometry.array, points.at[i, 'geometry']))
            best = float(np.min(distances))
            nearest = ramps.iloc[np.flatnonzero(np.abs(distances-best) <= rules['tie_tolerance_m'])]
            ids = nearest.GenericID.astype(int).unique()
            audit.at[i, 'distance_m'] = best
            if len(ids) != 1:
                audit.at[i, 'ambiguous'] = True
                audit.at[i, 'reason'] = 'unresolved nearest-ramp tie across GenericIDs'
            elif best > rules['maximum_distance_m']:
                audit.at[i, 'reason'] = 'nearest eligible ramp exceeds 50m'
            else:
                audit.at[i, 'assigned_genericid'] = int(ids[0])
                audit.at[i, 'method'] = 'highway-family nearest independent ramp within 50m'
                audit.at[i, 'street_piece_role'] = 'ramp'
                audit.at[i, 'ambiguous'] = False
    flags = pd.DataFrame({'NODEID': audit.assigned_nodeid.notna(),
        'GenericID': audit.assigned_genericid.notna(), 'CorridorID': audit.assigned_corridorid.ne('')})
    assert flags.sum(axis=1).le(1).all() and audit.collision_id.is_unique
    audit['analysis_unit_type'] = 'unassigned'
    for unit in flags: audit.loc[flags[unit], 'analysis_unit_type'] = unit
    audit.loc[flags.any(axis=1), 'status'] = 'assigned'
    audit.loc[flags.any(axis=1), 'reason'] = 'assigned'
    audit['distance_review_over_50m'] = audit.distance_m.gt(50)
    return audit


def save_production_results(audit, network):
    """Write authoritative results; keep unit counts separate from input category."""
    audit.to_csv(OUTPUT / 'crash_assignment_audit.csv', index=False)
    audit[audit.status.ne('assigned')].to_csv(OUTPUT / 'unmatched_crashes.csv', index=False)
    audit[audit.status.ne('assigned') | audit.distance_review_over_50m | audit.ambiguous].to_csv(OUTPUT / 'flagged_crashes.csv', index=False)
    rows = []
    for unit, col, layer, filename in [
        ('NODEID','assigned_nodeid','nodes','node_crash_counts.csv'),
        ('GenericID','assigned_genericid','ordinary','genericid_crash_counts.csv'),
        ('CorridorID','assigned_corridorid','corridors','corridor_crash_counts.csv')]:
        selected = audit[col].ne('') if unit == 'CorridorID' else audit[col].notna()
        baseline = network[layer][[unit]].drop_duplicates()
        if unit == 'CorridorID': baseline = network['lookup'][['CorridorID','CorridorName']].copy()
        counts = audit.loc[selected, col].value_counts()
        baseline['crashes'] = baseline[unit].map(counts).fillna(0).astype(int)
        assert baseline.crashes.sum() == selected.sum()
        baseline.to_csv(OUTPUT / filename, index=False)
        rows.append({'unit':unit,'retained_units':len(baseline),'assigned':int(selected.sum())})
    pd.DataFrame(rows).to_csv(OUTPUT / 'assignment_summary.csv', index=False)
    audit.groupby(['category','status','reason']).size().reset_index(name='crashes').to_csv(OUTPUT / 'assignment_reasons.csv', index=False)
    audit.groupby(['category','analysis_unit_type']).size().reset_index(name='crashes').to_csv(OUTPUT / 'category_assignment_summary.csv', index=False)
    street = audit.status.ne('assigned') & audit.category.eq('Street only')
    frequency = audit.loc[street, 'on_street'].value_counts().rename_axis('ON_STREET_NAME').reset_index(name='Count')
    frequency['PercentOfUnassignedStreetOnly'] = frequency.Count / street.sum() * 100
    frequency.to_csv(OUTPUT / 'unassigned_street_only_name_frequency.csv', index=False)
    assigned = audit.status.eq('assigned')
    summary = {'total_crashes':len(audit),'intersection_assignments':int(audit.assigned_nodeid.notna().sum()),
        'independent_street_assignments':int(audit.assigned_genericid.notna().sum()),
        'independent_ramp_assignments':int(audit.street_piece_role.eq('ramp').sum()),
        'independent_nonramp_assignments':int(audit.street_piece_role.eq('non-ramp').sum()),
        'independent_mixed_nearest_piece_assignments':int(audit.street_piece_role.eq('mixed nearest pieces').sum()),
        'corridor_assignments':int(audit.assigned_corridorid.ne('').sum()),
        'total_assigned':int(assigned.sum()),'assignment_rate_percent':float(assigned.mean()*100),
        'total_unassigned':int((~assigned).sum()),'unassignment_rate_percent':float((~assigned).mean()*100),
        'remaining_unassigned_street_only':int(street.sum()),
        'new_ramp_name_assignments_within_50m':int(audit.method.eq('highway-family nearest independent ramp within 50m').sum())}
    (OUTPUT / 'overall_assignment_summary.json').write_text(json.dumps(summary, indent=2)+'\n')
    methodology = {'version':'physical-pairs-retained-v2-approved-staged',
        'entry_point':'CrashTest.py', 'implementation':'CrashCountProcessing.py',
        'crash_input':'crashes_2020_onward_snapshot.csv (raw API observations, not assignments)',
        'geography':'geographic_framework_ramps_v2/geographic_framework.gpkg',
        'intersections':'geographic_framework/intersections.gpkg and qualifying_roadway_pairs.csv, built by BuildIntersections.py; nearest node then opposite-side pair validation',
        'address':'Nearest independent GenericID first, then parsed primary street name validation; no address ranges',
        'corridor':'Original accepted names plus Table 1; unique name requires no coordinates; multiple name matches spatially disambiguated on non-ramp v2 corridor pieces',
        'ramps':'Explicit ramp/exit rules in corridors/independent_ramp_matching_rules.json; nearest matching highway-family independent RW9 piece within 50m',
        'corridor_ties_m':1e-6,'ramp_ties_m':1e-6,'ordinary_node_ties':'Exact sjoin_nearest ties across distinct unit IDs',
        'corridor_distance_limit':None,'ramp_distance_limit_m':50,
        'experimental_assignment_inputs':[], 'map_regenerated':False}
    (OUTPUT / 'assignment_methodology.json').write_text(json.dumps(methodology, indent=2)+'\n')
    print(json.dumps(summary, indent=2), flush=True)
    return summary
