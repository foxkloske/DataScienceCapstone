# Build a simple interactive map of NYC's individual LION street segments.
# Run from the project folder with:
# .venv-1/bin/python DataScienceCapstone/code/map.py

# ----- 1. Import the tools -----
# Path builds file paths that work regardless of our current working folder.
from pathlib import Path
import re
import json
from shapely.geometry import box

# GeoPandas reads geographic data and keeps each row connected to its shape.
import geopandas as gpd

# pandas lets us stack the two endpoint tables and group rows by node ID.
import pandas as pd

# Folium displays geographic shapes on an interactive browser map.
import folium
from folium.utilities import JsCode

# These tools let us add a small browser instruction after the map is fitted.
from branca.element import MacroElement, Template

# LinearColormap makes continuous colors and a matching legend for each layer.
# from branca.colormap import LinearColormap  # Crash colors temporarily disabled.

# ----- 2. Load the approved ramp-independent geographic framework -----
# The geographic filters have already been applied and verified in this file.
# Read it directly instead of rebuilding corridor membership from GenericIDs.
# Some GenericIDs contain both corridor and independent pieces: each piece's
# saved CorridorID decides its role, so ramps can never inherit corridor status.
project_folder = Path(__file__).resolve().parent
original_html = project_folder / "nyc_lion_map.html"
original_html_size = original_html.stat().st_size if original_html.exists() else None
framework_file = project_folder / "geographic_framework_ramps_v2" / "geographic_framework.gpkg"
columns = [
    "GenericID", "SegmentID", "Street", "SAFStreetName", "RB_Layer",
    "FeatureTyp", "RW_TYPE", "NonPed", "Carto_Display_Level", "TrafDir",
    "NodeIDFrom", "NodeIDTo", "CorridorID", "AnalysisUnitType"
]
map_streets = gpd.read_file(framework_file, layer="retained_network", columns=columns)

# Confirm that every ramp remains independent and all approved corridors remain.
# Keep missing-ID records visible too, using the existing gray map styling.
is_ramp = map_streets["RW_TYPE"].str.strip().eq("9")
assert map_streets.loc[is_ramp, "CorridorID"].isna().all()
assert map_streets.loc[is_ramp, "AnalysisUnitType"].eq("GenericID").all()
assert map_streets["CorridorID"].nunique() == 54
assert map_streets["SegmentID"].nunique() == 124069
assert map_streets.loc[is_ramp, "SegmentID"].nunique() == 5243
print(f"Loaded v2: {len(map_streets):,} retained rows; "
      f"{map_streets.loc[is_ramp, 'SegmentID'].nunique():,} independent ramp SegmentIDs")

# Folium requires longitude/latitude; transforming this in-memory copy does not
# change any saved geographic dataset or its original coordinate reference system.
map_streets = map_streets.to_crs(epsg=4326)

# ----- 3. Load the authoritative physical intersections -----
# This is the same physical node/pair framework used by production crash matching.
# Ignore old crash-count fields: current counts will be attached from the CSVs.
intersection_file = project_folder / "geographic_framework" / "intersections.gpkg"
intersections = gpd.read_file(intersection_file, columns=[
    "NODEID", "VIntersect", "StreetNameCount", "IntersectingStreets"
]).to_crs(epsg=4326)
assert intersections["NODEID"].is_unique
print(f"Physical intersections: {len(intersections):,}")

