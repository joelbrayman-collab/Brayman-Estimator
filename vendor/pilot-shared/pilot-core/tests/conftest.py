import pathlib
import sys

# Lets the repo-wide pytest run import pilot_core without installing it (the package is not an app dependency yet).
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
