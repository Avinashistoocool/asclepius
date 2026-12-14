"""``python -m sanjeevani --fleet config/presets/3p2.yaml [--sim]``: the single launch command (Vishnu root)."""
import sys

from .vishnu.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