# Historical integration approach below is commented out for reference only.
# Current crash counts are attached from production CSVs further below.
# # ----- Attach assigned crash counts, retaining zero-count streets and nodes -----
# # CrashTest.py performs the matching. Here we only count its saved assignments;
# # running this map does not download crashes or change any assignment decisions.
# processed_folder = project_folder / "crash_counts"
# audit_file = processed_folder / "crash_assignment_audit.csv"
# if not audit_file.exists():
#     raise FileNotFoundError("Run CrashTest.py first to create the crash assignment audit")
#
# # Read one row per crash. Nullable Int64 IDs keep missing assignments empty.
# audit = pd.read_csv(audit_file, dtype={
#     "collision_id": str, "assigned_nodeid": "Int64", "assigned_genericid": "Int64"
# })
# assert audit["collision_id"].is_unique, "Each crash must appear only once"
# assert pd.to_datetime(audit["crash_date"]).ge(pd.Timestamp("2020-01-01")).all()
# assert not (audit["assigned_nodeid"].notna() & audit["assigned_genericid"].notna()).any()
#
# # value_counts counts only nonmissing IDs. Each crash contributes to at most
# # one of these tables: intersection crashes are not also counted on segments.
# node_crash_counts = audit["assigned_nodeid"].value_counts().rename_axis(
#     "NODEID"
# ).reset_index(name="CrashCount")
# generic_crash_counts = audit["assigned_genericid"].value_counts().rename_axis(
#     "GenericID"
# ).reset_index(name="CrashCount")
#
# # Catch outdated assignments if map filters change. Silently dropping those
# # targets would make the reported assigned total disagree with the map.
# if not node_crash_counts["NODEID"].isin(intersections["NODEID"]).all():
#     raise ValueError("Assigned nodes are outside this network; rerun CrashTest.py")
# if not generic_crash_counts["GenericID"].isin(map_streets["GenericID"]).all():
#     raise ValueError("Assigned GenericIDs are outside this network; rerun CrashTest.py")
#
# # A LEFT join retains every feature, including those with no assigned crashes.
# # Fill missing counts with zero; do not discard zero-count observations.
# intersections = intersections.merge(node_crash_counts, on="NODEID", how="left",
#                                     validate="one_to_one")
# intersections["CrashCount"] = intersections["CrashCount"].fillna(0).astype(int)
# map_streets = map_streets.merge(generic_crash_counts, on="GenericID", how="left",
#                               validate="many_to_one")
# map_streets["CrashCount"] = map_streets["CrashCount"].fillna(0).astype(int)
#
# # GenericID is the segment analysis unit. Make a separate count table with ONE
# # row per valid retained GenericID, even if several geometric pieces share it.
# generic_totals = map_streets.loc[
#     map_streets["GenericID"].notna() & map_streets["GenericID"].gt(0),
#     ["GenericID", "CrashCount"]
# ].drop_duplicates("GenericID")
# assert intersections["CrashCount"].sum() == node_crash_counts["CrashCount"].sum()
# assert generic_totals["CrashCount"].sum() == generic_crash_counts["CrashCount"].sum()
#
# # Save separate processed spatial datasets with every retained geometry intact.
# # The line layer repeats a GenericID's total on its pieces: DO NOT sum that field
# # across pieces. Use the one-row-per-GenericID CSV for totals and analysis.
# # Missing/invalid GenericIDs stay visible with zero assigned crashes and a flag.
# map_streets["HasValidGenericID"] = map_streets["GenericID"].notna() & map_streets["GenericID"].gt(0)
# intersections.to_file(processed_folder / "processed_intersection_crash_counts.gpkg",
#                       layer="intersections", driver="GPKG", mode="w")
# map_streets.to_file(processed_folder / "processed_segment_crash_counts.gpkg",
#                    layer="segments", driver="GPKG", mode="w")
# intersections.drop(columns="geometry").to_csv(
#     processed_folder / "processed_intersection_crash_counts.csv", index=False)
# generic_totals.to_csv(processed_folder / "processed_genericid_crash_counts.csv", index=False)
#
# # Report assignment success WITHIN each category, plus unresolved observations.
# # Unmatched means no accepted name/range match; unresolved ambiguity is separate.
# rate_rows = []
# for category, target in [("Intersection", "assigned_nodeid"),
#                          ("Street address", "assigned_genericid")]:
#     category_crashes = audit[audit["category"] == category]
#     total = len(category_crashes)
#     assigned_count = int(category_crashes[target].notna().sum())
#     rate_rows.append({
#         "Category": category, "Crashes": total, "Assigned": assigned_count,
#         "SuccessPercent": 100 * assigned_count / total if total else 0,
#         "Unmatched": int(category_crashes["status"].eq("unmatched").sum()),
#         "AmbiguousUnassigned": int(category_crashes["status"].eq("ambiguous unassigned").sum()),
#         "TotalUnassigned": total - assigned_count
#     })
# assignment_rates = pd.DataFrame(rate_rows)
# print("\nCrash assignment rates:\n" + assignment_rates.round(2).to_string(index=False))
# assignment_rates.to_csv(processed_folder / "processed_assignment_rates.csv", index=False)
# unassigned = audit["assigned_nodeid"].isna() & audit["assigned_genericid"].isna()
# audit[unassigned & audit["category"].isin(["Intersection", "Street address"])].to_csv(
#     processed_folder / "processed_unassigned_location_crashes.csv", index=False)
# print(f"Zero-crash intersections: {(intersections['CrashCount'] == 0).sum():,}")
# print(f"Zero-crash GenericIDs: {(generic_totals['CrashCount'] == 0).sum():,}")
#
# # Separate LINEAR scales: zero is green; the maximum for THAT layer is red.
# # max(1, ...) also allows the map to render if a future dataset has all zeros.
# segment_colors = LinearColormap(["#44ce1b", "#e51f1f"], vmin=0,
#     vmax=max(1, int(generic_totals["CrashCount"].max())),
#     caption="Address crashes per GenericID (2020 onward)")
# intersection_colors = LinearColormap(["#44ce1b", "#e51f1f"], vmin=0,
#     vmax=max(1, int(intersections["CrashCount"].max())),
#     caption="Intersection crashes per NODEID (2020 onward)")
#

# ----- Attach names to the saved piece-level CorridorIDs -----
# Use the v2 lookup without propagating corridor membership through GenericID.
# Ordinary ramp pieces keep their original GenericID and ordinary-street tooltip.
corridor_lookup = pd.read_csv(
    project_folder / "geographic_framework_ramps_v2" / "corridor_lookup.csv"
)
assert corridor_lookup["CorridorID"].is_unique
assert set(map_streets["CorridorID"].dropna()) == set(corridor_lookup["CorridorID"])
map_streets["CorridorName"] = map_streets["CorridorID"].map(
    corridor_lookup.set_index("CorridorID")["CorridorName"]
)
print(f"Non-ramp corridor geometry: {map_streets['CorridorID'].notna().sum():,} rows")

# ----- Rank crash counts separately for each geographic unit -----
# Use the current production count tables, NOT the older processed CrashCount
# fields. These tables include retained units with zero assigned crashes.
count_folder = project_folder / "crash_counts"


def percentile_color(percentile):
    # Intervals are [0,25), [25,50), [50,75), and [75,100].
    if percentile >= 75:
        return "#e51f1f"
    if percentile >= 50:
        return "#f2a134"
    if percentile >= 25:
        return "#f7e379"
    return "#bbdb44"


def ranked_counts(filename, id_column):
    table = pd.read_csv(count_folder / filename)
    assert table[id_column].is_unique
    assert table["crashes"].ge(0).all()
    # Rank DISTINCT UNITS, never individual line pieces or crash observations.
    # Zero crashes is its OWN color category and does not enter the ranking.
    # Leave its percentile empty: a zero-count unit is not a positive-count unit
    # in the bottom percentile band. Ties among positive counts keep one color.
    positive = table["crashes"] > 0
    positive_count = int(positive.sum())
    table["CrashPercentile"] = float("nan")
    table["CrashColor"] = "#44ce1b"
    if positive_count > 1:
        ranks = table.loc[positive, "crashes"].rank(method="min")
        table.loc[positive, "CrashPercentile"] = 100 * (ranks - 1) / (positive_count - 1)
    elif positive_count == 1:
        table.loc[positive, "CrashPercentile"] = 0.0
    table.loc[positive, "CrashColor"] = table.loc[positive, "CrashPercentile"].map(percentile_color)
    # Keep the existing count files, adding rank/color columns rather than making
    # extra copies. CrashTest.py can regenerate counts; rerun this map to rerank.
    table.to_csv(count_folder / filename, index=False)
    return table.set_index(id_column)


node_ranks = ranked_counts("node_crash_counts.csv", "NODEID")
street_ranks = ranked_counts("genericid_crash_counts.csv", "GenericID")
corridor_ranks = ranked_counts("corridor_crash_counts.csv", "CorridorID")
has_corridor = map_streets["CorridorID"].notna() & map_streets["CorridorID"].ne("")
ordinary_ids = map_streets.loc[~has_corridor & map_streets.GenericID.gt(0), "GenericID"].dropna().unique()
if set(ordinary_ids) != set(street_ranks.index) or set(intersections.NODEID) != set(node_ranks.index):
    raise ValueError("Crash-count units do not match the retained network; rerun CrashTest.py")
