#!/usr/bin/env python3
"""Query first-party usage stats from https://santa-fe-woof.pages.dev/api/stats.

Usage:
    SFWX_STATS_TOKEN=... python3 scripts/site_stats.py --days 7
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request


def fmt_table(title: str, rows: list[dict], label_fn, val_key: str, sess_key: str = "sessions") -> None:
    print(f"\n== {title} ==")
    if not rows:
        print("  (none)")
        return
    for r in rows:
        lbl = label_fn(r)
        val = int(round(float(r.get(val_key) or 0)))
        ses = int(round(float(r.get(sess_key) or 0)))
        print(f"  {lbl:34s}  {val:6d}  ({ses} visits)")


def main() -> int:
    ap = argparse.ArgumentParser(description="Pull Santa Fe WOOF site usage stats.")
    ap.add_argument("--days", type=int, default=7, help="Lookback window in days (1-90)")
    ap.add_argument("--url", default=os.environ.get("SFWX_SITE_URL", "https://santa-fe-woof.pages.dev"))
    ap.add_argument("--token", default=os.environ.get("SFWX_STATS_TOKEN", ""))
    ap.add_argument("--json", action="store_true", help="Print raw JSON response")
    args = ap.parse_args()

    if not args.token:
        print("Set SFWX_STATS_TOKEN or pass --token.", file=sys.stderr)
        return 2

    req = urllib.request.Request(
        f"{args.url.rstrip('/')}/api/stats?days={max(1, min(90, args.days))}",
        headers={"Authorization": f"Bearer {args.token}", "User-Agent": "sfwx-site-stats/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        print(f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(data, indent=2))
        return 0

    ov = data.get("overview", {})
    pv = int(round(float(ov.get("pageviews") or 0)))
    ss = int(round(float(ov.get("sessions") or 0)))
    inter = int(round(float(ov.get("interactions") or 0)))
    sh = int(round(float(ov.get("shared_arrivals") or 0)))
    mob = int(round(float(ov.get("mobile_views") or 0)))
    dsk = int(round(float(ov.get("desktop_views") or 0)))
    mob_pct = f"{round(mob / (mob + dsk) * 100)}%" if (mob + dsk) else "n/a"

    print(f"Santa Fe 333 m Forecast — last {data.get('days')}d ({data.get('dataset')})")
    print(f"  Pageviews: {pv} | Visits: {ss} | Clicks: {inter} | Shared arrivals: {sh} | Mobile: {mob_pct}")
    fmt_table("Most clicked features", data.get("top_features", [])[:15],
              lambda r: f"{r.get('event')}: {r.get('detail')}" if r.get("detail") else str(r.get("event")), "clicks")
    fmt_table("Map layers", data.get("layers", []), lambda r: str(r.get("layer")), "clicks")
    fmt_table("Spot selection methods", data.get("spot_methods", []), lambda r: str(r.get("method")), "clicks")
    fmt_table("Top named places", data.get("top_places", [])[:12], lambda r: str(r.get("place")), "clicks")
    fmt_table("Top referrers", data.get("referrers", [])[:10], lambda r: str(r.get("referrer") or "direct"), "views")
    fmt_table("Regions", data.get("regions", [])[:10], lambda r: str(r.get("region")), "views")
    return 0


if __name__ == "__main__":
    sys.exit(main())
