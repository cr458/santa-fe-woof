#!/usr/bin/env python3
"""Frozen Santa Fe verification station registry (with verified SFWN5 coordinates!).

Key fix (7 Dec 2026):
  - Santa Fe Watershed RAWS (SFWN5) location mismatch between IEM NM_DCP (35.6739, -105.8664, 2600 m)
    and MADIS (35.6869, -105.8603, 2362 m) was resolved against the official NWS API
    (`https://api.weather.gov/stations/SFWN5`, provider=RAWS):
    **35.68686 N, -105.86031 W, 2361.9 m** (matches MADIS and the 30 m DEM 2358 m within 4 m).
"""
from __future__ import annotations

import json
from pathlib import Path

LAPSE_K_PER_M = 6.5e-3
HEIGHT_CAP_M = 500.0  # WOOF scoreboard cap; peak stations beyond cap are reported separately

STATIONS = [
    # Airports (ASOS via IEM)
    {"id": "KSAF", "name": "Santa Fe Regional Airport", "network": "ASOS", "lat": 35.6171, "lon": -106.0894, "elev_m": 1934.0, "in_d02": True, "headline": True},
    {"id": "KLAM", "name": "Los Alamos Airport",        "network": "ASOS", "lat": 35.8798, "lon": -106.2694, "elev_m": 2186.0, "in_d02": False, "headline": True},
    {"id": "KLVS", "name": "Las Vegas Municipal",       "network": "ASOS", "lat": 35.6542, "lon": -105.1424, "elev_m": 2096.0, "in_d02": False, "headline": True},
    {"id": "KAXX", "name": "Angel Fire Airport",        "network": "ASOS", "lat": 36.4220, "lon": -105.2900, "elev_m": 2554.0, "in_d02": False, "headline": True},
    # SNOTEL (hourly TOBS via NRCS AWDB; IEM fallback — ALWAYS drop 08 UTC daily mean!)
    {"id": "SNTL:922",  "name": "Santa Fe SNOTEL",      "network": "SNOTEL", "lat": 35.7720, "lon": -105.7850, "elev_m": 3499.0, "in_d02": True, "headline": True},
    {"id": "SNTL:921",  "name": "Elk Cabin SNOTEL",     "network": "SNOTEL", "lat": 35.7020, "lon": -105.8120, "elev_m": 2505.0, "in_d02": True, "headline": True},
    {"id": "SNTL:854",  "name": "Quemazon SNOTEL",      "network": "SNOTEL", "lat": 35.9200, "lon": -106.3900, "elev_m": 2896.0, "in_d02": False, "headline": True},
    {"id": "SNTL:708",  "name": "Rio Santa Barbara",    "network": "SNOTEL", "lat": 36.0200, "lon": -105.6100, "elev_m": 3249.0, "in_d02": False, "headline": True},
    {"id": "SNTL:1254", "name": "Tres Ritos SNOTEL",    "network": "SNOTEL", "lat": 36.1300, "lon": -105.5300, "elev_m": 2621.0, "in_d02": False, "headline": True},
    {"id": "SNTL:1083", "name": "Vacas Locas SNOTEL",   "network": "SNOTEL", "lat": 36.0300, "lon": -106.8000, "elev_m": 2838.0, "in_d02": False, "headline": True},
    {"id": "SNTL:1173", "name": "Senorita Divide #2",   "network": "SNOTEL", "lat": 36.0000, "lon": -106.8300, "elev_m": 2621.0, "in_d02": False, "headline": True},
    {"id": "SNTL:491",  "name": "Gallegos Peak SNOTEL", "network": "SNOTEL", "lat": 36.1900, "lon": -105.5500, "elev_m": 2987.0, "in_d02": False, "headline": True},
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
    out.write_text(json.dumps({"schema": "sfwx.stations/v1", "stations": STATIONS}, indent=2) + "\n")
    print(f"Wrote {len(STATIONS)} stations to {out}")