if not set(map_streets.loc[has_corridor, "CorridorID"]).issubset(corridor_ranks.index):
    raise ValueError("Missing corridor counts; rerun CrashTest.py")

# Ordinary pieces share their GenericID's count/rank. Corridor pieces instead
# share their CorridorID's count/rank, so they never use the ordinary-street scale.
for display_column, source_column in [("CrashCount", "crashes"),
                                      ("CrashPercentile", "CrashPercentile"),
                                      ("CrashColor", "CrashColor")]:
    map_streets[display_column] = map_streets["GenericID"].map(street_ranks[source_column])
    map_streets.loc[has_corridor, display_column] = map_streets.loc[has_corridor, "CorridorID"].map(
        corridor_ranks[source_column])
    intersections[display_column] = intersections["NODEID"].map(node_ranks[source_column])
# Missing GenericIDs cannot receive a meaningful count/rank; show them in gray.
map_streets["CrashColor"] = map_streets["CrashColor"].fillna("#999999")
map_streets["CrashCount"] = map_streets["CrashCount"].astype("Int64")
intersections["CrashCount"] = intersections["CrashCount"].astype("Int64")
# Round only tooltip display values AFTER choosing colors at the true boundaries.
map_streets["CrashPercentile"] = map_streets["CrashPercentile"].round(2)
intersections["CrashPercentile"] = intersections["CrashPercentile"].round(2)
# Show why a zero-count unit has no percentile instead of displaying a null.
for features in [map_streets, intersections]:
    features["CrashPercentileLabel"] = features["CrashPercentile"].map(
        lambda value: f"{value:.2f}" if pd.notna(value) else "Not ranked (0 crashes)"
    )
    features.loc[features["CrashCount"].isna(), "CrashPercentileLabel"] = "Not ranked (missing ID)"
print("Crash percentile colors computed independently for NODEID, GenericID, and CorridorID")

# ----- Attach parking counts separately from crash counts and color scales -----
parking_folder = project_folder / "parking_counts" / "combined"
# Each category lists its source codes. These numeric columns retain zero values;
# the tooltip alone decides which positive categories to display.
street_parking_categories = [
    ("ParkingDoubleParking", "Double parking", [46, 47]),
    ("ParkingTrafficObstruction", "Traffic obstruction", [45, 49]),
    ("ParkingBikeLaneObstruction", "Bike lane obstruction", [48]),
    ("ParkingSidewalkObstruction", "Sidewalk obstruction", [51]),
]
node_parking_categories = [
    ("ParkingCrosswalkObstruction", "Crosswalk obstruction", [50]),
    ("ParkingIntersectionObstruction", "Intersection obstruction", [9, 52]),
]


def parking_categories(filename, identifier, expected_ids, categories):
    table = pd.read_csv(parking_folder / filename)
    assert table[identifier].is_unique, "Parking counts contain duplicate geographic IDs"
    assert set(table[identifier]) == set(expected_ids), "Parking units differ from map units"
    codes = [code for _, _, group in categories for code in group]
    source_columns = [f"code_{code}_count" for code in codes]
    assert table[source_columns].notna().all().all()
    assert table[source_columns].ge(0).all().all()
    assert table[source_columns].mod(1).eq(0).all().all()
    for column, label, group in categories:
        table[column] = table[[f"code_{code}_count" for code in group]].sum(axis=1).astype(int)
    # Each source code contributes to exactly one displayed category.
    category_columns = [column for column, _, _ in categories]
    assert len(codes) == len(set(codes))
    assert table[category_columns].sum(axis=1).equals(table[source_columns].sum(axis=1))
    assert table[category_columns].sum(axis=1).equals(table["total_selected_violations"])
    return table.set_index(identifier)


street_parking = parking_categories("genericid_parking_counts.csv", "GenericID",
                                    street_ranks.index, street_parking_categories)
node_parking = parking_categories("nodeid_parking_counts.csv", "NODEID",
                                  node_ranks.index, node_parking_categories)
# Sum once per analysis unit, never once per repeated geometry piece.
parking_category_total = sum(street_parking[column].sum() for column, _, _ in street_parking_categories)
parking_category_total += sum(node_parking[column].sum() for column, _, _ in node_parking_categories)
assert parking_category_total == 4274714, "Combined parking categories do not reconcile"
print(f"Combined parking categories reconcile: {parking_category_total:,} assigned violations")
street_rows_before, node_rows_before = len(map_streets), len(intersections)
for column, label, codes in street_parking_categories:
    # Scalar lookups preserve all source pieces without a many-to-many join.
    # Corridor pieces never inherit parking counts from their source GenericID.
    map_streets[column] = 0
    independent = ~has_corridor & map_streets.GenericID.gt(0)
    map_streets.loc[independent, column] = map_streets.loc[independent, "GenericID"].map(street_parking[column])
    map_streets[column] = map_streets[column].astype(int)
    joined = map_streets.loc[independent, ["GenericID", column]].drop_duplicates()
    assert joined.GenericID.is_unique
    assert joined.set_index("GenericID")[column].sort_index().equals(street_parking[column].sort_index())
    print(f"Parking FY2020–2027 — {label}: {street_parking[column].sum():,}")
for column, label, codes in node_parking_categories:
    intersections[column] = intersections.NODEID.map(node_parking[column]).astype(int)
    assert intersections[column].sum() == node_parking[column].sum()
    print(f"Parking FY2020–2027 — {label}: {node_parking[column].sum():,}")
assert len(map_streets) == street_rows_before and len(intersections) == node_rows_before
assert intersections.NODEID.is_unique
print("Parking lookups preserve geometry rows and reconcile all category counts")


