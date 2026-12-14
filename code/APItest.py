import requests
import pandas as pd

url = "https://data.cityofnewyork.us/resource/erm2-nwe9.json"

params = {
    "$limit": 10000,
    "$order": "created_date"
}

response = requests.get(url, params=params, timeout=30)

print(response.status_code)

data = response.json()
df = pd.DataFrame(data)

print(df.shape)
print(df["descriptor"].nunique())
print(df["descriptor"].dropna().unique())