# Authoritative entry point for NYPD crash assignment, January 1, 2020 onward.
# Run from the project root:
# .venv-1/bin/python DataScienceCapstone/code/CrashTest.py
# This script never renders a map or reads experimental assignment results.
from CrashCountProcessing import (
    load_crashes, load_processed_network, assign_crashes, save_production_results
)

# 1. Load original API observations from the saved snapshot. This keeps reruns
# reproducible. A download occurs only if the snapshot does not exist.
crashes = load_crashes()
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