# ----- Attach 311 counts independently of crash colors and parking counts -----
# Each exact complaint type contributes to one display category. Keep zeros in
# the data; the tooltip below hides zero categories and empty sections.
service_categories = [
    ("ServiceStreetCondition", "Street condition", ["Street Condition", "DEP Street Condition"]),
    ("ServiceLighting", "Street lighting", ["Street Light Condition"]),
    ("ServiceSignals", "Traffic signals", ["Traffic Signal Condition"]),
    ("ServiceSidewalk", "Sidewalk condition", ["Sidewalk Condition", "DEP Sidewalk Condition"]),
    ("ServiceCurb", "Curb condition", ["Curb Condition"]),
    ("ServiceSnow", "Snow and ice", ["Snow or Ice", "Snow", "Snow Removal"]),
    ("ServiceStreetSigns", "Street signage", ["Street Sign - Damaged", "Street Sign - Missing", "Street Sign - Dangling"]),
    ("ServiceHighway", "Highway condition", ["Highway Condition", "DEP Highway Condition"]),
    ("ServiceHighwaySigns", "Highway signage", ["Highway Sign - Damaged", "Highway Sign - Missing", "Highway Sign - Dangling"]),
    ("ServiceBridge", "Bridge condition", ["Bridge Condition", "DEP Bridge Condition"]),
    ("ServiceTunnel", "Tunnel condition", ["Tunnel Condition"]),
]


def service_counts(identifier, expected_ids):
    table = pd.read_csv(project_folder / "311_counts" / "2020_present" /
                        f"{identifier.lower()}_311_counts.csv")
    assert not table.duplicated([identifier, "complaint_type"]).any()
    assert set(table[identifier]) == set(expected_ids)
    assert table.observation_count.notna().all() and table.observation_count.ge(0).all()
    assert table.observation_count.mod(1).eq(0).all()
    category_by_type = {name: column for column, _, names in service_categories for name in names}
    assert len(category_by_type) == sum(len(names) for _, _, names in service_categories)
    assert set(table.complaint_type) == set(category_by_type)
    table["category"] = table.complaint_type.map(category_by_type)
    grouped = table.groupby([identifier, "category"]).observation_count.sum().unstack(fill_value=0)
    grouped = grouped.reindex(columns=[column for column, _, _ in service_categories], fill_value=0).astype(int)
    assert grouped.index.is_unique and grouped.to_numpy().sum() == table.observation_count.sum()
    return grouped


street_services = service_counts("GenericID", street_ranks.index)
node_services = service_counts("NODEID", node_ranks.index)
corridor_services = service_counts("CorridorID", corridor_ranks.index)
for column, label, names in service_categories:
    # Map scalar values instead of merging repeated roadway pieces. Independent
    # pieces use GenericID; corridor pieces use only their CorridorID totals.
    map_streets[column] = 0
    map_streets.loc[independent, column] = map_streets.loc[independent, "GenericID"].map(street_services[column])
    map_streets.loc[has_corridor, column] = map_streets.loc[has_corridor, "CorridorID"].map(corridor_services[column])
    map_streets[column] = map_streets[column].astype(int)
    intersections[column] = intersections.NODEID.map(node_services[column]).astype(int)
assert len(map_streets) == street_rows_before and len(intersections) == node_rows_before
service_total = sum(table.to_numpy().sum() for table in [street_services, node_services, corridor_services])
print(f"311 category counts reconcile: {service_total:,} assigned requests; geometry rows preserved")


# ----- Shared tooltip tables: one count/percentile record per analysis unit -----
# Arrays share a single field list, avoiding repeated property names as well as
# repeated values across geometry pieces. No geometry is changed or removed.
service_fields = [column for column, _, _ in service_categories]
generic_tooltip_fields = ["CrashCount", "CrashPercentileLabel"] + [
    column for column, _, _ in street_parking_categories
] + service_fields
node_tooltip_fields = ["IntersectingStreets", "CrashCount", "CrashPercentileLabel"] + [
    column for column, _, _ in node_parking_categories
] + service_fields
corridor_tooltip_fields = ["CorridorName", "CrashCount", "CrashPercentileLabel"] + service_fields


def unit_tooltip_table(frame, identifier, fields):
    # Deduplicate full records, then require one consistent record for each ID.
    records = frame[[identifier] + fields].drop_duplicates()
    assert records[identifier].is_unique, f"Conflicting tooltip values for {identifier}"
    rows = json.loads(records.to_json(orient="records"))
    return {"fields": fields, "rows": {
        str(row[identifier]) if identifier == "CorridorID" else str(int(row[identifier])):
        [row[field] for field in fields] for row in rows
    }}


# A GenericID can have differently named LION pieces. Preserve their exact
# original street/alternative names as small name variants within that unit,
# rather than selecting one name and changing existing hover information.
ordinary_pieces = map_streets.loc[~has_corridor]
generic_rows = json.loads(ordinary_pieces[
    ["GenericID", "SegmentID", "Street", "SAFStreetName"] + generic_tooltip_fields
].to_json(orient="records"))
generic_table = {"fields": generic_tooltip_fields + ["_Names"], "rows": {}}
name_indexes = {}
variant_numbers = []
for row in generic_rows:
    gid = row["GenericID"]
    # Nine retained pieces have no usable GenericID. Retain their original
    # missing-ID tooltip using SegmentID, without inventing an analysis unit.
    key = str(int(gid)) if gid is not None and gid > 0 else "missing:" + str(row["SegmentID"] or "").strip()
    values = [row[field] for field in generic_tooltip_fields]
    if key not in generic_table["rows"]:
        generic_table["rows"][key] = values + [[]]
        name_indexes[key] = {}
    else:
        assert generic_table["rows"][key][:-1] == values
    name_pair = (row["Street"], row["SAFStreetName"])
    if name_pair not in name_indexes[key]:
        name_indexes[key][name_pair] = len(name_indexes[key])
        generic_table["rows"][key][-1].append(list(name_pair))
    variant_numbers.append(name_indexes[key][name_pair])
map_streets["NameVariant"] = pd.Series(pd.NA, index=map_streets.index, dtype="Int64")
map_streets.loc[ordinary_pieces.index, "NameVariant"] = pd.array(variant_numbers, dtype="Int64")
tooltip_tables = {
    "GenericID": generic_table,
    "CorridorID": unit_tooltip_table(map_streets.loc[has_corridor], "CorridorID", corridor_tooltip_fields),
    "NODEID": unit_tooltip_table(intersections, "NODEID", node_tooltip_fields),
}
del generic_rows, name_indexes, ordinary_pieces


