# Santa Fe mountain forecast with WOOF: plan

5 December 2026. Nothing has run on a GPU yet. The compute numbers below are estimates from WOOF's published
timings; Phase 0 replaces them with measurements.

## Aim

A public forecast built for Santa Fe and its mountains:

- WOOF-ArWen (the WRF engine in recastsystems/woof) at 1 km, driven by HRRR, a few cycles a day.
- Served as a fast static site: maps, a readout for any spot you tap, named peaks and places.
- A public scoreboard against HRRR, RRFS and NBM at real stations, losses included.

## What we are up against

| Competitor | What it is | Why it matters |
|---|---|---|
| HRRR | 3 km, hourly cycles, 18 h (48 h at 00/06/12/18Z) | We downscale it, so it is the bar for maps |
| RRFS | 3 km, to 84 h | The newer NOAA convection-allowing model |
| NBM | NWS calibrated blend; behind the point forecasts on weather.gov | The real bar for point readings |

Where 1 km can win, because the answer is locked to terrain that 3 km smooths away:

- night cold pools in Santa Fe, Española and the Pecos valley;
- ridge-top wind on the Sangre de Cristo crest (Deception, Lake Peak, Baldy);
- where snow piles up (windward against lee) and the snow level;
- summer storms firing on the peaks.

Where it will not win by itself:

- Storm timing and track come from the same HRRR boundaries.
- Raw model bias stays. NBM beats raw models mostly through statistics, so a station-trained bias correction
  goes on top (Phase 3).

## Model setup

