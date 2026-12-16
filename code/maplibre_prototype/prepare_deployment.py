"""Copy the approved static website into code/vercel_deploy; no asset builds.
Run: python3 code/maplibre_prototype/prepare_deployment.py (from repo root).
Only the Python standard library is needed. Re-running updates the same package.
"""
from pathlib import Path
import hashlib
import shutil

SOURCE = Path(__file__).resolve().parent
DESTINATION = SOURCE.parent / "vercel_deploy"
RUNTIME_FILES = (
    "index.html", "presentation.html", "paper.html", "about-creator.html",
    "presentation.js", "presentation.css", "assets/FTKpresentation.pdf",
    "vendor/pdfjs/pdf.min.mjs", "vendor/pdfjs/pdf.worker.min.mjs", "vendor/pdfjs/pdf.renderer.min.mjs",
    "app.js", "header.js", "style.css", "favicon.svg", "images/bike1.JPG", "images/FullSizeRender.JPG",
    "vendor/maplibre-gl.js", "vendor/maplibre-gl.css", "vendor/pmtiles.js",
    "vendor/karla-regular-latin.woff2", "vendor/libre-caslon-text-variable.ttf",
    "assets/config.json", "assets/nyc.pmtiles",
    "assets/period-lookups-manifest.json", "assets/assignment-rate-totals.json",
) + tuple(f"assets/tooltip-lookups-{year}-2026.json.gz" for year in range(2020, 2027))
LICENSE_FILES = (
    "vendor/LibreCaslonText-OFL.txt", "vendor/maplibre-gl-LICENSE.txt",
    "vendor/pmtiles-LICENSE.txt", "vendor/Karla-OFL.txt", "vendor/pdfjs/LICENSE",
)
PACKAGE_FILES = RUNTIME_FILES + LICENSE_FILES + ("vercel.json",)


def digest(path):
    # Stream the archive instead of keeping its contents in memory.
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.digest()


def main():
    missing = [name for name in PACKAGE_FILES if not (SOURCE / name).is_file()]
    if missing:
        raise SystemExit("Missing required files: " + ", ".join(missing))
    if DESTINATION.is_symlink():
        raise SystemExit("Refusing to write through a deployment directory symlink.")
    # Do not silently upload leftovers or delete user files. Vercel's local
    # project-link metadata is permitted, but is not a public website asset.
    if DESTINATION.exists():
        extras = [str(p.relative_to(DESTINATION)) for p in DESTINATION.rglob("*")
                  if p.is_file() and p.relative_to(DESTINATION).parts[0] != ".vercel"
                  and str(p.relative_to(DESTINATION)) not in PACKAGE_FILES]
        if extras:
            raise SystemExit("Unexpected deployment files; review first: " + ", ".join(extras))
        if any(p.is_symlink() for p in DESTINATION.rglob("*")):
            raise SystemExit("Refusing to write into a package containing symlinks.")
    for name in PACKAGE_FILES:
        target = DESTINATION / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(SOURCE / name, target)
        if digest(SOURCE / name) != digest(target):
            raise SystemExit("Copy verification failed: " + name)
    total = sum((DESTINATION / name).stat().st_size for name in PACKAGE_FILES)
    if total >= 100_000_000:
        raise SystemExit(f"Package exceeds the conservative Hobby upload budget: {total:,} bytes")
    print(f"Prepared {DESTINATION}")
    print(f"{len(RUNTIME_FILES)} runtime files + {len(LICENSE_FILES)} licenses + vercel.json: {total:,} bytes ({total / 1_000_000:.3f} MB)")
    print("All copies verified with SHA-256. No analytical assets regenerated.")
    print("Before public release, verify hosted gzip JSON decoding and PMTiles 206 byte-range responses.")


if __name__ == "__main__":
    main()
