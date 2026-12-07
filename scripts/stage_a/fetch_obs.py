#!/usr/bin/env python3
"""Stage A observations: ASOS from IEM (asos.py) and SNOTEL hourly air temperature.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/stage_a/fetch_obs.py

SNOTEL: the protocol names NRCS AWDB first. On 6 Dec 2026 AWDB timed out (as it returned 502/504 on 5 Dec), so this
reads the same SNOTEL transmissions from the Iowa Environmental Mesonet SHEF archive (network NM_DCP, UTC times),
the protocol's fallback. SHEF ids matched to the SNOTEL sites by position (all within 0.6 km):
921 ELCN5, 922 SFSN5, 854 WSSN5, 708 QMZN5, 1254 SBAN5, 1083 TREN5, 1173 GAPN5, 491 GLGN5. Air temperature = the
TAIR* column (F). IEM's SHEF times are already UTC, so the PST conversion the AWDB route would need does not apply.

ASOS: routine (report_type 3) and special (4) METARs, tmpf (F) and sknt (kt), UTC.

Writes data/stage_a/obs_raw_asos.csv and obs_raw_snotel.csv (raw), and data/stage_a/obs_hourly.csv: one row per
station and valid hour with the matched value and its offset in minutes, after QC (temperature -40..110 F; a SNOTEL
hour that jumps more than 25 F from both neighbours is dropped). Matching: the report nearest the valid hour within
+-30 min, routine METARs preferred over specials at equal distance.
"""
import io, time, urllib.request, pathlib, sys
import numpy as np, pandas as pd

ROOT = pathlib.Path(__file__).resolve().parents[2]
OUT = ROOT / "data/stage_a"
SHEF = {"921": "ELCN5", "922": "SFSN5", "854": "WSSN5", "708": "QMZN5", "1254": "SBAN5", "1083": "TREN5",
        "1173": "GAPN5", "491": "GLGN5"}
ASOS = ["SAF", "LAM", "LVS", "AXX"]
T0, T1 = "2025-12-01T00:00Z", "2026-03-03T00:00Z"

def get(url, tries=5):
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (verification script)"}), timeout=300) as r:
                return r.read().decode()
        except Exception as e:
            print("retry", e, flush=True); time.sleep(10 * (k + 1))
    raise RuntimeError(url)

def fetch_asos():
    q = "&".join(f"station={s}" for s in ASOS)
    u = ("https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py?" + q +
         "&data=tmpf&data=sknt&data=metar&year1=2025&month1=12&day1=1&year2=2026&month2=3&day2=3&tz=Etc%2FUTC"
         "&format=onlycomma&latlon=no&elev=no&missing=M&trace=T&direct=no&report_type=3&report_type=4")
    d = pd.read_csv(io.StringIO(get(u)), na_values=["M"])
    d.to_csv(OUT / "obs_raw_asos.csv", index=False)
    return d

def fetch_snotel():
    frames = []
    for sid, s in SHEF.items():
        u = f"https://mesonet.agron.iastate.edu/cgi-bin/request/hads.py?network=NM_DCP&stations={s}&sts={T0}&ets={T1}"
        d = pd.read_csv(io.StringIO(get(u)))
        tcols = [c for c in d.columns if c.startswith("TAIR")]
        print(sid, s, len(d), "temperature columns:", tcols, flush=True)
        if not tcols:
            continue
        c = "TAIRMZZ" if "TAIRMZZ" in tcols else tcols[0]
        frames.append(pd.DataFrame({"station": f"SNOTEL {sid}", "shef": s, "time": pd.to_datetime(d["utc_valid"], utc=True),
                                    "tmpf": pd.to_numeric(d[c], errors="coerce"), "column": c}))
    d = pd.concat(frames, ignore_index=True)
    d.to_csv(OUT / "obs_raw_snotel.csv", index=False)
    return d

