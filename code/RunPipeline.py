"""Rebuild authoritative intersections, crash assignments/counts, and the HTML map.
Run from the workspace: .venv-1/bin/python DataScienceCapstone/code/RunPipeline.py
The v2 street/corridor framework is a frozen input, never rebuilt or altered here.
"""
from pathlib import Path
import subprocess
import sys

folder = Path(__file__).resolve().parent
for script in ['BuildIntersections.py', 'CrashTest.py', 'map.py', 'VerifyProductionAssignments.py']:
    print(f'\nRunning {script}', flush=True)
    # check=True stops the pipeline if a stage fails; never map partial counts.
    subprocess.run([sys.executable, str(folder / script)], check=True)
print(f'\nOpen {folder / "nyc_lion_map.html"}', flush=True)
