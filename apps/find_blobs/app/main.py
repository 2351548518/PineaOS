#!/usr/local/bin/python3 -IB
"""Standalone firmware entry. The resident desktop loads the same SDK page directly."""
from pathlib import Path
import sys
sys.path.insert(0, "/opt/pineacam/apps16/sdk")
sys.path.insert(1, "/maixapp/apps/pinea_desk")
from pinea_runtime import run_direct
run_direct(Path(__file__).resolve().parent.name)
