# NWS colour tables used in the comparison and the quad sheet

Read by `scripts/map_styles/nws_tables.py` from the published sources below on 5 Dec 2026; nothing typed from memory. Raw downloads are in `data/raw/nws/`.

## 24 h new snow (inches)

Source: NWS Central Region snowfall page (NOHRSC National Snowfall Analysis viewer), legend CSS, <https://www.weather.gov/crh/snowfall>. The page's classes run 0, <1, 1-2, 2-3, 3-4, 4-6, 6-8, 8-12, 12-18, 18-24, 24-30, 30-36, >36 in; the requested classes start at 0.1 in, so 0.1-1 takes the page's <1 colour and 24+ takes its 24-30 colour.

| Class (in) | Colour | Page class |
|---|---|---|
| 0.1–1 | `#bdd7e7` | Less than 1 inch |
| 1–2 | `#6baed6` | 1-2 inches |
| 2–3 | `#3182bd` | 2-3 inches |
| 3–4 | `#08519c` | 3-4 inches |
| 4–6 | `#082694` | 4-6 inches |
| 6–8 | `#ffff96` | 6-8 inches |
| 8–12 | `#ffc400` | 8-12 inches |
| 12–18 | `#ff8700` | 12-18 inches |
| 18–24 | `#db1400` | 18-24 inches |
| 24+ | `#9e0000` | 24-30 inches |

## 2 m temperature (°F, 5 °F bands)

Source: NWS NDFD temperature map service legend (layer TempF, 1 °F bins), swatches decoded, <https://mapservices.weather.noaa.gov/raster/rest/services/NDFD/NDFD_temp/MapServer/legend?f=json>. NDFD colours change every 1 °F; each 5 °F band takes the colour of the 1 °F bin holding its centre (e.g. 30–35 °F uses the 32–33 °F bin). The 32 °F isotherm is drawn heavier on top.

| Band (°F) | Colour | NDFD bin |
|---|---|---|
| -30–-25 | `#ffdeff` | -27.99999999 - -27 |
| -25–-20 | `#ffabff` | -22.99999999 - -22 |
| -20–-15 | `#ff75ff` | -17.99999999 - -17 |
| -15–-10 | `#ff33ff` | -12.99999999 - -12 |
| -10–-5 | `#e100ff` | -7.999999999 - -7 |
| -5–0 | `#ae00ff` | -2.999999999 - -2 |
| 0–5 | `#7700ff` | 2.000000001 - 3 |
| 5–10 | `#3300ff` | 7.000000001 - 8 |
| 10–15 | `#2638ff` | 12.00000001 - 13 |
| 15–20 | `#3870ff` | 17.00000001 - 18 |
| 20–25 | `#38a9ff` | 22.00000001 - 23 |
| 25–30 | `#21e9ff` | 27.00000001 - 28 |
| 30–35 | `#24ffda` | 32.00000001 - 33 |
| 35–40 | `#30ff9f` | 37.00000001 - 38 |
| 40–45 | `#2bff67` | 42.00000001 - 43 |
| 45–50 | `#14ff24` | 47.00000001 - 48 |
| 50–55 | `#51ff00` | 52.00000001 - 53 |
| 55–60 | `#8cff00` | 57.00000001 - 58 |
| 60–65 | `#bfff00` | 62.00000001 - 63 |
| 65–70 | `#f2ff00` | 67.00000001 - 68 |
| 70–75 | `#ffea00` | 72.00000001 - 73 |
| 75–80 | `#ffc800` | 77.00000001 - 78 |
| 80–85 | `#ffa600` | 82.00000001 - 83 |
| 85–90 | `#ff8800` | 87.00000001 - 88 |
| 90–95 | `#e66700` | 92.00000001 - 93 |
| 95–100 | `#c44b00` | 97.00000001 - 98 |
| 100–105 | `#a32e00` | 102.0000001 - 103 |
| 105–110 | `#871000` | 107.0000001 - 108 |

## 24 h precipitation (inches)

Source: NWS RFC QPE map service legend (Image, 24 h layer), swatches decoded, <https://mapservices.weather.noaa.gov/raster/rest/services/obs/rfc_qpe/MapServer/legend?f=json>. Where a requested class spans two NWS classes (0.5–1, 2–3, 3+) it takes the lower NWS class's colour.

| Class (in) | Colour | NWS class |
|---|---|---|
| 0.01–0.1 | `#14c8fa` | 0.01 to 0.1 |
| 0.1–0.25 | `#3d85c6` | 0.1 to 0.25 |
| 0.25–0.5 | `#001432` | 0.25 to 0.5 |
| 0.5–1 | `#00fa14` | 0.5 to 0.75 |
| 1–1.5 | `#00640a` | 1 to 1.5 |
| 1.5–2 | `#fafa00` | 1.5 to 2 |
| 2–3 | `#ffd966` | 2 to 2.5 |
| 3+ | `#fa0000` | 3 to 4 |

Full RFC QPE legend as published: Greater than or equal to 10 `#dcdcdc`, 8 to 10 `#7d4be1`, 6 to 8 `#fa00fa`, 5 to 6 `#7d0000`, 4 to 5 `#af0000`, 3 to 4 `#fa0000`, 2.5 to 3 `#fa9600`, 2 to 2.5 `#ffd966`, 1.5 to 2 `#fafa00`, 1 to 1.5 `#00640a`, 0.75 to 1 `#00a00f`, 0.5 to 0.75 `#00fa14`, 0.25 to 0.5 `#001432`, 0.1  to  0.25 `#3d85c6`, 0.01 to 0.1 `#14c8fa`, Missing data `#7d7d7d`

## Reference only: MetPy `precipitation` colour table

Source: MetPy (BSD-3), <https://raw.githubusercontent.com/Unidata/MetPy/main/src/metpy/plots/colortable_files/precipitation.tbl>. The `.tbl` file lists 21 colours without class bounds, so it is not used for the classes above: `#ffffff`, `#50d0d0`, `#00ffff`, `#00e080`, `#00c000`, `#80e000`, `#ffff00`, `#ffa000`, `#ff0000`, `#ff2080`, `#f040ff`, `#8020ff`, `#4040ff`, `#202080`, `#202020`, `#808080`, `#e0e0e0`, `#eed4bc`, `#daa678`, `#a06c3c`, `#663300`.
