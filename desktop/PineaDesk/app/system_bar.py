# PineaDesk source bridge. The installer and Cython use status_bar/system_bar.py directly.
from importlib.machinery import SourceFileLoader
from pathlib import Path
import sys

_source = Path(__file__).resolve().parents[1] / "status_bar" / "system_bar.py"
SourceFileLoader(__name__, str(_source)).exec_module(sys.modules[__name__])