class ParkingTooltip(folium.GeoJsonTooltip):
    """Keep existing rows, then append positive parking and 311 categories."""

    def __init__(self, fields, aliases, categories, identifier):
        # Folium validates only the ID against the trimmed GeoJSON. All displayed
        # fields are supplied by the shared table rather than feature properties.
        super().__init__(fields=[identifier], aliases=[identifier])
        self.display_fields = fields
        self.display_aliases = aliases
        self.identifier = identifier
        self.parking_fields = [(column, label) for column, label, _ in categories]
        self.service_fields = [(column, label) for column, label, _ in service_categories]

    _template = folium.template.Template("""
    {% macro script(this, kwargs) %}
    {{ this._parent.get_name() }}.bindTooltip(function(layer) {
        let div = L.DomUtil.create('div');
        let featureProperties = layer.feature.properties;
        let identifier = {{ this.identifier | tojson }};
        let table = mapTooltipTables[identifier];
        let key = identifier === 'CorridorID' ? String(featureProperties[identifier]) :
            String(Number(featureProperties[identifier]));
        if (identifier === 'GenericID' &&
            (featureProperties.GenericID == null || Number(featureProperties.GenericID) <= 0)) {
            key = 'missing:' + String(featureProperties.SegmentID ?? '').trim();
        }
        let record = table.rows[key];
        let properties = Object.assign({}, featureProperties);
        if (record) {
            table.fields.forEach((field, i) => { properties[field] = record[i]; });
            if (identifier === 'GenericID') {
                let names = properties._Names[featureProperties.NameVariant];
                properties.Street = names[0];
                properties.SAFStreetName = names[1];
            }
        }
        let fields = {{ this.display_fields | tojson }};
        let aliases = {{ this.display_aliases | tojson }};
        let handleObject = value => value === null ? '' :
            (typeof value === 'object' ? JSON.stringify(value) : value);
        let rows = fields.map((field, i) =>
            `<tr><th>${aliases[i]}</th><td>${handleObject(properties[field])}</td></tr>`).join('');
        let positiveParking = {{ this.parking_fields | tojson }}.filter(
            entry => Number(properties[entry[0]]) > 0);
        if (positiveParking.length > 0) {
            rows += '<tr><th colspan="2">Parking violations — FY2020–2027</th></tr>';
            rows += positiveParking.map(entry =>
                `<tr><th>${entry[1]}:</th><td>${properties[entry[0]]}</td></tr>`).join('');
        }
        let positiveServices = {{ this.service_fields | tojson }}.filter(
            entry => Number(properties[entry[0]]) > 0);
        if (positiveServices.length > 0) {
            rows += '<tr><th colspan="2">311 service requests — 2020 onward</th></tr>';
            rows += positiveServices.map(entry =>
                `<tr><th>${entry[1]}:</th><td>${properties[entry[0]]}</td></tr>`).join('');
        }
        div.innerHTML = '<table>' + rows + '</table>';
        return div;
    }, {{ this.tooltip_options | tojavascript }});
    {% endmacro %}
    """)


# ----- 5. Create a map and draw the individual street segments -----
# Map centers use [latitude, longitude], in that order.
# prefer_canvas helps the browser draw a large number of lines.
# Use a light-blue water background beneath the shoreline-clipped land polygons.
street_map = folium.Map(
    location=[40.71, -73.94],
    zoom_start=10,
    tiles=None,
    prefer_canvas=True
)

# Embed shared unit records once, before binding the three tooltip callbacks.
shared_tooltips = MacroElement()
shared_tooltips.tables = tooltip_tables
shared_tooltips._template = Template("""
{% macro script(this, kwargs) %}
const mapTooltipTables = {{ this.tables | tojson }};
{% endmacro %}
""")
shared_tooltips.add_to(street_map)

# ----- Responsive navigation, outside the map's drawing area -----
# Only the header/menu use this font; existing map labels and tooltips retain
# their styling. The flex layout reserves the header's actual height and gives
# the map the rest of the viewport, including mobile browser height changes.
street_map.get_root().header.add_child(folium.Element("""
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Karla:wght@400&display=swap" rel="stylesheet">
"""))
street_map.get_root().header.add_child(folium.Element("""
<style>
html { overflow: hidden; }
html body {
    margin: 0; padding: 0; height: 100vh; height: 100dvh;
    display: flex; flex-direction: column; overflow: hidden;
}
.map-site-header {
    position: relative; z-index: 2000; flex: 0 0 auto;
    box-sizing: border-box; width: 100%; display: flex; justify-content: flex-end;
    /* Double the previous responsive height: two padding bands plus button. */
    min-height: calc(4 * clamp(.75rem, 1.5vw, 1.25rem) + 2.4 * clamp(1rem, 1.5vw, 1.25rem) + 1.6rem);
    align-items: center;
    padding: clamp(.75rem, 1.5vw, 1.25rem) clamp(1rem, 3vw, 2.5rem);
    background: #6abce2; color: #1A1A1A;
    font-family: 'Karla', Arial, sans-serif; font-weight: 400;
}
.map-about-button {
    display: inline-flex; align-items: center; gap: .65em;
    border: 0; border-radius: 0; background: transparent; color: inherit;
    padding: .4rem 0; cursor: pointer; font-family: inherit; font-weight: 400;
    font-size: clamp(1.125rem, 1.7vw, 1.4rem); line-height: 1.2; letter-spacing: .04em;
}
.map-hamburger { display: inline-flex; flex-direction: column; gap: .2em; width: 1.1em; }
.map-hamburger span { display: block; height: 2px; width: 100%; background: currentColor; }
.map-about-menu {
    position: absolute; top: 100%; right: clamp(1rem, 3vw, 2.5rem);
    max-width: calc(100vw - 2rem); min-width: min(15rem, calc(100vw - 2rem));
    padding: .5rem 0; background: #6abce2; color: #1A1A1A;
    box-shadow: 0 5px 12px rgba(0,0,0,.2);
    font-size: clamp(1rem, 1.4vw, 1.15rem); line-height: 1.4;
}
.map-about-menu[hidden] { display: none; }
.map-about-menu ul { list-style: none; margin: 0; padding: 0; }
.map-about-menu a { display: block; padding: .65rem 1.2rem; color: inherit; text-decoration: none; }
.map-about-menu a:hover, .map-about-button:hover { text-decoration: underline; }
.map-about-button:focus-visible, .map-about-menu a:focus-visible {
    outline: 2px solid #1A1A1A; outline-offset: 3px;
}
</style>
"""))
# Override Folium's default 100%-height map so it cannot extend below the page.
street_map.get_root().header.add_child(folium.Element(
    f"<style>#{street_map.get_name()} {{ flex: 1 1 0%; min-height: 0; height: auto !important; width: 100% !important; }}</style>"
))
street_map.get_root().html.add_child(folium.Element("""
<header class="map-site-header" id="map-site-header">
    <button class="map-about-button" id="map-about-button" type="button"
            aria-expanded="false" aria-controls="map-about-menu">
        <span>ABOUT</span>
        <span class="map-hamburger" aria-hidden="true"><span></span><span></span><span></span></span>
    </button>
    <nav class="map-about-menu" id="map-about-menu" aria-label="About" hidden>
        <ul>
            <li><a href="presentation.html">Presentation</a></li>
            <li><a href="paper.html">Paper</a></li>
            <li><a href="about-creator.html">About the creator</a></li>
        </ul>
    </nav>
</header>
"""))

