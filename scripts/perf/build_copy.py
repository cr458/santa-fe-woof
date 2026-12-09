#!/usr/bin/env python3
"""scripts/build_v2.py for a copy of the site: build <SITE>/src/* into <SITE>/ (minified pages and modules).
  python scripts/perf/build_copy.py SITE_DIR"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_v2  # noqa: E402

build_v2.main(Path(sys.argv[1]).resolve())
