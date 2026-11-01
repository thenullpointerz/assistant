"""
_setup.py - Makes the scripts in this folder runnable from anywhere.

Import it first in any script that needs the project code or relative paths:

    import _setup  # noqa: F401

It puts the project root on sys.path (so `import pricewatch` works) and makes
it the working directory (so relative paths such as `memory/` work no matter
where the script is launched from).
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
