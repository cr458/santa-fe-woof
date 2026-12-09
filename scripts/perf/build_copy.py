#!/usr/bin/env python3
"""scripts/build_v2.py for a copy of the site: inline <SITE>/src/core.js into <SITE>/src/plain.html and write
<SITE>/plain.html and <SITE>/index.html. Leaves web/v2 alone.   python3 scripts/perf/build_copy.py SITE_DIR"""
import re, sys
from pathlib import Path
D = Path(sys.argv[1]); SRC = D / "src"
s = (SRC / "plain.html").read_text()
s = re.sub(r"/\*@include ([\w.]+)\*/", lambda m: (SRC / m.group(1)).read_text(), s)
(D / "plain.html").write_text(s); (D / "index.html").write_text(s)
print(D / "index.html", len(s))
