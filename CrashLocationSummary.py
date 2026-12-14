# Summarize NYPD crash location information for January 1, 2020 onward.
# NYC's API counts the records on its server: we do not download millions of rows.
# These results cover ALL records meeting the date filter, not a 1,000-row sample.
# No crashes are matched to LION segments or intersection nodes in this script.

# ----- 1. Import tools and choose the data source -----
# requests sends HTTP requests to the NYC Open Data API.
import requests

# pandas organizes our results into tables and saves them as CSV files.
import pandas as pd

# Path lets us save results next to this script, regardless of where it is run.
from pathlib import Path

url = "https://data.cityofnewyork.us/resource/h9gi-nx95.json"
output_folder = Path(__file__).resolve().parent

# IMPORTANT: The API street field names differ from the displayed column labels!
# ON STREET NAME    -> on_street_name
# CROSS STREET NAME -> off_street_name
# OFF STREET NAME   -> cross_street_name
# The category definitions below follow the displayed labels, not the API names.

# ----- 2. Describe the date filter and what counts as populated -----
# These strings use SoQL, the API's query language (not Python expressions).
# >= includes January 1 itself. No upper date limit is imposed.
date_filter = "crash_date >= '2020-01-01T00:00:00'"

# trim removes surrounding whitespace; coalesce replaces null with empty text.
# != '' checks for a nonempty value, treating whitespace-only values as empty.
on_present = "coalesce(trim(on_street_name), '') != ''"
cross_present = "coalesce(trim(off_street_name), '') != ''"
address_present = "coalesce(trim(cross_street_name), '') != ''"

# Both coordinates must exist AND neither may be zero.
# coalesce(..., false) ensures a null coordinate never counts as valid.
# This definition does not check whether a point falls inside NYC boundaries.
valid_coordinates = "coalesce(latitude != 0 AND longitude != 0, false)"

# ----- 3. Ask for counts by street-name presence and coordinate validity -----
# There are at most 16 groups: three present/empty street fields and one
# valid/invalid coordinate flag (2 x 2 x 2 x 2).
# Grouping gives us the information needed to classify every observation.
summary_params = {
    # 'as' assigns readable names to computed columns in the API response.
    # count(*) counts all observations within each combination of flags.
    "$select": (
        on_present + " as has_on, "
        + cross_present + " as has_cross, "
        + address_present + " as has_address, "
        + valid_coordinates + " as valid_coordinates, count(*) as crashes"
    ),
    "$where": date_filter,
    "$group": (
        on_present + ", " + cross_present + ", "
        + address_present + ", " + valid_coordinates
    )
}

# timeout allows extra time for the server to count the full date-filtered data.
response = requests.get(url, params=summary_params, timeout=180)
response.raise_for_status()  # Stop if the API returned an HTTP error.
summary_groups = response.json()  # Convert JSON to a list of Python dictionaries.

# ----- 4. Classify every group, applying your rules in priority order -----
# A dictionary holds the running total for each of the four categories.
counts = {
    "Intersection": 0,
    "Street address": 0,
    "Street only": 0,
    "No street information": 0
}

# Keep a second counter for records with valid coordinates within each category.
valid_counts = {
    "Intersection": 0,
    "Street address": 0,
    "Street only": 0,
    "No street information": 0
}

for group in summary_groups:
    # The API returns boolean flags as True/False, and counts as text.
    # int converts the count to a whole number so we can add it.
    group_count = int(group["crashes"])

    # CROSS takes priority even if the record also has an OFF street address.
    if group["has_cross"]:
        category = "Intersection"
    # elif means 'otherwise, if': CROSS is already known to be empty here.
    elif group["has_address"]:
        category = "Street address"
    # Here, both CROSS and OFF are empty; only ON can provide street information.
    elif group["has_on"]:
        category = "Street only"
    # All three street-name fields are empty if none of the tests above passed.
    else:
        category = "No street information"

    # Each group goes into exactly one category, so categories cannot overlap.
    counts[category] = counts[category] + group_count
    if group["valid_coordinates"]:
        valid_counts[category] = valid_counts[category] + group_count

# ----- 5. Calculate percentages and create the summary table -----
# The sum of the four category counts is the total number of eligible crashes.
total_crashes = sum(counts.values())
summary_rows = []  # Start an empty list; append will add one row at a time.

for category in counts:
    count = counts[category]
    valid_count = valid_counts[category]

    # Category percentage uses ALL eligible crashes as its denominator.
    # Valid-coordinate percentage uses only that category as its denominator.
    # Avoid division by zero if a category (or the entire result) is empty.
    category_percent = 100 * count / total_crashes if total_crashes else 0
    valid_percent = 100 * valid_count / count if count else None

    summary_rows.append({
        "category": category,
        "crashes": count,
        "percent_of_crashes": category_percent,
        "valid_coordinate_crashes": valid_count,
        "percent_with_valid_coordinates": valid_percent
    })

summary = pd.DataFrame(summary_rows)
print(f"\nCrashes dated January 1, 2020 onward: {total_crashes:,}")
# round affects this printed copy only; the calculations retain full precision.
print(summary.round(2).to_string(index=False))
print("Valid coordinates means both values are non-null and nonzero.")

# ----- 6. Get the 20 most frequent names in the street-only category -----
# NOT reverses a condition. Parentheses keep each condition together.
# This repeats exactly the Street only definition, with the same date filter.
street_only_filter = (
    date_filter + " AND (" + on_present + ")"
    + " AND NOT (" + cross_present + ")"
    + " AND NOT (" + address_present + ")"
)

# Normalize surrounding spaces and capitalization before counting names.
# Internal spacing and spelling variations are left as recorded in the source.
clean_street_name = "upper(trim(on_street_name))"
top_params = {
    "$select": clean_street_name + " as on_street_name, count(*) as crashes",
    "$where": street_only_filter,
    "$group": clean_street_name,
    # Highest counts first; alphabetical order breaks ties consistently.
    "$order": "crashes DESC, on_street_name ASC",
    "$limit": 20
}

top_response = requests.get(url, params=top_params, timeout=180)
top_response.raise_for_status()
top_streets = pd.DataFrame(top_response.json(), columns=["on_street_name", "crashes"])
# Convert text counts from the API into numbers in the saved table.
top_streets["crashes"] = pd.to_numeric(top_streets["crashes"])
print("\nTop 20 ON STREET NAME values among street-only crashes:")
print(top_streets.to_string(index=False))

# ----- 7. Save the results as separate, clearly labeled summary files -----
# The original crash dataset, the existing sample CSV, and LION remain unchanged.
summary_file = output_folder / "nyc_crash_location_summary_2020_onward.csv"
top_file = output_folder / "nyc_crash_street_only_top20_2020_onward.csv"
summary.to_csv(summary_file, index=False, float_format="%.2f")
top_streets.to_csv(top_file, index=False)
print(f"\nSaved category summary to: {summary_file}")
print(f"Saved top street names to: {top_file}")
