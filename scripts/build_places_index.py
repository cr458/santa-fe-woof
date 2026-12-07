#!/usr/bin/env python3
"""Build expanded `web/v2/data/places.json` combining:
  1. All 20 original places (exact slug/point compatibility preserved)
  2. Santa Fe neighborhoods, metro ZIP codes (87501-87508), landmarks, weather stations,
     surrounding Northern NM villages/towns, and Sangre de Cristo / Jemez peaks
  3. All 27 curated trails from `config/sf_trails.geojson` (linked via `trail_id`)

Elevations for new places are sampled directly from `web/v2/data/dem_crest.png` (~70 m)
and `web/v2/data/dem_region.png` (~250 m) so every entry matches the live readout DEM.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "web" / "v2" / "data"
TRAILS_PATH = ROOT / "config" / "sf_trails.geojson"
OUT_PATH = DATA_DIR / "places.json"

# Forecast grid domains (must match manifest.json and nest/manifest.json)
D01_BOUNDS = (35.31, 36.39, -107.00, -105.07)  # lat0, lat1, lon0, lon1
D02_BOUNDS = (35.49, 35.94, -106.13, -105.65)


def in_bounds(lat: float, lon: float, bounds: tuple[float, float, float, float]) -> bool:
    lat0, lat1, lon0, lon1 = bounds
    return lat0 <= lat <= lat1 and lon0 <= lon <= lon1


class DemSampler:
    def __init__(self) -> None:
        m = json.loads((DATA_DIR / "manifest.json").read_text())
        self.layers = []
        for key in ("crest", "region"):
            info = m["dem"][key]
            arr = np.asarray(Image.open(DATA_DIR / info["file"]))
            ft = arr[:, :, 0].astype(np.float32) * 256.0 + arr[:, :, 1].astype(np.float32)
            lon0, lat0, lon1, lat1 = info["bbox"]
            self.layers.append((ft, lon0, lat0, lon1, lat1))

    def sample_ft(self, lat: float, lon: float) -> int | None:
        for ft, lon0, lat0, lon1, lat1 in self.layers:
            if lat0 <= lat <= lat1 and lon0 <= lon <= lon1:
                h, w = ft.shape
                ix = float(np.clip((lon - lon0) / (lon1 - lon0) * (w - 1), 0, w - 1))
                iy = float(np.clip((lat1 - lat) / (lat1 - lat0) * (h - 1), 0, h - 1))
                x0, y0 = int(ix), int(iy)
                x1, y1 = min(x0 + 1, w - 1), min(y0 + 1, h - 1)
                dx, dy = ix - x0, iy - y0
                v = (
                    ft[y0, x0] * (1 - dx) * (1 - dy)
                    + ft[y0, x1] * dx * (1 - dy)
                    + ft[y1, x0] * (1 - dx) * dy
                    + ft[y1, x1] * dx * dy
                )
                return int(round(float(v) / 10.0) * 10)
        return None


# Section A: Original 20 entries — exact slug, name, kind, lat, lon, elev_ft, point preserved
CORE_PLACES: list[dict] = [
    {"slug": "santa-fe-plaza", "name": "Santa Fe Plaza", "kind": "town", "area": "Santa Fe",
     "lat": 35.687, "lon": -105.9378, "elev_ft": 7000, "point": "plaza",
     "aliases": ["santa fe", "downtown", "plaza", "sf", "87501"]},
    {"slug": "ski-santa-fe", "name": "Ski Santa Fe base", "kind": "base", "area": "Ski Basin",
     "lat": 35.796, "lon": -105.8013, "elev_ft": 10350, "point": "skibase",
     "aliases": ["ski basin", "ski santa fe base", "santa fe ski basin", "totemoff"]},
    {"slug": "deception-peak", "name": "Deception Peak", "kind": "peak", "area": "Sangre de Cristo",
     "lat": 35.79488, "lon": -105.77285, "elev_ft": 12330, "point": "deception",
     "aliases": ["deception", "millennium top"]},
    {"slug": "lake-peak", "name": "Lake Peak", "kind": "peak", "area": "Sangre de Cristo",
     "lat": 35.79631, "lon": -105.77147, "elev_ft": 12420, "point": "lake",
     "aliases": ["lake peak summit"]},
    {"slug": "santa-fe-baldy", "name": "Santa Fe Baldy", "kind": "peak", "area": "Pecos Wilderness",
     "lat": 35.83223, "lon": -105.75822, "elev_ft": 12620, "point": "baldy",
     "aliases": ["baldy", "baldy summit"]},
    {"slug": "tesuque-peak", "name": "Tesuque Peak (Aspen Vista)", "kind": "peak", "area": "Sangre de Cristo",
     "lat": 35.78502, "lon": -105.78222, "elev_ft": 12050, "point": "tesuque",
     "aliases": ["aspen vista summit", "tesuque peak summit"]},
    {"slug": "santa-fe-snotel", "name": "Santa Fe SNOTEL 922", "kind": "snotel", "area": "Ski Basin",
     "lat": 35.772, "lon": -105.785, "elev_ft": 11480, "point": "snotel922",
     "aliases": ["snotel 922", "snotel", "nrcs 922"]},
    {"slug": "truchas-peak", "name": "Truchas Peak", "kind": "peak", "area": "Pecos Wilderness",
     "lat": 35.96248, "lon": -105.64512, "elev_ft": 13100, "point": "truchas",
     "aliases": ["south truchas", "truchas peaks"]},
    {"slug": "los-alamos", "name": "Los Alamos", "kind": "town", "area": "Pajarito Plateau",
     "lat": 35.88137, "lon": -106.2989, "elev_ft": 7310, "point": "losalamos",
     "aliases": ["lanl", "klam", "87544"]},
    {"slug": "valle-grande", "name": "Valle Grande (Valles Caldera)", "kind": "valley", "area": "Jemez Mountains",
     "lat": 35.858, "lon": -106.487, "elev_ft": 8500, "point": "vallegrande",
     "aliases": ["valles caldera", "caldera"]},
    {"slug": "pecos", "name": "Pecos", "kind": "town", "area": "Pecos Valley",
     "lat": 35.57452, "lon": -105.6752, "elev_ft": 6920, "point": "pecos",
     "aliases": ["pecos nm", "87552"]},
    {"slug": "espanola", "name": "Española", "kind": "town", "area": "Rio Grande Valley",
     "lat": 35.99109, "lon": -106.0808, "elev_ft": 5590, "point": "espanola",
     "aliases": ["espanola", "87532"]},
    {"slug": "aspen-vista", "name": "Aspen Vista trailhead", "kind": "trailhead", "area": "Ski Basin",
     "lat": 35.77724, "lon": -105.8107, "elev_ft": 9980, "point": None,
     "aliases": ["aspen vista", "aspen vista picnic"]},
    {"slug": "hyde-park", "name": "Hyde Memorial State Park", "kind": "park", "area": "Sangre de Cristo",
     "lat": 35.73697, "lon": -105.8361, "elev_ft": 8570, "point": None,
     "aliases": ["hyde park", "hyde memorial"]},
    {"slug": "winsor-trailhead", "name": "Winsor trailhead (Ski Santa Fe lot)", "kind": "trailhead", "area": "Ski Basin",
     "lat": 35.7963, "lon": -105.803, "elev_ft": 10300, "point": None,
     "aliases": ["winsor", "trail 254", "upper winsor"]},
    {"slug": "canyon-road", "name": "Canyon Road", "kind": "neighbourhood", "area": "Santa Fe",
     "lat": 35.68159, "lon": -105.9281, "elev_ft": 7070, "point": None,
     "aliases": ["canyon rd"]},
    {"slug": "tesuque", "name": "Tesuque", "kind": "village", "area": "Tesuque Valley",
     "lat": 35.76242, "lon": -105.9323, "elev_ft": 6760, "point": None,
     "aliases": ["tesuque village", "87574"]},
    {"slug": "eldorado", "name": "Eldorado", "kind": "neighbourhood", "area": "Eldorado",
     "lat": 35.529, "lon": -105.931, "elev_ft": 6710, "point": None,
     "aliases": ["eldorado at santa fe", "87508"]},
    {"slug": "taos", "name": "Taos", "kind": "town", "area": "Taos County",
     "lat": 36.40724, "lon": -105.5731, "elev_ft": 6970, "point": None,
     "aliases": ["taos nm", "87571"]},
    {"slug": "albuquerque", "name": "Albuquerque", "kind": "city", "area": "Middle Rio Grande",
     "lat": 35.08449, "lon": -106.6504, "elev_ft": 4950, "point": None,
     "aliases": ["abq", "burque"]},
]

# Sections B-E: Curated Santa Fe neighborhoods, metro ZIP codes, landmarks, villages, and peaks
EXTRA_PLACES: list[dict] = [
    # --- Santa Fe Neighborhoods & Districts ---
    {"slug": "railyard", "name": "Santa Fe Railyard", "kind": "neighbourhood", "area": "Santa Fe",
     "lat": 35.6808, "lon": -105.9482, "aliases": ["railyard district", "farmers market", "rail runner"]},
    {"slug": "south-capitol", "name": "South Capitol", "kind": "neighbourhood", "area": "Santa Fe",
     "lat": 35.6764, "lon": -105.9397, "aliases": ["don gaspar", "capitol"]},
    {"slug": "historic-eastside", "name": "Historic Eastside", "kind": "neighbourhood", "area": "Santa Fe",
     "lat": 35.6838, "lon": -105.9212, "aliases": ["eastside", "acequia madre", "upper eastside"]},
    {"slug": "cerro-gordo", "name": "Cerro Gordo / Upper Canyon", "kind": "neighbourhood", "area": "Santa Fe",
     "lat": 35.6800, "lon": -105.9105, "aliases": ["cerro gordo", "upper canyon road", "east foothills"]},
    {"slug": "museum-hill", "name": "Museum Hill", "kind": "neighbourhood", "area": "Santa Fe",
     "lat": 35.6644, "lon": -105.9255, "aliases": ["camino lejo", "botanical garden", "folk art museum"]},
    {"slug": "guadalupe-district", "name": "Guadalupe District", "kind": "neighbourhood", "area": "Santa Fe",
     "lat": 35.6860, "lon": -105.9455, "aliases": ["guadalupe", "devargas"]},
    {"slug": "fort-marcy", "name": "Fort Marcy / Hillside", "kind": "neighbourhood", "area": "Santa Fe",
     "lat": 35.6915, "lon": -105.9308, "aliases": ["hillside", "cross of the martyrs", "fort marcy hill"]},
    {"slug": "casa-solana", "name": "Casa Solana", "kind": "neighbourhood", "area": "Santa Fe",
     "lat": 35.6947, "lon": -105.9553, "aliases": ["westside", "west alameda"]},
    {"slug": "midtown-santa-fe", "name": "Midtown Santa Fe", "kind": "neighbourhood", "area": "Santa Fe",
     "lat": 35.6611, "lon": -105.9735, "aliases": ["midtown", "st michaels", "siler rufina"]},
    {"slug": "hopewell-mann", "name": "Hopewell / Mann", "kind": "neighbourhood", "area": "Santa Fe",
     "lat": 35.6656, "lon": -105.9628, "aliases": ["hopewell", "st francis"]},
    {"slug": "bellamah", "name": "Bellamah / Rodeo", "kind": "neighbourhood", "area": "Santa Fe",
     "lat": 35.6465, "lon": -105.9655, "aliases": ["bellamah", "rodeo road", "zia road"]},
    {"slug": "arroyo-chamiso", "name": "Arroyo Chamiso / Casa Linda", "kind": "neighbourhood", "area": "Santa Fe",
     "lat": 35.6425, "lon": -105.9485, "aliases": ["casa linda", "old pecos trail", "arroyo chamiso"]},
    {"slug": "southside-santa-fe", "name": "Southside Santa Fe", "kind": "neighbourhood", "area": "Santa Fe",
     "lat": 35.6350, "lon": -106.0080, "aliases": ["southside", "airport road", "cerrillos south", "villa linda"]},
    {"slug": "tierra-contenta", "name": "Tierra Contenta", "kind": "neighbourhood", "area": "Santa Fe",
     "lat": 35.6302, "lon": -106.0402, "aliases": ["jaguar drive", "south meadows"]},
    {"slug": "agua-fria", "name": "Agua Fria Village", "kind": "neighbourhood", "area": "Santa Fe",
     "lat": 35.6628, "lon": -106.0151, "aliases": ["agua fria"]},
    {"slug": "aldea", "name": "Aldea de Santa Fe", "kind": "neighbourhood", "area": "Northwest Santa Fe",
     "lat": 35.7165, "lon": -106.0110, "aliases": ["aldea", "nm 599"]},
    {"slug": "las-campanas", "name": "Las Campanas", "kind": "neighbourhood", "area": "Northwest Santa Fe",
     "lat": 35.7245, "lon": -106.0480, "aliases": ["club at las campanas"]},
    {"slug": "monte-sereno", "name": "Monte Sereno", "kind": "neighbourhood", "area": "Northwest Santa Fe",
     "lat": 35.7235, "lon": -105.9575, "aliases": ["casas de san juan"]},
    {"slug": "tano-road", "name": "Tano Road", "kind": "neighbourhood", "area": "North Santa Fe",
     "lat": 35.7410, "lon": -105.9570, "aliases": ["tano", "las dos"]},
    {"slug": "rancho-viejo", "name": "Rancho Viejo", "kind": "neighbourhood", "area": "South Santa Fe",
     "lat": 35.5900, "lon": -105.9800, "aliases": ["rancho viejo de santa fe", "iaia"]},
    {"slug": "arroyo-hondo-village", "name": "Arroyo Hondo / Old Las Vegas Hwy", "kind": "neighbourhood", "area": "Southeast Santa Fe",
     "lat": 35.6140, "lon": -105.9180, "aliases": ["old las vegas highway", "seton village"]},
    {"slug": "sunlit-hills", "name": "Sunlit Hills", "kind": "neighbourhood", "area": "Southeast Santa Fe",
     "lat": 35.6050, "lon": -105.8750, "aliases": ["bobcat trail", "apache ridge"]},
    {"slug": "canada-de-los-alamos", "name": "Cañada de los Alamos", "kind": "village", "area": "Southeast Santa Fe",
     "lat": 35.5880, "lon": -105.8440, "aliases": ["canada de los alamos"]},
    {"slug": "la-cienega", "name": "La Cienega", "kind": "village", "area": "Southwest Santa Fe",
     "lat": 35.5658, "lon": -106.1030, "aliases": ["el rancho de las golondrinas", "la cieneguilla"]},
    {"slug": "lamy", "name": "Lamy", "kind": "village", "area": "Galisteo Basin",
     "lat": 35.4810, "lon": -105.8800, "aliases": ["lamy amtrak", "legal tender"]},

    # --- Santa Fe Metro ZIP Codes (0 ms local ZIP lookup) ---
    {"slug": "zip-87501", "name": "87501 — Downtown & Eastside Santa Fe", "kind": "zip", "area": "Santa Fe",
     "lat": 35.6870, "lon": -105.9378, "aliases": ["87501", "zip 87501"]},
    {"slug": "zip-87505", "name": "87505 — South Capitol, Midtown & Rodeo", "kind": "zip", "area": "Santa Fe",
     "lat": 35.6565, "lon": -105.9570, "aliases": ["87505", "zip 87505"]},
    {"slug": "zip-87506", "name": "87506 — North Santa Fe, Tesuque & Las Campanas", "kind": "zip", "area": "North Santa Fe",
     "lat": 35.7360, "lon": -105.9620, "aliases": ["87506", "zip 87506"]},
    {"slug": "zip-87507", "name": "87507 — Southside, Tierra Contenta & Airport Rd", "kind": "zip", "area": "Southside Santa Fe",
     "lat": 35.6365, "lon": -106.0170, "aliases": ["87507", "zip 87507"]},
    {"slug": "zip-87508", "name": "87508 — Eldorado, Rancho Viejo & Turquoise Trail", "kind": "zip", "area": "Eldorado",
     "lat": 35.5550, "lon": -105.9480, "aliases": ["87508", "zip 87508"]},

    # --- Landmarks, Weather Stations, Campgrounds & Ski/Rec ---
    {"slug": "ksaf-airport", "name": "Santa Fe Regional Airport (KSAF)", "kind": "station", "area": "Southside Santa Fe",
     "lat": 35.6171, "lon": -106.0894, "aliases": ["ksaf", "saf", "santa fe airport", "airport"]},
    {"slug": "sfwn5-raws", "name": "Santa Fe Canyon RAWS (SFWN5)", "kind": "station", "area": "Foothills",
     "lat": 35.68686, "lon": -105.86031, "aliases": ["sfwn5", "raws", "santa fe watershed"]},
    {"slug": "meow-wolf", "name": "Meow Wolf Santa Fe", "kind": "landmark", "area": "Midtown Santa Fe",
     "lat": 35.6545, "lon": -105.9966, "aliases": ["house of eternal return", "siler road"]},
    {"slug": "santa-fe-opera", "name": "Santa Fe Opera", "kind": "landmark", "area": "North Santa Fe",
     "lat": 35.7647, "lon": -105.9708, "aliases": ["opera"]},
    {"slug": "ten-thousand-waves", "name": "Ten Thousand Waves", "kind": "landmark", "area": "Foothills",
     "lat": 35.7069, "lon": -105.8878, "aliases": ["10000 waves", "10k waves", "izanami"]},
    {"slug": "st-johns-college", "name": "St. John's College", "kind": "landmark", "area": "Eastside",
     "lat": 35.6673, "lon": -105.9125, "aliases": ["st johns", "atalaya parking"]},
    {"slug": "christus-st-vincent", "name": "CHRISTUS St. Vincent Hospital", "kind": "landmark", "area": "Midtown Santa Fe",
     "lat": 35.6650, "lon": -105.9482, "aliases": ["hospital", "st vincent"]},
    {"slug": "sfcc", "name": "Santa Fe Community College", "kind": "landmark", "area": "South Santa Fe",
     "lat": 35.6042, "lon": -105.9866, "aliases": ["sfcc"]},
    {"slug": "bishops-lodge", "name": "Bishop's Lodge", "kind": "landmark", "area": "Tesuque Valley",
     "lat": 35.7364, "lon": -105.9084, "aliases": ["bishops lodge"]},
    {"slug": "black-canyon-campground", "name": "Black Canyon Campground", "kind": "campground", "area": "Sangre de Cristo",
     "lat": 35.7242, "lon": -105.8535, "aliases": ["black canyon"]},
    {"slug": "big-tesuque-campground", "name": "Big Tesuque Campground", "kind": "campground", "area": "Sangre de Cristo",
     "lat": 35.7580, "lon": -105.8220, "aliases": ["big tesuque"]},
    {"slug": "hyde-park-road", "name": "Hyde Park Road / Ski Basin Rd (NM-475)", "kind": "road", "area": "Sangre de Cristo",
     "lat": 35.7160, "lon": -105.8750, "aliases": ["nm 475", "nm-475", "ski basin road", "hyde park rd"]},
    {"slug": "bandelier", "name": "Bandelier National Monument", "kind": "park", "area": "Pajarito Plateau",
     "lat": 35.7789, "lon": -106.2712, "aliases": ["frijoles canyon", "bandelier visitor center"]},
    {"slug": "pecos-nhp", "name": "Pecos National Historical Park", "kind": "park", "area": "Pecos Valley",
     "lat": 35.5500, "lon": -105.6895, "aliases": ["pecos ruins", "pecos pueblo"]},
    {"slug": "pajarito-mountain", "name": "Pajarito Mountain Ski Area", "kind": "base", "area": "Jemez Mountains",
     "lat": 35.8938, "lon": -106.3910, "aliases": ["pajarito", "pajarito ski"]},
    {"slug": "sipapu", "name": "Sipapu Ski Resort", "kind": "base", "area": "Sangre de Cristo",
     "lat": 36.1558, "lon": -105.5480, "aliases": ["sipapu ski"]},

    # --- Surrounding Northern NM Villages & Towns ---
    {"slug": "glorieta", "name": "Glorieta", "kind": "village", "area": "Glorieta",
     "lat": 35.5880, "lon": -105.7685, "aliases": ["glorieta pass", "glorieta camps", "87535"]},
    {"slug": "rowe", "name": "Rowe", "kind": "village", "area": "Pecos Valley",
     "lat": 35.4920, "lon": -105.6720, "aliases": ["rowe mesa", "87562"]},
    {"slug": "tererro", "name": "Tererro (Pecos Canyon)", "kind": "village", "area": "Pecos Canyon",
     "lat": 35.7510, "lon": -105.6765, "aliases": ["pecos canyon", "nm 63", "87573"]},
    {"slug": "cowles", "name": "Cowles", "kind": "village", "area": "Pecos Canyon",
     "lat": 35.8140, "lon": -105.6610, "aliases": ["upper pecos", "panchuela"]},
    {"slug": "madrid", "name": "Madrid", "kind": "village", "area": "Turquoise Trail",
     "lat": 35.4060, "lon": -106.1540, "aliases": ["turquoise trail", "nm 14", "87010"]},
    {"slug": "cerrillos", "name": "Cerrillos", "kind": "village", "area": "Turquoise Trail",
     "lat": 35.4368, "lon": -106.1260, "aliases": ["cerrillos hills", "87010"]},
    {"slug": "galisteo", "name": "Galisteo", "kind": "village", "area": "Galisteo Basin",
     "lat": 35.3945, "lon": -105.9475, "aliases": ["galisteo village", "87540"]},
    {"slug": "pojoaque", "name": "Pojoaque", "kind": "village", "area": "Pojoaque Valley",
     "lat": 35.8935, "lon": -106.0213, "aliases": ["pojoaque pueblo", "buffalo thunder", "87506"]},
    {"slug": "nambe", "name": "Nambé", "kind": "village", "area": "Pojoaque Valley",
     "lat": 35.8840, "lon": -105.9635, "aliases": ["nambe", "nambe falls", "nambe pueblo"]},
    {"slug": "chupadero", "name": "Chupadero", "kind": "village", "area": "Tesuque Valley",
     "lat": 35.8155, "lon": -105.9015, "aliases": []},
    {"slug": "rio-en-medio-village", "name": "Río en Medio", "kind": "village", "area": "Tesuque Valley",
     "lat": 35.8035, "lon": -105.9005, "aliases": ["rio en medio village"]},
    {"slug": "chimayo", "name": "Chimayó", "kind": "village", "area": "High Road",
     "lat": 35.9970, "lon": -105.9343, "aliases": ["chimayo", "santuario de chimayo", "87522"]},
    {"slug": "cundiyo", "name": "Cundiyó", "kind": "village", "area": "High Road",
     "lat": 35.9595, "lon": -105.8940, "aliases": ["cundiyo"]},
    {"slug": "cordova", "name": "Córdova", "kind": "village", "area": "High Road",
     "lat": 36.0065, "lon": -105.8620, "aliases": ["cordova"]},
    {"slug": "truchas-village", "name": "Truchas", "kind": "village", "area": "High Road",
     "lat": 36.0435, "lon": -105.8125, "aliases": ["truchas nm", "high road to taos", "87578"]},
    {"slug": "penasco", "name": "Peñasco", "kind": "village", "area": "High Road",
     "lat": 36.1695, "lon": -105.6865, "aliases": ["penasco", "87553"]},
    {"slug": "dixon", "name": "Dixon", "kind": "village", "area": "Rio Grande Gorge",
     "lat": 36.1985, "lon": -105.8895, "aliases": ["embudo", "87527"]},
    {"slug": "abiquiu", "name": "Abiquiú", "kind": "village", "area": "Chama Valley",
     "lat": 36.2072, "lon": -106.3186, "aliases": ["abiquiu", "ghost ranch", "87510"]},
    {"slug": "white-rock", "name": "White Rock", "kind": "town", "area": "Pajarito Plateau",
     "lat": 35.8195, "lon": -106.2143, "aliases": ["white rock overlook", "87547"]},
    {"slug": "jemez-springs", "name": "Jemez Springs", "kind": "village", "area": "Jemez Mountains",
     "lat": 35.7686, "lon": -106.6922, "aliases": ["jemez", "87025"]},
    {"slug": "cochiti-lake", "name": "Cochiti Lake", "kind": "village", "area": "Rio Grande Valley",
     "lat": 35.6378, "lon": -106.3420, "aliases": ["cochiti", "cochiti dam", "87083"]},
    {"slug": "tent-rocks", "name": "Kasha-Katuwe Tent Rocks", "kind": "park", "area": "Jemez Foothills",
     "lat": 35.6675, "lon": -106.4105, "aliases": ["tent rocks", "kasha katuwe"]},
    {"slug": "las-vegas-nm", "name": "Las Vegas, NM", "kind": "town", "area": "Las Vegas",
     "lat": 35.5933, "lon": -105.2253, "aliases": ["las vegas", "klvs", "montezuma", "87701"]},
    {"slug": "mora", "name": "Mora", "kind": "village", "area": "Mora Valley",
     "lat": 35.9742, "lon": -105.3300, "aliases": ["mora nm", "87732"]},
    {"slug": "bernalillo", "name": "Bernalillo", "kind": "town", "area": "Middle Rio Grande",
     "lat": 35.3150, "lon": -106.5550, "aliases": ["87004"]},

    # --- Notable Summits & Alpine Lakes ---
    {"slug": "atalaya-mountain", "name": "Atalaya Mountain", "kind": "peak", "area": "Foothills",
     "lat": 35.66703, "lon": -105.87614, "aliases": ["atalaya", "atalaya summit"]},
    {"slug": "picacho-peak", "name": "Picacho Peak", "kind": "peak", "area": "Foothills",
     "lat": 35.67794, "lon": -105.88683, "aliases": ["picacho"]},
    {"slug": "sun-mountain", "name": "Sun Mountain", "kind": "peak", "area": "Foothills",
     "lat": 35.65923, "lon": -105.91231, "aliases": []},
    {"slug": "thompson-peak", "name": "Thompson Peak", "kind": "peak", "area": "Sangre de Cristo",
     "lat": 35.67075, "lon": -105.80590, "aliases": []},
    {"slug": "glorieta-baldy", "name": "Glorieta Baldy", "kind": "peak", "area": "Glorieta",
     "lat": 35.64943, "lon": -105.80013, "aliases": ["glorieta baldy lookout"]},
    {"slug": "penitente-peak", "name": "Penitente Peak", "kind": "peak", "area": "Pecos Wilderness",
     "lat": 35.84346, "lon": -105.75864, "aliases": ["penitente"]},
    {"slug": "puerto-nambe", "name": "Puerto Nambé", "kind": "pass", "area": "Pecos Wilderness",
     "lat": 35.8165, "lon": -105.7640, "aliases": ["puerto nambe"]},
    {"slug": "nambe-lake", "name": "Nambé Lake", "kind": "lake", "area": "Pecos Wilderness",
     "lat": 35.8068, "lon": -105.7745, "aliases": ["nambe lake"]},
    {"slug": "lake-katherine", "name": "Lake Katherine", "kind": "lake", "area": "Pecos Wilderness",
     "lat": 35.8266, "lon": -105.7445, "aliases": ["katherine lake"]},
    {"slug": "stewart-lake", "name": "Stewart Lake", "kind": "lake", "area": "Pecos Wilderness",
     "lat": 35.8330, "lon": -105.7222, "aliases": []},
    {"slug": "spirit-lake", "name": "Spirit Lake", "kind": "lake", "area": "Pecos Wilderness",
     "lat": 35.8080, "lon": -105.7270, "aliases": []},
    {"slug": "jicarita-peak", "name": "Jicarita Peak", "kind": "peak", "area": "Pecos Wilderness",
     "lat": 36.04954, "lon": -105.55319, "aliases": ["jicarita"]},
    {"slug": "chicoma-mountain", "name": "Chicoma Mountain", "kind": "peak", "area": "Jemez Mountains",
     "lat": 36.00896, "lon": -106.38629, "aliases": ["chicoma"]},
    {"slug": "redondo-peak", "name": "Redondo Peak", "kind": "peak", "area": "Jemez Mountains",
     "lat": 35.86916, "lon": -106.56401, "aliases": ["redondo"]},
]


def trail_aliases(props: dict) -> list[str]:
    out: list[str] = []
    name = props["name"]
    m = re.search(r"#(\d+)", name)
    if m:
        no = m.group(1)
        out.extend([f"trail {no}", f"#{no}", no])
    clean = re.sub(r"\s*\([^)]*\)", "", name).strip().lower()
    if clean and clean != name.lower():
        out.append(clean)
    if props.get("area"):
        out.append(props["area"].lower())
    for act in props.get("activities") or []:
        if act == "mtb":
            out.append("mountain bike")
        out.append(act)
    # Dedupe preserving order
    seen: set[str] = set()
    uniq: list[str] = []
    for a in out:
        if a and a not in seen:
            seen.add(a)
            uniq.append(a)
    return uniq


def main() -> None:
    dem = DemSampler()
    places: list[dict] = []
    seen_slugs: set[str] = set()

    def add_entry(item: dict, preserve_elev: bool = False) -> None:
        slug = item["slug"]
        if slug in seen_slugs:
            raise ValueError(f"Duplicate slug: {slug}")
        seen_slugs.add(slug)
        lat = round(float(item["lat"]), 5)
        lon = round(float(item["lon"]), 5)
        elev = item.get("elev_ft")
        if not preserve_elev or elev is None:
            sampled = dem.sample_ft(lat, lon)
            if sampled is not None:
                elev = sampled
        entry: dict = {
            "slug": slug,
            "name": item["name"],
            "kind": item["kind"],
            "area": item.get("area", "Northern NM"),
            "lat": lat,
            "lon": lon,
            "elev_ft": elev,
            "point": item.get("point", None),
            "in_d02": in_bounds(lat, lon, D02_BOUNDS),
            "in_d01": in_bounds(lat, lon, D01_BOUNDS),
            "aliases": item.get("aliases", []),
        }
        for opt in ("trail_id", "high_point_ft", "distance_mi", "activities"):
            if opt in item and item[opt] is not None:
                entry[opt] = item[opt]
        places.append(entry)

    for p in CORE_PLACES:
        add_entry(p, preserve_elev=True)

    for p in EXTRA_PLACES:
        add_entry(p, preserve_elev=False)

    # Merge all 27 curated trails from config/sf_trails.geojson
    trails_fc = json.loads(TRAILS_PATH.read_text())
    for feat in trails_fc.get("features", []):
        props = feat.get("properties") or {}
        tid = props["id"]
        th = props["trailhead"]
        hp = props.get("high_point") or th
        add_entry(
            {
                "slug": f"trail-{tid}",
                "name": props["name"],
                "kind": "trail",
                "area": props.get("area", "Santa Fe Trails"),
                "lat": th["lat"],
                "lon": th["lon"],
                "elev_ft": int(round(th["elev_ft"] / 10.0) * 10),
                "high_point_ft": int(round(hp["elev_ft"] / 10.0) * 10),
                "distance_mi": props.get("distance_mi"),
                "activities": props.get("activities") or [],
                "trail_id": tid,
                "point": None,
                "aliases": trail_aliases(props),
            },
            preserve_elev=True,
        )

    payload = {
        "schema": "sfwx.places/v1",
        "count": len(places),
        "places": places,
    }
    OUT_PATH.write_text(json.dumps(payload, separators=(",", ":"), ensure_ascii=False) + "\n")

    n_d02 = sum(1 for p in places if p["in_d02"])
    n_d01 = sum(1 for p in places if p["in_d01"])
    n_trails = sum(1 for p in places if p.get("trail_id"))
    print(
        f"Wrote {OUT_PATH} ({OUT_PATH.stat().st_size:,} bytes): "
        f"{len(places)} total ({n_d02} in 333m d02, {n_d01} in 1km d01, {n_trails} trails)"
    )


if __name__ == "__main__":
    main()
