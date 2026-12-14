# NYC MapLibre + PMTiles rendering prototype

This separate prototype reads existing production geography/counts and preserves the Folium website. It does not rebuild the geographic framework or assign any observations. All browser dependencies are vendored locally; no account, API key, Node installation, or external basemap service is needed.

## Open from VS Code

In the terminal at `/Users/foxkloske/Desktop/DataScienceFolder`, run:

```sh
.venv-1/bin/python DataScienceCapstone/code/maplibre_prototype/serve.py
```

Open **http://127.0.0.1:8000/** in Chrome, Edge, Firefox or Safari with WebGL enabled. The server may already be running from setup; in that case open the URL directly. Stop a terminal-launched server with Ctrl+C. If port 8000 is occupied, append `--port 8001` and open http://127.0.0.1:8001/ instead.

Do not double-click index.html or substitute an HTTP server without Range support. PMTiles requires byte-range responses. The supplied standard-library Python server binds only to localhost, supports GET/HEAD, 206 responses, ETags, invalid-range handling and CORS, and serves only this prototype directory. It is a development server, not an Internet-facing production server.

## What is displayed

- The same 142,705 retained roadway geometry pieces, including independent ramps and all 54 corridors.
- The same 42,891 physical intersections.
- The same 37,050 non-overlapping LION background features, using the recovered `LION - Generic.lyr` query, approved FeatureTyp whitelist, faux exclusion and analytical SegmentID membership exclusion.
- The five shoreline-clipped borough polygons from `../../../borough_boundaries/nybb.shp`.
- Water `#b8e2f4`, land `#DCDDD3` without outlines, muted gray LION background, current crash percentile colors, roadway widths 2.5/1.75/1.5/1 pixels and opacity 0.75.
- Independent streets below corridors, intersections above roadways, the five-kilometer navigation buffer, bottom-right zoom controls, and the initial third-farthest view.

MapLibre derives its camera from the same retained-network bounding box and map viewport. The Leaflet/MapLibre 256/512-pixel zoom scale difference is accounted for. Five closer zoom steps are configured; the initial offset is +2. Intersections are hidden at offsets 0–2, then have radii 1, 2 and 3 pixels. Rotation/pitch/world wrapping are disabled. Zoom gestures snap to the configured steps. MapLibre's native maxBounds handling may constrain the farthest view differently on wide/narrow viewports; it is not Leaflet's maxBoundsViscosity behavior.

Only viewport tiles are fetched and decoded. WebGL style layers draw tile batches; no per-road Leaflet objects are created. The PMTiles archive is not downloaded wholesale. Clicking a feature opens a minimal ID/crash-count popup. Full hover tooltips, the ABOUT interface and dataset switching are deliberately outside this initial rendering prototype.

## Retained analytical information

`assets/tooltip-lookups.json.gz` contains the exact existing GenericID/CorridorID/NODEID shared lookup tables extracted from the current Folium HTML. It retains crash counts/percentile labels, parking categories, 311 categories, and per-piece street-name variants. There are 88,654 valid GenericID entries plus nine compatibility entries for pieces lacking GenericID, 54 CorridorIDs, and 42,891 NODEIDs. The file is **not fetched during initial rendering**. The server supplies Content-Encoding: gzip, so future integration can use `fetch('assets/tooltip-lookups.json.gz').then(r => r.json())` on demand.

Tiles preserve SegmentID, GenericID, CorridorID, NodeIDFrom/NodeIDTo and analysis role for roadways, NODEID for intersections, and NameVariant references. String IDs retain their identity. PieceID/native vector-tile IDs distinguish retained pieces even where SegmentID repeats; roadway PieceID is the one-based row order in the current retained framework. Analysis-unit IDs remain authoritative. Counts must never be calculated by counting clipped tile fragments.

## Generated assets and preservation

`assets/nyc.pmtiles` is one archive with four source layers: roadways, intersections, lion_background and borough_land, zooms 7–15. All 142,705 roadway IDs, 42,891 node IDs, 37,050 background IDs and five borough IDs were found at maximum zoom. See `assets/manifest.json` for coverage, build settings, source hashes and asset bytes. The protected-file hash assertion confirmed map.py, nyc_lion_map.html, production geographic packages and crash count CSVs stayed unchanged.

Feature dropping by density, point drop rate, feature caps or tile byte limits is disabled. Features are not clustered, coalesced, dissolved or replaced by analysis units. Analytical input geometry is not simplified; the existing one-meter simplification is retained only for display background/borough copies. Vector tiles necessarily clip and quantize coordinates. Very short/subpixel geometry can collapse at lower zooms; maximum-zoom ID coverage was checked. Buffers can duplicate a feature across adjacent tiles, so feature query results may contain repeated IDs.

Keeping all features and high detail yields a larger archive than an aggressively generalized basemap. Dense low-zoom tiles can still be substantial. No performance benchmark was run. The page reached its ready state in a local browser smoke check, and the server's byte-range/PMTiles header responses were verified.

## Files and rebuilding (only when display assets need updating)

- `index.html`, `app.js`, `style.css`: small static viewer; no build system.
- `serve.py`: Python standard-library Range server.
- `build_assets.py`: presentation-only export and tile generation.
- `vendor/`: MapLibre GL JS 5.6.0 and PMTiles JS 4.5.0, version metadata and licenses.
- `requirements.txt`: two additional build packages installed into the existing `.venv-1`: tippecanoe 2.72.0 and pmtiles 3.8.2. Existing pandas, GeoPandas and Shapely are reused.

The completed tiles are already present. Launching the server does not rebuild them. To rebuild later from existing processed inputs:

```sh
.venv-1/bin/python -m pip install -r DataScienceCapstone/code/maplibre_prototype/requirements.txt
.venv-1/bin/python DataScienceCapstone/code/maplibre_prototype/build_assets.py
```

The builder never imports/executes map.py, writes production count files, or calls any assignment/geographic construction pipeline. It reads the existing Folium HTML solely for the retained lookup JSON. Temporary GeoJSON tile inputs are removed automatically. Refresh the browser after an intentional asset rebuild.

For eventual public deployment, the viewer can be static-hosted and the archive placed on a range-capable object-storage/CDN endpoint with proper CORS. The Python server is not required in production. Hosting configuration and full tooltip/UI integration are future steps.

References: https://docs.protomaps.com/pmtiles/maplibre and https://docs.protomaps.com/pmtiles/create .
