#!/usr/bin/env python3
"""Build the site: readable sources in web/v2/src/ -> minified pages and modules in web/v2/ (what Cloudflare Pages serves).

  python3 scripts/build_v2.py [SITE_DIR]   (default web/v2; needs the pinned esbuild once: npm ci --prefix tools/build)

What goes where (the layout chosen in the 9 Dec loading work, docs/AGY_LOADING_PERF_R2_RESULTS.md):
  - plain.html -> web/v2/index.html (the site) and web/v2/plain.html, with palette.js, core.js and app.js minified
    and inlined, and its CSS and head scripts minified;
  - live_client.js, below.js (everything below the fold, loaded after the first paint) and streets.js (the street
    list, loaded on the first search) -> minified files next to it, imported with a ?v=<content hash> so a browser
    never pairs a new page with an old module it still has cached;
  - daily.js, the 7-day view, is loaded when a reader first opens it;
  - palette.js is also written on its own (minified), as before.
The sources keep their comments; only the output is minified. functions/api/forecast.js imports src/live_client.js.
"""
from __future__ import annotations

import gzip
import hashlib
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC, OUT = ROOT / "web" / "v2" / "src", ROOT / "web" / "v2"
ESBUILD = ROOT / "tools" / "build" / "node_modules" / ".bin" / "esbuild"
MODULES = ["streets.js", "live_client.js", "scores.js", "daily.js", "below.js"]  # external ES modules, leaves first


def esbuild(code: str, loader: str, esm: bool = False) -> str:
    cmd = [str(ESBUILD), f"--loader={loader}", "--minify", "--target=es2022", "--charset=utf8"] + (["--format=esm"] if esm else [])
    return subprocess.check_output(cmd, input=code.encode()).decode().strip()


def versioned(code: str, vers: dict[str, str]) -> str:
    # './below.js' -> './below.js?v=1a2b3c4d' in import statements and import() calls (esbuild keeps the specifiers)
    for name, v in vers.items():
        code = re.sub(r"""(["'])\./%s\1""" % re.escape(name), lambda m: f"{m.group(1)}./{name}?v={v}{m.group(1)}", code)
    return code


def main(site: Path | None = None) -> None:
    SRC, OUT = (site / "src", site) if site else (globals()["SRC"], globals()["OUT"])
    if not ESBUILD.exists():
        sys.exit(f"esbuild is missing: run  npm ci --prefix {ESBUILD.parents[2].relative_to(ROOT)}")
    vers: dict[str, str] = {}
    out: dict[str, str] = {}
    for name in MODULES:
        code = versioned(esbuild((SRC / name).read_text(), "js", esm=True), vers)
        out[name] = code
        vers[name] = hashlib.sha256(code.encode()).hexdigest()[:10]
    out["palette.js"] = esbuild((SRC / "palette.js").read_text(), "js")
    core = esbuild((SRC / "core.js").read_text(), "js")
    app = versioned(esbuild((SRC / "app.js").read_text(), "js", esm=True), vers)

    html = (SRC / "plain.html").read_text()
    html = html.replace("<!--@preloads-->", f'<link rel="modulepreload" href="live_client.js?v={vers["live_client.js"]}">')
    html = html.replace("<!--@scripts-->", f'<script>{out["palette.js"]}\n{core}</script>\n<script type="module">{app}</script>')
    for marker in ("<!--@preloads-->", "<!--@scripts-->"):
        assert marker not in html
    html = re.sub(r"<style>([\s\S]*?)</style>", lambda m: "<style>" + esbuild(m.group(1), "css") + "</style>", html)

    def min_script(m: re.Match) -> str:
        attrs, body = m.group(1) or "", m.group(2)
        if not body.strip() or "src=" in attrs or body.startswith(out["palette.js"]) or body == app:
            return m.group(0)  # empty, external, or already minified
        return f"<script{attrs}>" + esbuild(body, "js", esm='type="module"' in attrs) + "</script>"
    html = re.sub(r"<script([^>]*)>([\s\S]*?)</script>", min_script, html)
    # outside <script>/<style>: drop comments and the indentation between tags
    parts = re.split(r"(<(?:script|style)\b[^>]*>[\s\S]*?</(?:script|style)>)", html)
    for i in range(0, len(parts), 2):
        p = re.sub(r"<!--[\s\S]*?-->", "", parts[i])
        p = re.sub(r">\s*\n\s*<", "><", p)
        parts[i] = re.sub(r"\n\s*", " ", p).strip()
    html = "".join(parts)

    for name in ("index.html", "plain.html"):
        (OUT / name).write_text(html)
    for name, code in out.items():
        (OUT / name).write_text(code + "\n")
    for stale in ("core.js", "app.js"):  # inlined; never served on their own
        (OUT / stale).unlink(missing_ok=True)

    for name in ("index.html", "live_client.js", "below.js", "scores.js", "daily.js", "streets.js", "palette.js"):
        b = (OUT / name).read_bytes()
        print(f"  {name:15s} {len(b):7d} B  gzip {len(gzip.compress(b, 6)):6d} B" + (f"  ?v={vers[name]}" if name in vers else ""))


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None)
