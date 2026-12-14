"""Physical-first candidate discovery; no files or geometry are changed here.
Representation links associate units/nodes only. Vehicular connectivity always
comes from two eligible physical roadbeds sharing a known-level physical node.
"""
from collections import defaultdict, deque
from itertools import combinations
import json
import re
import pandas as pd


def discover_physical_pairs(retained, association_source, physical):
    allowed = {'Ordinary street', 'Ramp'}

    def number(value):
        return int(value) if pd.notna(value) and float(value) > 0 else None

    def node_number(value):
        try:
            return int(value) if pd.notna(value) and str(value).strip() else None
        except (ValueError, TypeError):
            return None

    def known(value):
        return isinstance(value, str) and bool(re.fullmatch('[A-Z]', value.strip()))

    # A key identifies an eligible part of a retained unit, not every geometry
    # sharing its GenericID. Corridor parts of mixed GenericIDs stay excluded.
    units = defaultdict(list)
    sid_units = defaultdict(set)
    pid_units = defaultdict(set)
    endpoints = defaultdict(list)
    for row in retained.itertuples():
        gid = number(row.GenericID)
        if gid is None or row.Role not in allowed or not row.NameKey:
            continue
        key = (gid, row.NameKey, row.Role)
        units[key].append(row)
        sid_units[(str(row.SegmentID), row.NameKey, row.Role)].add(key)
        if number(row.PhysicalID):
            pid_units[(int(row.PhysicalID), row.NameKey, row.Role)].add(key)
        for n, level in [(row.NodeIDFrom, row.NodeLevelF), (row.NodeIDTo, row.NodeLevelT)]:
            if pd.notna(n):
                endpoints[(int(n), row.NameKey, row.Role)].append((key, row, str(level).strip()))
    name_roles = {(key[1], key[2]) for key in units}

    # Association graphs are scoped to one retained unit/name/role. Pedestrian
    # links can appear here, but never in the physical vehicular witness index.
    graphs = defaultdict(lambda: defaultdict(set))
    at_node = defaultdict(set)
    for row in association_source.itertuples():
        gid = number(row.GenericID)
        if gid is None:
            continue
        is_faux = row.SegmentTyp == 'F'
        is_pedestrian = str(row.RW_TYPE).strip() == '6' or str(row.TrafDir).strip() == 'P'
        if not (is_faux or is_pedestrian):
            continue
        n1, n2 = node_number(row.NodeIDFrom), node_number(row.NodeIDTo)
        if n1 is None or n2 is None:
            continue
        levels = {str(v).strip() for v in [row.NodeLevelF, row.NodeLevelT] if known(v)}
        if len(levels) > 1:
            continue
        constraint = next(iter(levels)) if levels else ''
        kind = 'Faux association' if is_faux else 'Pedestrian association only'
        for role in sorted(allowed):
            key = (gid, row.NameKey, role)
            if key not in units:
                continue
            edge = (n2, constraint, str(row.SegmentID), kind)
            graphs[key][n1].add(edge)
            graphs[key][n2].add((n1, constraint, str(row.SegmentID), kind))
            at_node[(n1, row.NameKey, role)].add(key)
            at_node[(n2, row.NameKey, role)].add(key)

    physical_rows = defaultdict(list)
    physical_ends = defaultdict(list)
    physical_names = defaultdict(set)
    direct_units = {}
    for row in physical.itertuples():
        if row.EvidenceRole not in allowed or (row.NameKey, row.EvidenceRole) not in name_roles:
            continue
        sid = str(row.SegmentID)
        identity = (sid, row.NameKey, row.EvidenceRole)
        keys = set(sid_units.get(identity, ()))
        keys.update(pid_units.get((int(row.PhysicalID), row.NameKey, row.EvidenceRole), ()))
        gid = number(row.GenericID)
        key = (gid, row.NameKey, row.EvidenceRole)
        if gid and key in units:
            keys.add(key)
        direct_units[identity] = keys
        physical_rows[(int(row.PhysicalID), row.NameKey, row.EvidenceRole)].append(row)
        for n, level in [(row.NodeIDFrom, row.NodeLevelF), (row.NodeIDTo, row.NodeLevelT)]:
            level = str(level).strip()
            if pd.notna(n) and known(level):
                n = int(n)
                physical_ends[(n, level)].append(row)
                physical_names[(n, level)].add(row.NameKey)
                at_node[(n, row.NameKey, row.EvidenceRole)].update(keys)

    # Extend a retained identity across its own PhysicalID's granular pieces.
    # This is bounded identity traversal, not searching a whole named street.
    for (pid, name, role), rows in physical_rows.items():
        keys = set(pid_units.get((pid, name, role), ()))
        for row in rows:
            keys.update(direct_units[(str(row.SegmentID), name, role)])
        for key in sorted(keys):
            for row in rows:
                n1, n2 = node_number(row.NodeIDFrom), node_number(row.NodeIDTo)
                lf, lt = str(row.NodeLevelF).strip(), str(row.NodeLevelT).strip()
                if n1 is None or n2 is None or not known(lf) or lf != lt:
                    continue
                graphs[key][n1].add((n2, lf, str(row.SegmentID), 'PhysicalID association'))
                graphs[key][n2].add((n1, lf, str(row.SegmentID), 'PhysicalID association'))
                at_node[(n1, name, role)].add(key)
                at_node[(n2, name, role)].add(key)

    reach_cache = {}

    def reachable(start, key, level):
        cache_key = (start, key, level)
        if cache_key in reach_cache:
            return reach_cache[cache_key]
        found = {start: []}
        todo = deque([start])
        while todo:
            current = todo.popleft()
            # Depart the junction being associated, but never pass a subsequent
            # physical junction. End nodes remain available as association sites.
            if current != start and key[1] in physical_names[(current, level)] and len(physical_names[(current, level)]) > 1:
                continue
            for other, constraint, sid, kind in sorted(graphs[key].get(current, ())):
                if constraint and constraint != level:
                    continue
                if other not in found:
                    found[other] = found[current] + [(sid, kind)]
                    todo.append(other)
        reach_cache[cache_key] = found
        return found

    def physical_unit_keys(row, node):
        identity = (str(row.SegmentID), row.NameKey, row.EvidenceRole)
        return direct_units.get(identity, set()) | at_node.get((node, row.NameKey, row.EvidenceRole), set())

    def compatible_level(level, physical_level):
        return not known(level) or level == physical_level

    audit = []
    pending_records = []
    for (physical_node, level), rows in physical_ends.items():
        # Remove repeated source/address records before enumerating roadway pairs.
        rows = list({(str(r.SegmentID), r.NameKey, r.EvidenceRole): r for r in rows}.values())
        for a, b in combinations(rows, 2):
            if str(a.SegmentID) == str(b.SegmentID) or a.PhysicalID == b.PhysicalID:
                continue
            source_gid_a, source_gid_b = number(a.GenericID), number(b.GenericID)
            if source_gid_a is not None and source_gid_a == source_gid_b:
                # Preserve the same-GenericID continuation exclusion in both
                # the qualified layer and the unassociated-candidate report.
                continue
            roles = {a.EvidenceRole, b.EvidenceRole}
            if 'Ordinary street' not in roles or (a.NameKey == b.NameKey and roles == {'Ordinary street'}):
                continue
            a_keys, b_keys = physical_unit_keys(a, physical_node), physical_unit_keys(b, physical_node)
            if not a_keys and not b_keys:
                # No identifier/topology evidence that this source junction is
                # in the retained scope. Matching names elsewhere are insufficient.
                continue
            proposals = defaultdict(list)
            for side, first, second, keys in [('A', a, b, a_keys), ('B', b, a, b_keys)]:
                for key in sorted(keys):
                    for generic_node, path in reachable(physical_node, key, level).items():
                        for second_key, second_row, second_level in endpoints.get((generic_node, second.NameKey, second.EvidenceRole), ()):
                            if not compatible_level(second_level, level) or key[0] == second_key[0]:
                                continue
                            # If the traversed unit actually has this endpoint,
                            # honor its known level too. Otherwise the explicit
                            # representation path establishes the association.
                            first_endpoints = [e for e in endpoints.get((generic_node, first.NameKey, first.EvidenceRole), ()) if e[0] == key]
                            if first_endpoints and not any(compatible_level(e[2], level) for e in first_endpoints):
                                continue
                            first_rows = [e[1] for e in first_endpoints if compatible_level(e[2], level)] or units[key]
                            # One representative retained piece per unit is enough
                            # for matching; actual physical witnesses stay explicit.
                            first_row = min(first_rows, key=lambda r: str(r.SegmentID))
                            if side == 'A':
                                ka, ra, kb, rb = key, first_row, second_key, second_row
                            else:
                                ka, ra, kb, rb = second_key, second_row, key, first_row
                            if pd.notna(ra.PhysicalID) and ra.PhysicalID > 0 and ra.PhysicalID == rb.PhysicalID:
                                continue
                            proposals[generic_node].append((ka, ra, kb, rb, path, side))
            candidates = sorted(proposals)
            unit_scope = bool(proposals) or bool(a_keys and b_keys)
            record = {'PhysicalNODEID': physical_node, 'PhysicalLevel': level,
                'PhysicalSegmentIDA': str(a.SegmentID), 'PhysicalSegmentIDB': str(b.SegmentID),
                'PhysicalIDA': int(a.PhysicalID), 'PhysicalIDB': int(b.PhysicalID),
                'StreetA': a.Street, 'StreetB': b.Street,
                'GenericNODEIDCandidatesJSON': json.dumps(candidates),
                'RetainedUnitScopeEstablished': unit_scope,
                'AssociationStatus': 'candidate' if candidates else ('No generic association' if unit_scope else 'Retained-unit linkage unresolved')}
            audit_index = len(audit)
            audit.append(record)
            pending_records.append((audit_index, physical_node, level, a, b, proposals))

    # A physical node/level cannot create several generic intersections. If the
    # explicit evidence disagrees, flag it rather than choosing a nearest node.
    junction_candidates = defaultdict(set)
    for _, node, level, _, _, proposals in pending_records:
        junction_candidates[(node, level)].update(proposals)
    def retained_endpoint_level(row, node):
        if node_number(row.NodeIDFrom) == node:
            return str(row.NodeLevelF).strip()
        if node_number(row.NodeIDTo) == node:
            return str(row.NodeLevelT).strip()
        # A unit associated through a representation link need not itself end
        # at the generic node. Do not invent a retained endpoint level there.
        return ''

    additions = []
    evidence_keys = set()
    for idx, physical_node, level, a, b, proposals in pending_records:
        candidates = junction_candidates[(physical_node, level)]
        if len(candidates) != 1:
            if candidates:
                audit[idx]['AssociationStatus'] = 'Ambiguous generic association'
            continue
        generic_node = next(iter(candidates))
        if generic_node not in proposals:
            continue
        audit[idx]['AssociationStatus'] = 'Mapped uniquely'
        audit[idx]['NODEID'] = generic_node
        for ka, ra, kb, rb, path, side in proposals[generic_node]:
            # Canonical physical-node/level + unordered retained-unit pair key.
            unit_pair = tuple(sorted([ka, kb]))
            dedup = (physical_node, level, unit_pair)
            if dedup in evidence_keys:
                continue
            evidence_keys.add(dedup)
            additions.append({'NODEID': generic_node,
                'SegmentIDA': str(ra.SegmentID), 'SegmentIDB': str(rb.SegmentID),
                'GenericIDA': ka[0], 'GenericIDB': kb[0],
                'StreetA': ra.Street, 'StreetB': rb.Street,
                'NormalizedNameA': ka[1], 'NormalizedNameB': kb[1],
                'RoleA': ka[2], 'RoleB': kb[2],
                'LevelA': retained_endpoint_level(ra, generic_node),
                'LevelB': retained_endpoint_level(rb, generic_node),
                'PhysicalNODEID': physical_node, 'PhysicalLevel': level,
                'PhysicalSegmentIDA': str(a.SegmentID), 'PhysicalSegmentIDB': str(b.SegmentID),
                'PhysicalIDA': int(a.PhysicalID), 'PhysicalIDB': int(b.PhysicalID),
                'TopologyPathSegmentIDsJSON': json.dumps([p[0] for p in path]),
                'PathKindsJSON': json.dumps([p[1] for p in path]),
                'AssociationSide': side,
                'EvidenceMethod': 'physical-first junction with identifier/topology association',
                'Decision': 'Qualified physical-first connection'})
    return pd.DataFrame(additions), pd.DataFrame(audit)