- **Engine:** WOOF-ArWen, the production engine; WOOF-HEX-A is a preview. Pin the versions (WOOF 1.2.2 = gpuwm
  3.0.10) and one CUDA extra. The cu12 and cu13 builds give different forecasts (WOOF's HARDWARE.md), so never
  mix them inside a comparison.
- **Domain:** start with one 1 km grid and no nest (decided 5 Dec). It is about 175 x 120 km, from 35.31 to
  36.39N and from 107.00 to 105.07W: about 21,000 columns, shown in figures/domain_relief.png.
  - The west edge sits at 107.00W so the Jemez high country is inside; the edge scan is in
    figures/domain_edge_scan.json.
  - The north edge crosses the Sangres; every north edge does, and none crosses cleanly.

  It covers:
  - Santa Fe and the Galisteo Basin;
  - the southern Sangre de Cristo and Pecos Wilderness up to Truchas;
  - the Jemez, Los Alamos and Valles Caldera;
  - Española.

  It is driven straight from HRRR at 3 km (a 3:1 step). Keep the steepest terrain away from the edges. That is
  about 1 M grid cells at 49 levels.
- **Terrain:** WOOF uses 30 m Copernicus GLO-30 by default at 1 km and finer; USGS 3DEP (10 m) is an option.
- **Physics:**
  - The wizard default, with no cumulus scheme at 1 km.
  - Try two suites in the hindcasts, pick one and freeze it.
- **Later, once the 1 km runs are scored:** a 500 m nest (2:1, as in WOOF's own 12/3/1/0.5 km ladder) over
  the city, the south side, Eldorado and the crest. It spans 35.48 to 35.95N and 106.14 to 105.64W, about
  9,400 columns, and costs roughly 1.8 h per 24 h on an L4 (figures/nest_zoom.png).
  - At 600 m and finer WOOF switches to 100 m land cover with urban classes, so the city exists in the model.
  - A whole-Sangres domain, Glorieta to the Colorado line, is the alternative framing; see
    figures/sangres_option.png.

## Compute: an L4 is enough

- **Memory is not the limit.** WOOF's smallest tier (12 GB) holds four nested domains, and ~1 M cells fits
  easily on an L4 (24 GB), a T4 (16 GB) or a 12 GB consumer card.
- **Speed is the limit.** It follows memory bandwidth for a WRF-class model. Estimate from WOOF's measured
  Linux RTX 4090 rate (0.147 s of wall time per simulated minute per million cells at a 60 s step), with 1 km
  needing about a 6 s step:

  | Card | 24 h forecast | 48 h forecast | Fits in a day |
  |---|---|---|---|
  | RTX 4090 | ~0.6 h | ~1.1 h | anything |
  | L4 (about 30% of a 4090's bandwidth) | ~2 h | ~3.5-4 h | 2 runs to 48 h, or 4 runs to 24 h |
  | T4 / older 12-16 GB cards | ~2.5-4 h | ~5-8 h | about 1 run a day |

  A 100 km box roughly halves these.
- **Latency:** a run is ready about 4-5 h after its HRRR cycle time. That is good for planning tomorrow's tour
  and poor for the next three hours. The site should point to radar and the latest HRRR for those.

## Where to run it

- **Pilot:** a Colab L4. There are 18.38 compute units left, enough to install and run a few short forecasts.
- **Hindcast burst (Phase 1):** a faster card by the minute (SF Compute H100, as for Aeromancy) to get through
  a season of cases in days.
- **Production, ~8 GPU hours a day.** Options, best first:
  1. A GCP spot L4 VM started per cycle and stopped when done. This workstation is already on GCP.
  2. A cheap card of our own (16 GB), always on. Cheapest over a year, but it is a box to look after.
  3. Colab driven by its CLI on a cron. Fine for a hobby feed, but sessions drop and it is not what Colab is
     for, so it is a poor base for a public service.

## Pipeline, each cycle

1. Wait for the HRRR cycle (00/06/12/18Z go to 48 h; files post about an hour after cycle time).
2. Run `woof go` (CPU preparation, then the GPU forecast). Later move to `woof suite`, which already handles
   late sources, retries, retention and scorecards.
3. Post-process hourly fields:
   - 2 m temperature and wind chill;
   - 10 m wind and gust;
   - precipitation, snowfall (with a snow-to-liquid ratio), snow level and freezing level;
   - relative humidity and cloud;
   - in summer, a storm/lightning proxy.
4. Write small products. One field-hour is ~140 x 140 values, a few-KB value-encoded PNG, so a whole 48 h run
   is ~10-20 MB. Add a points JSON and a manifest, and the same for the HRRR baseline.
5. Upload to static hosting (bucket + CDN, or Cloudflare Pages/R2). The site needs no server; the browser
   decodes values, so tapping anywhere gives a readout.
6. An hourly scoring job pulls observations and updates the public scoreboard.

## Validation

### Truth near Santa Fe (station lists in docs/)

- **Deception Peak:** there is no station on the peak itself.
  - The closest high site is Santa Fe SNOTEL 922, at 11,480 ft, a few km south and about 800 ft lower.
  - The only real Deception Peak truth would be Ski Santa Fe's summit sensors (ask them), or a station of our
    own put up with the ski area's and Forest Service's OK.
- **SNOTEL** (hourly temperature, precipitation, snow water, snow depth):
  - Elk Cabin 921 (8,220 ft) and Santa Fe 922 (11,480 ft);
  - Wesner Springs 854 (11,110 ft) and Rio Santa Barbara 1254 (10,640 ft);
  - Quemazon 708 (9,500 ft, Jemez) and Garita Peak 1173 (10,100 ft);
  - Tres Ritos 1083 and Gallegos Peak 491.
- **Airports:**
  - KSAF Santa Fe (6,345 ft) and KLAM Los Alamos (7,149 ft);
  - KLVS Las Vegas and KAXX Angel Fire. Taos AWOS stopped archiving in May 2025.
- **RAWS** (public MADIS, which WOOF's scoreboard already reads): backcountry wind and humidity.
- **CoCoRaHS:** daily rain and snowfall. Santa Fe has many observers.
- **LANL tower network:** wind at several heights. Access needs checking.
- **MRMS and Stage IV:** rain, but radar sees the Sangres poorly. The SW rain work found radar-blind cells read
  well below gauges.
- **Snow from satellite (MODIS/VIIRS) and SNODAS:** where the snow is, as patterns rather than point truth.
- **URMA / RTMA:**
  - URMA is NOAA's 2.5 km hourly surface analysis, about 6 h behind real time; RTMA is the fast version. URMA is
    the grid NWS scores NBM against.
  - Use URMA to map errors where there are no stations, and as the training target for a gridded bias
    correction, as NBM does. RTMA can serve "now" on the site.
  - The catch: its first guess comes from HRRR, so in empty mountains it mostly echoes HRRR. Scoring WOOF
    against HRRR on URMA tilts toward HRRR. URMA is a secondary truth; held-out stations are the referee.

### Protocol (same discipline as the SW rain work)

- **Pre-register before any score is seen:**
  - stations (with a held-out set), variables, leads, metrics;
  - the primary comparisons;
  - a bootstrap over blocks of days.
- **Draft primary questions:**
  1. Overnight lows at valley stations (cold pools): mean absolute error against HRRR and NBM.
  2. Ridge and high-site wind speed and gust: mean absolute error.
  3. 24 h new snow and snow-water gain at SNOTEL: bias, error, and hit rates at 2, 6 and 12 inches.
  4. Daytime highs at high sites.

  Secondary: when and where summer storms start on the crest.
- **Scoring method:** use WOOF's scoreboard method (frozen station list, same-cycle HRRR, 6.5 K/km height
  adjustment) rather than our own, and add SNOTEL and CoCoRaHS scoring ourselves.
  - That method drops stations where model terrain is more than 500 m off. HRRR's smoothed peaks hit this
    exactly where 1 km should win, so report those stations separately instead of losing them.
- **Hindcast cases:**
  - last winter's storms and clear cold nights (HRRR archive on AWS);
  - this autumn's Oct 21-25 and Nov 1-2 storms, with MRMS, Stage IV and SNOTEL already in
    ~/sw_rain_2026/data.
- **Live:** run privately for at least 4 weeks with scores before the site goes public.

## Website

- Mobile first, good on desktop.
- **Map:**
  - time scrubber and field picker;
  - tap anywhere for a readout;
  - WOOF minus HRRR view.
- **Named points:**
  - Plaza, ski area base, Deception Peak, Santa Fe Baldy, Lake Peak;
  - Tesuque Peak/Aspen Vista, Pecos, Los Alamos, Valles Caldera, Española, Truchas.
- **Per point:** a 48 h chart.
- **Backcountry page:**
  - snow level, ridge wind, new snow, wind chill;
  - in summer, storm timing, plus fire weather (humidity and wind).
- **Public scoreboard.**
- **Disclaimer:** a plain line that this is not an official forecast, with links to NWS Albuquerque and the
  avalanche centre that covers the range. We do not issue avalanche forecasts.
- **Templates:** four retro directions on shared sample data, in web/templates/. Data contract in
  web/DATA_CONTRACT.md.
  - Quadrangle: USGS topo / fire lookout.
  - Facsimile: weather fax with station plots.
  - Teletext.
  - Split-flap board.

## Phases

| Phase | What | Cost | Ends with |
|---|---|---|---|
| 0 Pilot | Install on a Colab L4; `woof doctor`; `woof domain --card 24gb`; a 6 h then a 24 h forecast from a recent HRRR cycle; time it; look at the fields | ~5 of 18.38 CU | Measured speed, so cadence and host are decided |
| 1 Hindcasts | Freeze the protocol; 20-30 storm and clear-night cases; scores against HRRR, RRFS and NBM; pick physics | GPU by the minute | Does 1 km beat HRRR, and where |
| 2 Automate | Cycle on the chosen host; post-processing; uploads; scoreboard; site on a private URL | ~8 GPU h a day | Live private feed |
| 3 Public | After 4+ weeks of live scores. Then a bias correction (tested out of sample), a small ensemble for chances (RRFS ensemble members or time-lagged HRRR), and the 500 m city-and-crest nest | | Public site |

## Decisions for Christopher

1. Go-ahead for Phase 0 on Colab (~5 of the 18.38 CU left).
2. Production host (GCP spot L4 recommended).
3. Cadence: 2 runs a day to 48 h, or 4 a day to 24 h.
4. Template, name and domain.