navigation = MacroElement()
navigation._template = Template("""
{% macro script(this, kwargs) %}
(function () {
    const header = document.getElementById('map-site-header');
    const button = document.getElementById('map-about-button');
    const menu = document.getElementById('map-about-menu');
    function closeMenu(returnFocus) {
        menu.hidden = true;
        button.setAttribute('aria-expanded', 'false');
        if (returnFocus) button.focus();
    }
    button.addEventListener('click', function () {
        const opening = menu.hidden;
        menu.hidden = !opening;
        button.setAttribute('aria-expanded', String(opening));
    });
    // Capture clicks before Leaflet stops their propagation inside the map.
    document.addEventListener('click', function (event) {
        if (!header.contains(event.target)) closeMenu(false);
    }, true);
    document.addEventListener('keydown', function (event) {
        if (event.key === 'Escape' && !menu.hidden) {
            closeMenu(true);
            event.preventDefault();
        }
    });
    const navigationMap = {{ this._parent.get_name() }};
    navigationMap.zoomControl.setPosition('bottomright');
    // Remove only Leaflet's prefix; retain any data-source attribution.
    navigationMap.attributionControl.setPrefix(false);
    if (window.ResizeObserver) {
        const observer = new ResizeObserver(function () {
            requestAnimationFrame(function () { navigationMap.invalidateSize({pan: false}); });
        });
        observer.observe(navigationMap.getContainer());
    }
})();
{% endmacro %}
""")
navigation.add_to(street_map)


# ----- Shoreline-clipped borough land, beneath all LION linework -----
# The borough folder remains beside the repository in the workspace.
# These polygons are display-only; no analytical geography is rebuilt or clipped.
street_map.get_root().header.add_child(folium.Element(
    f"<style>#{street_map.get_name()} {{ background: #b8e2f4; }}</style>"
))
borough_file = project_folder.parent.parent / "borough_boundaries" / "nybb.shp"
borough_land = gpd.read_file(borough_file)[["geometry"]].to_crs(32618)
# Limit navigation to the borough extent plus five kilometers on each side.
# Use the projected CRS so the buffer is in meters, then convert the rectangle
# to Leaflet's latitude/longitude bounds. Existing fit_bounds and zoom limits
# below remain responsible for the initial view and maximum zoom.
land_west, land_south, land_east, land_north = borough_land.total_bounds
navigation_buffer_m = 5000
navigation_extent = gpd.GeoSeries([box(
    land_west - navigation_buffer_m, land_south - navigation_buffer_m,
    land_east + navigation_buffer_m, land_north + navigation_buffer_m
)], crs=borough_land.crs).to_crs(4326)
nav_west, nav_south, nav_east, nav_north = navigation_extent.total_bounds
street_map.options["maxBounds"] = [[nav_south, nav_west], [nav_north, nav_east]]
street_map.options["maxBoundsViscosity"] = 1.0
# Match the LION background's one-meter display simplification, retaining holes
# and island topology. Only this in-memory drawing copy is simplified.
borough_land.geometry = borough_land.geometry.simplify(1.0, preserve_topology=True)
borough_land = borough_land.to_crs(4326)
folium.map.CustomPane("borough_land", z_index=300, pointer_events=False).add_to(street_map)
folium.GeoJson(
    data=borough_land.to_json(drop_id=True),
    name="Borough land",
    pane="borough_land",
    style_function=lambda feature: {
        "fillColor": "#DCDDD3", "fillOpacity": 1, "stroke": False, "weight": 0
    },
    interactive=False,
    bubbling_mouse_events=False,
    smooth_factor=1
).add_to(street_map)
print(f"Borough background: {len(borough_land)} shoreline-clipped polygons; no outlines or interaction")
del borough_land


# ----- Reference background: the selection saved in LION - Generic.lyr -----
# ArcGIS .lyr files are binary. This file contains its definition query as a
# readable UTF-16 string. Recover that actual expression, rather than inferring
# filters from RB_Layer or from our separately filtered analytical network.
layer_file = project_folder / "lion" / "LION - Generic.lyr"
layer_strings = [match.group().decode("utf-16le") for match in
                 re.finditer(rb"(?:[\x20-\x7e]\x00){5,}", layer_file.read_bytes())]
layer_queries = [text for text in layer_strings
                 if re.fullmatch(r"SegmentTyp\s+in\s*\(.+\)", text, flags=re.IGNORECASE)]
if len(layer_queries) != 1:
    raise RuntimeError(f"Cannot read an unambiguous selection query from {layer_file}; no filters guessed")
background_query = layer_queries[0]
print(f"LION Generic background selection from .lyr: {background_query}")

# Start with the reference layer's query. In this LION release it is:
# SegmentTyp in ( 'B', 'G', 'E', 'F', 'U')
# This keeps the generic and non-street representations, rather than adding the
# separate physical roadbed layer. No analytical filters or assignments change.
background = gpd.read_file(project_folder / "lion" / "lion.gdb", layer="lion",
                           columns=["SegmentID", "SegmentTyp", "FeatureTyp"], where=background_query)
