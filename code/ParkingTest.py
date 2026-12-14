# Test the NYC parking violations API without downloading the full dataset.
# Run from the workspace folder:
# .venv-1/bin/python DataScienceCapstone/code/ParkingTest.py

# requests sends an HTTP request to NYC Open Data.
import requests


# Change this ID when testing a different fiscal year's dataset.
# pvqr-7yc4 is Parking Violations Issued – Fiscal Year 2027.
DATASET_ID = "pvqr-7yc4"

# This is the JSON resource endpoint for the dataset in the supplied query URL.
# It uses the same /resource/ request approach as our crash-processing code.
API_URL = f"https://data.cityofnewyork.us/resource/{DATASET_ID}.json"


def main():
    # Ask for at most ONE observation. There is no pagination or bulk download.
    parameters = {"$limit": 1}

    try:
        # Stop waiting after 30 seconds of network inactivity.
        response = requests.get(API_URL, params=parameters, timeout=30)

        # Treat an HTTP error (such as 403 or 404) as a failed request.
        response.raise_for_status()

        # Convert the JSON response into Python objects.
        observations = response.json()
    except requests.RequestException as error:
        print(f"API connection failed: {error}")
        return 1
    except ValueError:
        print("The API responded, but its response was not valid JSON.")
        return 1

    # The resource endpoint should return a list containing zero or one record.
    # Check the response before assuming that the connection test succeeded.
    if not isinstance(observations, list) or len(observations) > 1:
        print("Unexpected API response: expected a list with at most one observation.")
        return 1
    if observations and not isinstance(observations[0], dict):
        print("Unexpected API response: the observation was not a JSON object.")
        return 1

    print(f"Connection successful: HTTP {response.status_code}")
    print(f"Dataset ID: {DATASET_ID}")
    print(f"Observations received: {len(observations)}")
    if not observations:
        print("The connection worked, but no observations were returned.")

    # Nothing is saved to disk or assigned to a geographic unit.
    return 0


# Run the test only when this file is executed directly, not when imported.
if __name__ == "__main__":
    raise SystemExit(main())
