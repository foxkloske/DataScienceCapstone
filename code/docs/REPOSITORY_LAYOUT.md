# Repository layout after history reconciliation

Academic PDFs remain at the repository root. `.gitignore` and `.git/` also remain at the root. All technical source, documentation, approved configuration, ignored datasets, caches, analytical outputs, and generated websites are under `code/`.

From the workspace directory containing DataScienceCapstone and .venv-1, launch the website with:

```sh
.venv-1/bin/python DataScienceCapstone/code/maplibre_prototype/serve.py
```

Open http://127.0.0.1:8000/. Existing generated assets are retained; serving does not regenerate them.

The complete crash/geography/Folium pipeline command is now:

```sh
.venv-1/bin/python DataScienceCapstone/code/RunPipeline.py --use-crash-snapshot
```

Other processing commands in the active README and methodology documentation use the same `DataScienceCapstone/code/` prefix. Do not run pipelines merely to launch the website.

The existing Python environment `.venv-1/` and shared `borough_boundaries/nybb.shp` input remain beside the repository in the workspace. The two borough readers explicitly resolve that unchanged external location. All project-local datasets moved together with their scripts, preserving script-relative dependencies. Historical documentation retains its original paths as a historical record.

The reorganization used filesystem renames for project files, including ignored data. Validation checked all 624 ignored preexisting files for unchanged sizes and modification times, parsed Python source without execution, verified external input/environment paths, and tested website responses and PMTiles byte ranges. No observations, geographic frameworks, tiles, or analytical results were rebuilt.

The remote history was incorporated with a merge commit, preserving both branches. The previously missing tracked bibliography and topic PDFs were restored, and all six academic PDFs remain at the root.