# Refine only the display background: retain the requested feature types and
# exclude faux connections. This whitelist also excludes ferry routes (F),
# railroads (1), census/district boundaries (3/7), and paper streets (5/9).
# Physical street and shoreline details remain muted gray. These attributes
# are not embedded in the geometry-only HTML layer below.
background = background.loc[
    background["FeatureTyp"].str.strip().isin(["0", "2", "6", "8", "A", "W", "C"])
    & background["SegmentTyp"].str.strip().ne("F")
].copy()
# Avoid drawing a gray background copy of analytical streets and corridors.
# Reuse their retained SegmentID membership, without comparing any geometries.
analytical_segment_ids = set(map_streets["SegmentID"].dropna().astype(str).str.strip())
background = background.loc[
    ~background["SegmentID"].astype(str).str.strip().isin(analytical_segment_ids)
].copy()
background_count = len(background)
if background_count == 0:
    raise RuntimeError("The recovered LION Generic query returned no features; background not rendered")
# Simplify only this cartographic copy by one meter, keeping source data intact.
# Six decimal places retain roughly decimeter coordinate precision. One combined
# MultiLineString avoids thousands of feature objects, IDs and attribute tables.
background = background.to_crs(32618)
background.geometry = background.geometry.simplify(1.0, preserve_topology=True)
background = background.to_crs(4326).explode(index_parts=False)
background_lines = [
    [[round(point[0], 6), round(point[1], 6)] for point in line.coords]
    for line in background.geometry
    if line is not None and not line.is_empty
]
background_data = {"type": "Feature", "properties": {},
                   "geometry": {"type": "MultiLineString", "coordinates": background_lines}}

# The analytical overlays use Leaflet's default overlay pane (z-index 400).
# This lower pane also blocks pointer events at the DOM level, so the background
# cannot intercept wide street hover areas or intersection tooltip events.
folium.map.CustomPane("lion_background", z_index=350, pointer_events=False).add_to(street_map)
folium.GeoJson(
    background_data,
    name="LION Generic background",
    pane="lion_background",
    style_function=lambda feature: {"color": "#c8c8c8", "weight": 1, "opacity": 0.65},
    interactive=False,
    bubbling_mouse_events=False,
    smooth_factor=1
).add_to(street_map)
print(f"Background: {background_count:,} reference features; geometry only, non-interactive")
# Release temporary tables once Folium has the compact drawing geometry.
del background, background_lines


# Define a basic drawing style. Folium calls this function for each feature.
# The feature argument contains one street's geometry and column values.
def street_style(feature):
    # GeoJSON stores column values inside a dictionary named "properties".
    # LION stores this field as text. str() also handles missing values safely.
    # strip() removes any spaces around the code before we compare it.
    level = str(feature["properties"]["Carto_Display_Level"]).strip()

    # Start with the default width for other values (including missing values).
    width = 1

    # Choose a visible width in pixels using this street's display level.
    if level == "10":
        width = 2.5
    elif level == "20":
        width = 1.75
    elif level == "30":
        width = 1.5

    # Keep cartographic widths; color now uses this unit type's crash percentile.
    return {"color": feature["properties"]["CrashColor"], "weight": width, "opacity": 0.75}


def intersection_style(feature):
    # Zoom code still controls radius/visibility; it does not overwrite the color.
    color = feature["properties"]["CrashColor"]
    return {"color": color, "fillColor": color}



# One Canvas path per roadway supplies both its visible stroke and hover area.
# Native tolerance adds 5.5 pixels around each half-stroke: the existing widths
# give an approximately 12–13.5 pixel hit area without painting wider lines.
analytical_renderer = MacroElement()
analytical_renderer._template = Template("""
{% macro script(this, kwargs) %}
const analyticalCanvas = L.canvas({tolerance: 5.5});
// Leaflet 1.9.3 shares tolerance across its renderer. Keep intersection hit
// radii exactly as before on this SAME canvas, avoiding stacked canvases that
// can intercept each other's mouse events. Only this marker method is adapted;
// roadway hit testing, drawing, event dispatch and priority remain native.
function intersectionClickTolerance() {
    return this.options.stroke ? this.options.weight / 2 : 0;
}
{% endmacro %}
""")
analytical_renderer.add_to(street_map)

# The two disjoint visible groups retain every original geometry exactly once.
# Add corridors second: Leaflet's native draw/hit order gives them priority over
# ordinary streets, matching the previous corridor hover layer. Both use the
# original colors, opacity and cartographic widths; corridor tooltips omit GenericID.
has_corridor = map_streets["CorridorID"].notna() & map_streets["CorridorID"].ne("")
folium.GeoJson(
    data=map_streets.loc[~has_corridor, ["SegmentID", "GenericID", "NameVariant", "Carto_Display_Level", "CrashColor", "geometry"]].to_json(),
    name="LION independent streets",
    style_function=street_style,
    renderer=JsCode("analyticalCanvas"),
    interactive=True,
    # Hover over a line to inspect its name and identifiers.
    tooltip=ParkingTooltip(
        categories=street_parking_categories, identifier="GenericID",
        # fields=["Street", "SAFStreetName", "GenericID", "CrashCount"],
        # aliases=["Street:", "Alternate name:", "GenericID:", "Address crashes (entire GenericID):"]
        fields=["Street", "SAFStreetName", "GenericID", "CrashCount", "CrashPercentileLabel"],
        aliases=["Street:", "Alternate name:", "GenericID:", "Assigned crashes:", "Street percentile:"]
    ),
    # Disable Folium/Leaflet's display simplification; keep the full linework.
    smooth_factor=0
).add_to(street_map)

# Every piece of a given corridor uses the same lookup name and ID, so hovering
# anywhere along that corridor shows identical information, regardless of piece.
folium.GeoJson(
    data=map_streets.loc[has_corridor, ["SegmentID", "CorridorID", "Carto_Display_Level", "CrashColor", "geometry"]].to_json(),
    name="LION corridors",
    style_function=street_style,
    renderer=JsCode("analyticalCanvas"),
    interactive=True,
    tooltip=ParkingTooltip(
        categories=[], identifier="CorridorID",  # Corridors have no parking section.
        fields=["CorridorName", "CorridorID", "CrashCount", "CrashPercentileLabel"],
        aliases=["Corridor:", "CorridorID:", "Assigned crashes:", "Corridor percentile:"]
    ),
    smooth_factor=0
).add_to(street_map)

