"""Rebuild authoritative intersections, crash assignments/counts, and the HTML map.
Run from the workspace: .venv-1/bin/python DataScienceCapstone/code/RunPipeline.py --use-crash-snapshot
The v2 street/corridor framework is a frozen input, never rebuilt or altered here.
"""
from pathlib import Path
import subprocess
import sys

import argparse
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--use-crash-snapshot',action='store_true',required=True,help='Explicitly acknowledge the fixed saved crash coverage; no live refresh.')
args=parser.parse_args()
folder = Path(__file__).resolve().parent
for script in ['BuildIntersections.py', 'CrashTest.py', 'map.py', 'VerifyProductionAssignments.py']:
    print(f'\nRunning {script}', flush=True)
    # check=True stops the pipeline if a stage fails; never map partial counts.
    subprocess.run([sys.executable, str(folder / script)] + (['--use-snapshot'] if script=='CrashTest.py' else []), check=True)
print(f'\nOpen {folder / "nyc_lion_map.html"}', flush=True)
