# Identify named corridors within the same filtered LION network used by map.py.
# Run: .venv-1/bin/python DataScienceCapstone/code/CreateCorridors.py
# This does not change LION, map.py, or crash assignments.

from pathlib import Path
import geopandas as gpd
import pandas as pd
from shapely.geometry import Polygon

folder = Path(__file__).resolve().parent
output_folder = folder / "corridors"
output_folder.mkdir(exist_ok=True)

# This is your manually reviewed list. Different names ALWAYS get different IDs.
# Existing IDs are preserved through corridor_lookup.csv on subsequent runs.
reviewed_names = [
    "ALEXANDER HAMILTON BRIDGE",
    "BAYONNE BRIDGE",
    "BELT PARKWAY",
    "BROADWAY BRIDGE",
    "BRONX RIVER PARKWAY",
    "BROOKLYN BRIDGE",
    "BROOKLYN QUEENS EXPRESSWAY",
    "BROOKLYN QUEENS EXPRESSWAY EAST",
    "BROOKLYN QUEENS EXPRESSWAY WEST",
    "BRUCKNER EXPRESSWAY",
    "CLEARVIEW EXPRESSWAY",
    "CROSS BAY VETERANS MEMORIAL BRDG",
    "CROSS BRONX EXPRESSWAY",
    "CROSS ISLAND PARKWAY",
    "DR M L KING JR EXPRESSWAY",
    "ED KOCH QUEENSBORO BRIDGE",
    "FLUSHING BRIDGE",
    "FRANKLIN D ROOSEVELT DRIVE",
    "GEORGE WASHINGTON BRIDGE",
    "GOETHALS BRIDGE",
    "GOWANUS EXPRESSWAY",
    "GRAND CENTRAL PARKWAY",
    "HARLEM RIVER DRIVE",
    "HENRY HUDSON BRIDGE",
    "HENRY HUDSON PARKWAY",
    "HUGH L CAREY TUNNEL",
    "HUTCHINSON RIVER PARKWAY",
    "HUTCHINSON RIVER PARKWAY BRIDGE",
    "JACKIE ROBINSON PARKWAY",
    "KOREAN WAR VETS PARKWAY",
    "KOSCIUSZKO BRIDGE",
    "LITTLE NECK BRIDGE",
    "LONG ISLAND EXPRESSWAY",
    "MAJOR DEEGAN EXPRESSWAY",
    "MANHATTAN BRIDGE",
    "MARINE PY-GIL HODGES MEMORIAL BR",
    "MILL BASIN BRIDGE",
    "MOSHOLU PARKWAY",
    "NASSAU EXPRESSWAY",
    "NEW ENGLAND THRUWAY",
    "OUTERBRIDGE CROSSING",
    "PROSPECT EXPRESSWAY",
    "QUEENS MIDTOWN TUNNEL",
    "ROBERT F KENNEDY BRIDGE",
    "ROCKAWAY FREEWAY",
    "STATEN ISLAND EXPRESSWAY",
    "THROGS NECK BRIDGE",
    "THROGS NECK EXPRESSWAY",
    "VAN WYCK EXPRESSWAY",
    "VERRAZZANO BRIDGE",
    "WEST SHORE EXPRESSWAY",
    "WHITESTONE BRIDGE",
    "WHITESTONE EXPRESSWAY",
    "WILLIAMSBURG BRIDGE"
]
assert len(reviewed_names) == len(set(reviewed_names)), "Duplicate corridor names"

# Build a permanent lookup that can also record names with no matching features.
# :03d pads each new ID's number with zeros (001, 002...).
# On reruns, preserve existing IDs by name, even if the list order changes.
lookup_file = output_folder / "corridor_lookup.csv"
existing_ids = {}
if lookup_file.exists():
    previous = pd.read_csv(lookup_file, dtype=str)
    assert previous["CorridorID"].is_unique and previous["CorridorName"].is_unique
    existing_ids = dict(zip(previous["CorridorName"], previous["CorridorID"]))
next_number = max([int(value.removeprefix("COR")) for value in existing_ids.values()], default=0) + 1
rows = []
for name in reviewed_names:
    if name not in existing_ids:
        existing_ids[name] = f"COR{next_number:03d}"
        next_number = next_number + 1
    rows.append({"CorridorID": existing_ids[name], "CorridorName": name})
lookup = pd.DataFrame(rows)

# Read source attributes, then reproduce map.py's selection BEFORE assigning IDs.
# lion_generic_streets.gpkg is an earlier, broader export, so do not use it here.
# Reading the source never changes it. All original columns remain available.
lion = gpd.read_file(folder / "lion" / "lion.gdb", layer="lion")