# Create intersection circles, initially hidden until the zoom code sizes them.
# CircleMarker uses pixels; Circle would use a radius measured in meters.
# stroke=False avoids an outline making the tiny circles appear larger.
# Visible markers receive mouse events for their own intersection tooltips.
# The zoom code disables interaction when the circles are hidden.
intersection_layer = folium.GeoJson(
    data=intersections[["NODEID", "CrashColor", "geometry"]].to_json(),
    name="Candidate intersections",
    style_function=intersection_style,
    renderer=JsCode("analyticalCanvas"),
    on_each_feature=JsCode("function(feature, layer) { layer.options.renderer = analyticalCanvas; layer._clickTolerance = intersectionClickTolerance; }"),
    marker=folium.CircleMarker(
        radius=0,
        stroke=False,
        fill=True,
        fill_color="#111111",
        fill_opacity=1,
        interactive=False
    ),
    tooltip=ParkingTooltip(
        categories=node_parking_categories, identifier="NODEID",
        # fields=["NODEID", "IntersectingStreets", "CrashCount"],
        # aliases=["Node ID:", "Intersecting streets:", "Intersection crashes:"]
        fields=["NODEID", "IntersectingStreets", "CrashCount", "CrashPercentileLabel"],
        aliases=["Node ID:", "Intersecting streets:", "Assigned crashes:", "Intersection percentile:"]
    ),
    interactive=True
).add_to(street_map)

# Each legend uses its own numeric range, so equal colors across the two layers
# do not necessarily represent equal counts. Both include zero-count features.
# segment_colors.add_to(street_map)
# intersection_colors.add_to(street_map)

# The color key is shared, but each unit type has its OWN ranked population.
# A red corridor is not necessarily the same crash count as a red intersection.
street_map.get_root().html.add_child(folium.Element("""
<div style="position:fixed;bottom:20px;left:15px;z-index:9999;background:white;
 padding:12px;border:1px solid #777;font:13px sans-serif;max-width:340px">
<b>Assigned crash-count percentile (2020 onward)</b><br>
Calculated separately for intersections, ordinary streets, and corridors.<br><br>
<span style="color:#e51f1f">&#9632;</span> 75–100th percentile (positive counts)<br>
<span style="color:#f2a134">&#9632;</span> 50–&lt;75th percentile (positive counts)<br>
<span style="color:#f7e379">&#9632;</span> 25–&lt;50th percentile (positive counts)<br>
<span style="color:#bbdb44">&#9632;</span> 0–&lt;25th percentile (positive counts)<br>
<span style="color:#44ce1b">&#9632;</span> Zero assigned crashes<br>
<span style="color:#999999">&#9632;</span> Missing geographic ID<br><br>
Only positive-count units enter percentile calculations.<br>
Ties share their lowest rank.<br>
Colors show relative counts, not traffic-adjusted risk.
</div>
"""))

# total_bounds returns [west, south, east, north] for the complete network.
# fit_bounds adjusts the initial view to include every retained segment.
west, south, east, north = map_streets.total_bounds
street_map.fit_bounds([[south, west], [north, east]])

# Use the fitted starting zoom as the minimum, and allow five steps closer.
# The browser calculates the starting zoom from the map's screen size.
# This JavaScript runs after fit_bounds, so the limits match that first view.
zoom_limits = MacroElement()
# Pass the intersection layer to the template so JavaScript can resize its points.
zoom_limits.intersections = intersection_layer
zoom_limits._template = Template("""
{% macro script(this, kwargs) %}
var mapForZoomLimits = {{ this._parent.get_name() }};
var startingZoom = mapForZoomLimits.getZoom();
mapForZoomLimits.setMinZoom(startingZoom);
mapForZoomLimits.setMaxZoom(startingZoom + 5);
// Open at the third farthest level; setZoom keeps the current camera center.
mapForZoomLimits.setZoom(startingZoom + 2, {animate: false});

// The six zoom levels have offsets 0, 1, 2, 3, 4, 5 from the minimum zoom.
// The first three hide intersections; keep the current 1, 2, 3 pixel radii.
var intersectionMarkers = {{ this.intersections.get_name() }};
function updateIntersectionSizes() {
    var zoomOffset = mapForZoomLimits.getZoom() - startingZoom;
    var radius = 0;
    if (zoomOffset >= 5) {
        radius = 3;
    } else if (zoomOffset >= 4) {
        radius = 2;
    } else if (zoomOffset >= 3) {
        radius = 1;
    }

    // Change every marker's screen radius without changing its coordinates.
    // Also hide its fill at radius zero so no residual dot is drawn.
    intersectionMarkers.eachLayer(function(marker) {
        marker.setRadius(radius);
        marker.setStyle({fillOpacity: radius === 0 ? 0 : 1});
        // Hidden intersections should not intercept street tooltip events.
        marker.options.interactive = radius > 0;
    });
}

// Set the initial appearance and update it whenever a zoom finishes.
updateIntersectionSizes();
mapForZoomLimits.on('zoomend', updateIntersectionSizes);
{% endmacro %}
""")
zoom_limits.add_to(street_map)

# ----- 6. Save the map, then open the HTML file in a browser -----
map_file = project_folder / "nyc_lion_map.html"
street_map.save(str(map_file))
resulting_html_size = map_file.stat().st_size
if original_html_size:
    reduction = 100 * (original_html_size - resulting_html_size) / original_html_size
    print(f"HTML size: {original_html_size:,} -> {resulting_html_size:,} bytes ({reduction:.2f}% reduction)")
print(f"Analytical objects: {len(map_streets):,} roadway paths + {len(intersections):,} intersection markers = {len(map_streets) + len(intersections):,}")
print(f"Geographic framework: {framework_file}")
print(f"Interactive map saved to: {map_file}")
print("Open the HTML file in your browser. Pan, zoom, and hover over streets.")
# This full-network HTML can take a little time to load in the browser.
