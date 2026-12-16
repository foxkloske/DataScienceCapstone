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

### Cumulative calendar-year tooltip assets

Generate the seven 2020–2026 through 2026 cumulative files without touching the current lookup or PMTiles:

```sh
.venv-1/bin/python DataScienceCapstone/code/maplibre_prototype/build_assets.py --period-lookups-only
```

This reads only `calendar_year_counts/` plus the existing tooltip lookup for static names, name variants and ID structure. `period_lookups.py` reads existing category literals from `map.py` without executing it. Outputs are `assets/tooltip-lookups-YYYY-2026.json.gz` and `assets/period-lookups-manifest.json`. The frontend does not yet use these files.

Each file retains the existing unit tables/fields and adds numeric `CrashPercentile`, `ParkingPercentile`, `ServicePercentile` and corresponding `*Color` fields where applicable. Percentiles rank positive units separately by dataset/unit/period, with minimum-rank ties. Two-decimal `*PercentileLabel` fields support existing tooltips; colors use the full-precision ranks. Zero units have null numeric ranks and green colors. Missing-ID compatibility pieces are gray and unranked. Parking fields remain absent for corridors (not measured). No individual category percentiles are calculated.

All periods end in calendar 2026: 2019 and 2027 parking records are excluded. Files preserve the source snapshots' actual partial-year coverage, recorded in the manifest; a calendar-year boundary does not imply complete-year observations. Counts reconcile per unit against both category and total annual files. Static metadata and names are unchanged.

### Summary-box assignment rates

`build_assignment_rates.py` precomputes `assets/assignment-rate-totals.json`. It reuses calendar-year crash observation summaries; where calendar-year denominators were not previously saved, it scans only saved parking/311 audit dates (and parking summons IDs for the existing duplicate decision). It never performs geographic matching. Denominators include assigned and unassigned selected observations within the period, excluding dates outside 2020–2026 and duplicate parking copies. The frontend checks numerator agreement with the displayed citywide count and formats the percentage to one decimal place. Run this small generator after changing annual inputs or period lookups; it does not rebuild lookups or tiles.

### Prepare a static Vercel package

From the repository root, run:

```sh
python3 code/maplibre_prototype/prepare_deployment.py
```

This copies exactly 32 runtime files, five vendor licenses, and `vercel.json`
into the Git-ignored `code/vercel_deploy/` directory, preserving relative paths.
Copies are checked with SHA-256; unexpected files stop preparation rather than
being deleted or silently uploaded. Existing `.vercel/` project metadata is
preserved. Re-run after frontend or generated lookup changes. No builds,
downloads, geographic assignments, or dependency installation occur.

The deployment root must be `code/vercel_deploy/`, not the repository root.
The configuration selects Other/static hosting, an empty build/install command,
and the current directory as output. No Python server is uploaded or needed.
All source datasets, scripts, unused photos, and superseded assets stay outside
this package. Local development continues to use `serve.py` unchanged.

The gzip lookup routes declare `Content-Encoding: gzip` and JSON content type,
so the browser can continue using `response.json()`. PMTiles is served as binary
with `no-transform`; its internal compressed tiles must not be HTTP-compressed
as a whole. No catch-all rewrites or simulated byte-range headers are added.

Before release, verify on the actual Vercel preview that a small PMTiles Range
request returns 206 with the correct Content-Range and partial body, and that
all seven gzip lookups decode successfully with their declared headers. CDN
header handling is not validated by preparing local files. If Vercel overrides
the gzip header, resolve that before release; do not silently ship broken JSON
handling. Same-origin hosting needs no cross-origin CORS configuration.

Vercel CLI deployment can upload this local package without tracking generated
assets in Git. CLI installation, account/project setup and deployment remain
separate manual steps. No CLI installation or deployment is performed here.

### Presentation slideshow

`presentation.html` renders `assets/FTKpresentation.pdf` on demand using locally
vendored PDF.js 6.5.438 (npm `pdfjs-dist` release; Apache-2.0 license in
`vendor/pdfjs/LICENSE`). Its worker and renderer modules are served locally.
`presentation.js` and `presentation.css` provide responsive, high-DPI slides,
previous/next buttons, keyboard arrows and fullscreen beside the slide counter.
Original PDF pages 9 and 10 are omitted from the viewer (15 visible slides in
the current PDF); the PDF itself is preserved. Open/download links are omitted.
The page count is derived from the PDF after applying the page exclusions.
No map code is loaded. Use the existing `serve.py` command to preview.
The preparation script includes these assets; run it to refresh the static
package before a future deployment. No server-side PDF processing is required.
