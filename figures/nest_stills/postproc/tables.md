### Headline numbers, 7 am MST

| | Raw 333 m | Height-aware smoothing | Terrain regression |
|---|---|---|---|
| Residual s.d. above 2,500 m (°F) | 3.56 | 2.36 | 1.96 |
| Residual vs 10 m wind, r | 0.68 | 0.55 | 0.47 |
| Largest jump, flat neighbours (°F) | 14.6 | 2.3 | 3.2 |
| 99th pct jump, flat neighbours (°F) | 9.9 | 1.5 | 1.8 |
| Ski base (°F) | 2.7 | 11.3 | 8.5 |
| Lake Peak (°F) | 5.1 | 6.1 | 8.3 |
| Ski base − Lake Peak (°F) | −2.4 | 5.2 | 0.3 |
| Ski base and 4 neighbours − Lake Peak (°F) | 5.6 | 4.9 | 0.6 |
| Valley floors − ridges at equal height (°F) | −1.41 | −1.04 | −1.36 |
| Domain-mean change (°F) | 0 | 0.003 | 0.003 |
| Mean change above 2,500 m (°F) | 0 | −0.014 | 0.070 |
| Change, 1st to 99th pct (°F) | | −3.8 to 5.3 | −4.0 to 6.4 |
| Change, min to max (°F) | | −9.4 to 9.7 | −9.4 to 11.4 |
| Domain min to max (°F) | −4.5 to 30.8 | 2.2 to 29.2 | 1.7 to 29.0 |

### Sensitivity (one parameter changed at a time)

| Setting | Method | Residual s.d. (°F) | Largest jump (°F) | Floors − ridges (°F) | Ski base − Lake Peak (°F) | Mean change (°F) |
|---|---|---|---|---|---|---|
| window 9 cells (3.0 km) | M1 | 2.59 | 2.8 | −1.08 | 5.7 | 0.002 |
| window 9 cells (3.0 km) | M2 | 2.39 | 5.5 | −1.33 | 4.3 | −0.004 |
| window 15 cells (5.0 km) | M1 | 2.36 | 2.3 | −1.04 | 5.2 | 0.003 |
| window 15 cells (5.0 km) | M2 | 1.96 | 3.2 | −1.36 | 0.2 | 0.003 |
| window 21 cells (7.0 km) | M1 | 2.22 | 2.0 | −0.93 | 5.8 | 0.003 |
| window 21 cells (7.0 km) | M2 | 1.67 | 2.8 | −1.32 | 1.2 | 0.005 |
| window 31 cells (10.3 km) | M1 | 2.13 | 1.7 | −0.78 | 6.5 | 0.004 |
| window 31 cells (10.3 km) | M2 | 1.40 | 1.4 | −1.27 | 3.0 | 0.002 |
| M1 sigma 1.5 cells (0.5 km) | M1 | 2.72 | 3.3 | −1.15 | 6.3 | 0.001 |
| M1 sigma 3 cells (1.0 km) | M1 | 2.36 | 2.3 | −1.04 | 5.2 | 0.003 |
| M1 sigma 4.5 cells (1.5 km) | M1 | 2.17 | 2.2 | −0.99 | 3.8 | 0.006 |
| M2 TPI radius 1 km | M2 | 1.93 | 3.6 | −1.25 | 0.9 | 0.001 |
| M2 TPI radius 1.5 km | M2 | 1.94 | 3.3 | −1.31 | 0.4 | 0.002 |
| M2 TPI radius 2 km | M2 | 1.96 | 3.2 | −1.36 | 0.2 | 0.003 |

### Other frames (artefact weak)

| Frame | Field | Residual s.d. (°F) | Largest jump (°F) | Floors − ridges (°F) | Ski base − Lake Peak (°F) | Mean change (°F) |
|---|---|---|---|---|---|---|
| 7 pm MST, Sat 5 Dec | Raw | 1.71 | 11.7 | −0.27 | 6.5 | 0.000 |
| 7 pm MST, Sat 5 Dec | M1 | 1.05 | 1.6 | 0.12 | 6.9 | −0.001 |
| 7 pm MST, Sat 5 Dec | M2 | 0.88 | 2.0 | −0.19 | 6.8 | −0.013 |
| 1 am MST, Sun 6 Dec | Raw | 1.11 | 8.4 | 0.10 | 6.3 | 0.000 |
| 1 am MST, Sun 6 Dec | M1 | 0.74 | 1.5 | 0.25 | 6.3 | −0.001 |
| 1 am MST, Sun 6 Dec | M2 | 0.65 | 1.6 | 0.15 | 6.4 | −0.021 |

### Stations, 7 am MST, Sun 6 Dec (2026-12-06T14Z); raw residual s.d. above 2,500 m 3.56 °F

| Station | Elev. (m) | Model cell (m) | Obs (°F) | Obs time, source | Raw | M1 | M2 | M2 30 m |
|---|---|---|---|---|---|---|---|---|
| Santa Fe airport | 1934 | 1920 | 22.0 | 2026-12-06T13:53Z (−7 min), IEM ASOS METAR | 23.7 | 24.3 | 24.4 | 24.4 |
| Santa Fe SNOTEL | 3499 | 3409 | 8.4 | 2026-12-06T14:00Z (+0 min), NRCS AWDB TOBS | 10.9 | 11.4 | 10.3 | 9.5 |
| Elk Cabin SNOTEL | 2505 | 2555 | 12.9 | 2026-12-06T14:00Z (+0 min), NRCS AWDB TOBS | 17.5 | 18.0 | 18.2 | 19.4 |
| Santa Fe Watershed RAWS | 2600 | 2640 | 15.0 | 2026-12-06T13:53Z (−7 min), IEM SHEF TAIRGZZ | 20.4 | 19.6 | 18.9 | 18.7 |

### Stations, 11 pm MST, Sat 5 Dec (2026-12-06T06Z); raw residual s.d. above 2,500 m 1.30 °F

| Station | Elev. (m) | Model cell (m) | Obs (°F) | Obs time, source | Raw | M1 | M2 | M2 30 m |
|---|---|---|---|---|---|---|---|---|
| Santa Fe airport | 1934 | 1920 | 23.0 | 2026-12-06T05:53Z (−7 min), IEM ASOS METAR | 26.7 | 27.1 | 27.6 | 27.6 |
| Santa Fe SNOTEL | 3499 | 3409 | 10.2 | 2026-12-06T06:00Z (+0 min), NRCS AWDB TOBS | 10.3 | 10.3 | 10.3 | 9.0 |
| Elk Cabin SNOTEL | 2505 | 2555 | 24.4 | 2026-12-06T06:00Z (+0 min), NRCS AWDB TOBS | 21.9 | 20.5 | 20.3 | 21.0 |
| Santa Fe Watershed RAWS | 2600 | 2640 | 25.0 | 2026-12-06T05:53Z (−7 min), IEM SHEF TAIRGZZ | 21.3 | 21.4 | 21.0 | 21.0 |
