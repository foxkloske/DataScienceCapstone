# Authoritative entry point for NYPD crash assignment, January 1, 2020 onward.
# Run from the project root:
# .venv-1/bin/python DataScienceCapstone/code/CrashTest.py --use-snapshot
# This script never renders a map or reads experimental assignment results.
from CrashCountProcessing import (
    load_crashes, load_processed_network, assign_crashes, save_production_results
)

import argparse
from pathlib import Path
from CrashSnapshot import retrieve_snapshot
parser = argparse.ArgumentParser(description='Assign crashes from an explicitly selected fixed snapshot.')
mode = parser.add_mutually_exclusive_group(required=True)
mode.add_argument('--use-snapshot', action='store_true', help='Acknowledge and reuse saved dates/version; no API request.')
mode.add_argument('--download', action='store_true', help='Retrieve a new bounded snapshot; refuses existing files.')
parser.add_argument('--end-date', help='Required exclusive date bound when downloading, e.g. 2026-06-12')
args = parser.parse_args()
if args.download:
    if not args.end_date:parser.error('--download requires --end-date')
    retrieve_snapshot(Path(__file__).resolve().parent / 'crash_counts', end_date_exclusive=args.end_date)
crashes = load_crashes(use_snapshot=True)
print('\nInput location categories:')
print(crashes.category.value_counts().to_string())

# 2. Load approved v2 role-specific street/corridor geometries and the finalized
# physical intersection layer built by BuildIntersections.py. Accepted corridor
# names include original verified aliases + Table 1.
network = load_processed_network()

# 3. Recompute every match, in order: intersections, addresses, corridors, ramps.
# Each stage considers only observations not already assigned by an earlier stage.
audit = assign_crashes(crashes, network)

# 4. Save authoritative audit/unmatched rows, zero-inclusive unit counts, summary,
# and methodology under crash_counts. Previous experiments remain historical.
summary = save_production_results(audit, network)