def match(df, kind):
    """Nearest report to each whole UTC hour within +-30 min."""
    rows = []
    for st, g in df.groupby("station"):
        g = g.dropna(subset=["time"]).sort_values("time")
        hours = pd.date_range(g["time"].min().ceil("h"), g["time"].max().floor("h"), freq="h", tz="UTC")
        for var in ("tmpf", "wspd_mph"):
            if var not in g: continue
            gg = g.dropna(subset=[var])
            if gg.empty: continue
            m = pd.merge_asof(pd.DataFrame({"valid": hours}), gg.rename(columns={"time": "t"}).sort_values("t"),
                              left_on="valid", right_on="t", direction="nearest", tolerance=pd.Timedelta("30min"))
            # merge_asof picks the single nearest report; exact-time duplicates were already resolved routine-first
            m = m.dropna(subset=[var])
            for _, r in m.iterrows():
                rows.append({"station": st, "valid": r["valid"], "var": var, "value": r[var],
                             "offset_min": (r["t"] - r["valid"]).total_seconds() / 60})
    return pd.DataFrame(rows)

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    raw = "--from-raw" in sys.argv
    a = pd.read_csv(OUT / "obs_raw_asos.csv", na_values=["M"]) if raw else fetch_asos()
    a = a.rename(columns={"valid": "time"})
    a["time"] = pd.to_datetime(a["time"], utc=True)
    a["station"] = "K" + a["station"].astype(str)
    a["routine"] = ~a["metar"].astype(str).str.contains(r"\bSPECI\b", regex=True)
    a["wspd_mph"] = a["sknt"] * 1.150779
    # prefer routine at the same instant: sort so routine comes first, drop duplicate times
    a = a.sort_values(["station", "time", "routine"], ascending=[True, True, False]).drop_duplicates(["station", "time"])
    s = pd.read_csv(OUT / "obs_raw_snotel.csv") if raw else fetch_snotel()
    s["time"] = pd.to_datetime(s["time"], utc=True)
    # Source integrity (found while decoding, before any scoring): at 08 UTC (midnight PST, the SNOTEL daily summary
    # time) the IEM TAIRMZZ series carries the daily mean, not the hourly reading (e.g. 7.2, 6.6, then 15.03 F at
    # 08Z). 247 of the 08Z values are visibly fractional means; the rest cannot be told apart, so every SNOTEL 08 UTC
    # value is dropped. This removes lead 20 (12Z + 20 h) at the SNOTEL sites.
    n8 = int((s["time"].dt.hour == 8).sum())
    s = s[s["time"].dt.hour != 8]
    print(f"SNOTEL 08 UTC values dropped (daily-summary hour): {n8}", flush=True)
    s = s.sort_values(["station", "time"]).drop_duplicates(["station", "time"])
    # QC (protocol): range for all temperatures; spike rule for SNOTEL on its own hourly series
    a.loc[~a["tmpf"].between(-40, 110), "tmpf"] = np.nan
    s.loc[~s["tmpf"].between(-40, 110), "tmpf"] = np.nan
    spikes = 0
    for st, g in s.groupby("station"):
        t = g["tmpf"].to_numpy(); bad = np.zeros(len(t), bool)
        for i in range(1, len(t) - 1):
            if np.isfinite(t[i]) and np.isfinite(t[i - 1]) and np.isfinite(t[i + 1]) and abs(t[i] - t[i - 1]) > 25 and abs(t[i] - t[i + 1]) > 25:
                bad[i] = True
        spikes += bad.sum(); s.loc[g.index[bad], "tmpf"] = np.nan
    print("SNOTEL spikes dropped:", spikes, flush=True)
    ma = match(a[["station", "time", "tmpf", "wspd_mph", "routine"]], "asos")
    ms = match(s[["station", "time", "tmpf"]], "snotel")
    obs = pd.concat([ma, ms], ignore_index=True)
    obs["valid"] = obs["valid"].dt.strftime("%Y-%m-%dT%H")
    obs.to_csv(OUT / "obs_hourly.csv", index=False)
    print(obs.groupby(["station", "var"]).size().to_string(), flush=True)
    print("offset |min| median by kind:", obs.assign(k=obs.station.str.startswith("K")).groupby("k")["offset_min"].apply(lambda x: x.abs().median()).to_dict())

if __name__ == "__main__":
    main()
