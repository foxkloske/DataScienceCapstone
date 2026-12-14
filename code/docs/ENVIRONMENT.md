# Working environment

Recorded on December 12, 2026: Python 3.14.0, macOS-14.4-arm64-arm-64bit-Mach-O, architecture arm64.
The existing workspace `.venv-1` is the production environment. `requirements-lock.txt` records all installed Python packages with exact versions; no package was upgraded.

To recreate an environment from the workspace directory:

```sh
python3.14 -m venv .venv-recreated
.venv-recreated/bin/python -m pip install -r DataScienceCapstone/code/requirements-lock.txt
.venv-recreated/bin/python DataScienceCapstone/code/RunPipeline.py --use-crash-snapshot
```

Installation requires package availability and compatible platform wheels. The lock file is a version snapshot, not a wheel archive or hash-locked installer. Pyogrio/GDAL and PyProj/PROJ provide geospatial I/O and CRS support. The preserved existing environment remains the tested installation; a fresh installation has not been attempted.

With cached observations present the pipeline need not download crashes. Folium HTML still loads browser JavaScript/CSS from external CDNs. Python environments `.venv` and `.venv-2`, 311 exploration, original data, and uncertain-purpose files were retained.
