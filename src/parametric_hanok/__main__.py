"""Allow invoking ChanssalOpt CLI via ``python -m parametric_hanok``."""

from __future__ import annotations

import sys

from parametric_hanok.cli import main

if __name__ == "__main__":
    sys.exit(main())
