import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (HERE, os.path.join(ROOT, "src")):
    if p not in sys.path:
        sys.path.insert(0, p)

DEMO555 = os.path.join(ROOT, "fixtures", "demo555", "demo555.eprj3")
GOLDEN_NET = os.path.join(HERE, "golden", "demo555.protel2.net")
