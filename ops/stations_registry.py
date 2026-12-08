#!/usr/bin/env python3
"""Frozen Santa Fe verification station registry (verified against official NRCS AWDB & NWS API).

Key fixes (7-8 Dec 2026):
  - Santa Fe Watershed RAWS (SFWN5) verified via `https://api.weather.gov/stations/SFWN5`:
    35.68686 N, -105.86031 W, 2361.9 m (supersedes stale IEM NM_DCP 2600 m).
  - SNOTEL triplet IDs, coordinates, and elevations verified verbatim against official
    NRCS AWDB catalog (`docs/nm_sntl.json`): fixed scrambled IDs for 708/854/1083/1173/1254
    and added 744 (Senorita Divide #2) and 1017 (Vacas Locas) -> 10 SNOTELs in d01 (2 in d02).
"""
from __future__ import annotations

import json
from pathlib import Path

LAPSE_K_PER_M = 6.5e-3
LAPSE_F_PER_M = 6.5e-3 * 1.8
HEIGHT_CAP_M = 500.0  # WOOF scoreboard cap; peak stations beyond cap are reported separately

STATIONS = [
    # Airports (ASOS via IEM report_type=3)
    {"id": "KSAF", "name": "Santa Fe Regional Airport", "network": "ASOS", "lat": 35.6171, "lon": -106.0894, "elev_m": 1934.0, "in_d02": True, "headline": True},
    {"id": "KLAM", "name": "Los Alamos Airport",        "network": "ASOS", "lat": 35.8798, "lon": -106.2694, "elev_m": 2186.0, "in_d02": False, "headline": True},
    {"id": "KLVS", "name": "Las Vegas Municipal",       "network": "ASOS", "lat": 35.6542, "lon": -105.1424, "elev_m": 2096.0, "in_d02": False, "headline": True},
    {"id": "KAXX", "name": "Angel Fire Airport",        "network": "ASOS", "lat": 36.4220, "lon": -105.2900, "elev_m": 2554.0, "in_d02": False, "headline": False},
    # SNOTEL (hourly TOBS/WTEQ/PREC/SNWD via NRCS AWDB — NM reports in MST = UTC-7 year-round!)
    {"id": "SNTL:922",  "name": "Santa Fe SNOTEL",       "network": "SNOTEL", "lat": 35.772, "lon": -105.785, "elev_m": 3499.1, "in_d02": True,  "headline": True},
    {"id": "SNTL:921",  "name": "Elk Cabin SNOTEL",      "network": "SNOTEL", "lat": 35.707, "lon": -105.806, "elev_m": 2505.5, "in_d02": True,  "headline": True},
    {"id": "SNTL:854",  "name": "Wesner Springs SNOTEL", "network": "SNOTEL", "lat": 35.776, "lon": -105.543, "elev_m": 3386.3, "in_d02": False, "headline": True},
    {"id": "SNTL:1254", "name": "Rio Santa Barbara",     "network": "SNOTEL", "lat": 36.072, "lon": -105.629, "elev_m": 3243.1, "in_d02": False, "headline": True},
    {"id": "SNTL:1173", "name": "Garita Peak SNOTEL",    "network": "SNOTEL", "lat": 36.005, "lon": -106.548, "elev_m": 3078.5, "in_d02": False, "headline": True},
    {"id": "SNTL:708",  "name": "Quemazon SNOTEL",       "network": "SNOTEL", "lat": 35.922, "lon": -106.392, "elev_m": 2895.6, "in_d02": False, "headline": True},
    {"id": "SNTL:491",  "name": "Gallegos Peak SNOTEL",  "network": "SNOTEL", "lat": 36.194, "lon": -105.557, "elev_m": 2883.4, "in_d02": False, "headline": True},
    {"id": "SNTL:1017", "name": "Vacas Locas SNOTEL",    "network": "SNOTEL", "lat": 36.027, "lon": -106.814, "elev_m": 2849.9, "in_d02": False, "headline": True},
    {"id": "SNTL:1083", "name": "Tres Ritos SNOTEL",     "network": "SNOTEL", "lat": 36.128, "lon": -105.527, "elev_m": 2663.9, "in_d02": False, "headline": True},
    {"id": "SNTL:744",  "name": "Senorita Divide #2",    "network": "SNOTEL", "lat": 36.002, "lon": -106.834, "elev_m": 2609.1, "in_d02": False, "headline": True},
    # RAWS — verified NWS API coordinate (supersedes stale IEM NM_DCP 35.6739, -105.8664, 2600 m!)
    {
        "id": "SFWN5", "name": "Santa Fe Watershed RAWS", "network": "RAWS",
        "lat": 35.68686, "lon": -105.86031, "elev_m": 2361.9,
        "in_d02": True, "headline": True,
        "coord_source": "https://api.weather.gov/stations/SFWN5 (matches MADIS 2362 m & 30m DEM 2358 m)",
    },
]


if __name__ == "__main__":
    out = Path(__file__).resolve().parent / "stations_verified.json"
    out.write_text(json.dumps({"schema": "sfwx.stations/v2", "stations": STATIONS}, indent=2) + "\n")
    print(f"Wrote {len(STATIONS)} verified stations to {out}")