# G/B selects the generic representation. The other conditions are the current
# map's street, roadway-type, and traffic-direction filters, without additions.
filtered_streets = lion[
    lion["RB_Layer"].isin(["G", "B"])
    & lion["FeatureTyp"].eq("0")
    & lion["RW_TYPE"].str.strip().isin(["1", "2", "3", "4", "9"])
    & ~lion["TrafDir"].fillna("").str.strip().isin(["P", ""])
].copy()

# Apply the same Governors and Rikers polygons as map.py. Each polygon begins
# in longitude/latitude, then transforms to LION's CRS before testing within.
# Only fully contained segments are excluded; crossing geometries stay intact.
exclusion_polygons = {
    "Governors": [(-74.010598, 40.687670), (-74.015073, 40.696890),
                  (-74.030863, 40.685042), (-74.022636, 40.681124)],
    "Rikers": [(-73.889664, 40.780087), (-73.861012, 40.790285),
               (-73.896459, 40.801918)]
}
for label, coordinates in exclusion_polygons.items():
    polygon = gpd.GeoSeries([Polygon(coordinates)], crs="EPSG:4326")
    polygon = polygon.to_crs(filtered_streets.crs).iloc[0]
    inside = filtered_streets.geometry.within(polygon)
    print(f"{label}: excluded {inside.sum():,} segment rows")
    filtered_streets = filtered_streets[~inside].copy()
print(f"Starting filtered network: {len(filtered_streets):,} segment rows")

# Match the primary Street field exactly, apart from surrounding whitespace.
# No aliases, fuzzy spelling, direction removal, or abbreviation expansion:
# BQE EAST, BQE WEST, and BQE remain three separate corridor units.
# Street itself stays unchanged; this temporary key is only used for lookup.
matching_names = filtered_streets["Street"].fillna("").str.strip()
name_to_id = dict(zip(lookup["CorridorName"], lookup["CorridorID"]))
corridor_segments = filtered_streets[matching_names.isin(reviewed_names)].copy()
corridor_segments["CorridorID"] = matching_names.loc[corridor_segments.index].map(name_to_id)

# One SegmentID can occur on multiple LION records (special address variants).
# Keep those rows and their geometries; report rows AND distinct segment IDs.
counts = corridor_segments.groupby("CorridorID").agg(
    LIONRows=("SegmentID", "size"), UniqueSegmentIDs=("SegmentID", "nunique")
).reset_index()
lookup = lookup.merge(counts, on="CorridorID", how="left", validate="one_to_one")
for column in ["LIONRows", "UniqueSegmentIDs"]:
    lookup[column] = lookup[column].fillna(0).astype(int)

# Save a separate spatial dataset. No dissolving or aggregation of geometries.
spatial_file = output_folder / "lion_corridor_segments.gpkg"
corridor_segments.to_file(spatial_file, layer="corridor_segments", driver="GPKG", mode="w")
lookup.to_csv(lookup_file, index=False)

# A compact crosswalk links each source record's identifiers to the corridor.
# It includes RB_Layer to document the retained generic representation.
corridor_segments[["CorridorID", "Street", "SegmentID", "GenericID", "RB_Layer"]].to_csv(
    output_folder / "corridor_segment_crosswalk.csv", index=False
)

# Basic checks ensure we neither merge names nor lose matching source rows.
assert len(corridor_segments) == matching_names.isin(reviewed_names).sum()
assert corridor_segments["CorridorID"].notna().all()
assert corridor_segments.assign(NameKey=corridor_segments.Street.str.strip()).groupby(
    "CorridorID")["NameKey"].nunique().eq(1).all()
assert corridor_segments.geometry.equals(lion.loc[corridor_segments.index].geometry)
assert lookup["LIONRows"].sum() == len(corridor_segments)

print(f"Reviewed corridor names: {len(lookup):,}")
print(f"Names found in filtered network: {lookup['LIONRows'].gt(0).sum():,}")
print(f"Matching LION rows: {len(corridor_segments):,}")
print(f"Distinct matching SegmentIDs: {corridor_segments.SegmentID.nunique():,}")
print("\nCorridor lookup:\n" + lookup.to_string(index=False))
missing = lookup[lookup["LIONRows"] == 0]
print("\nNames with no matches: " + (", ".join(missing["CorridorName"]) if len(missing) else "None"))
print(f"\nSaved corridor data to: {output_folder}")
