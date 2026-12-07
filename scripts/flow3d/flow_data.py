"""Read the WOOF tornado-case model output (wrfout, read-only) onto a regular height grid for 3D drawing.

Model projection km (make_stills.PM, the WOOF Lambert grid); winds are kept grid-relative (the figure is drawn in the
model projection, so no rotation to earth is wanted; the grid is within 0.2 degrees of true north anyway).
Heights are metres above sea level. Nothing is cached: one frame is read and interpolated in about a second.
"""
from __future__ import annotations

import glob
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from numba import njit, prange

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / "pilot" / "tornado" / "tor23"
Z0, DZ, NZ = 1500.0, 150.0, 97                      # regular levels: 1.5 km to 15.9 km above sea level
ZS = Z0 + DZ * np.arange(NZ)
PATH_START = (35.6339, -105.9786)                   # lat, lon; NWS survey, 7:00 pm MDT
PATH_END = (35.6552, -105.9758)                     # 7:08 pm MDT


def files(dom="d02", run=RUN):
    fs = sorted(glob.glob(str(run / f"full__*wrfout_{dom}_*.nc")))
    ts = [datetime.strptime(f.split(f"wrfout_{dom}_")[1][:19], "%Y-%m-%d_%H_%M_%S") for f in fs]
    return fs, ts


def mdt(t, sec=False):
    m = t - timedelta(hours=6)
    h = m.hour % 12 or 12
    return f"{h}:{m.minute:02d}" + (f":{m.second:02d}" if sec else "") + (" am" if m.hour < 12 else " pm")


@njit(parallel=True, cache=True)
def to_levels(f, z, zs, fill):
    """f, z: (nk, ny, nx) on model levels (z rising); returns (nz, ny, nx) on heights zs; `fill` below ground
    (NaN: hold the lowest model level's value), the top value held above the model top."""
    nk, ny, nx = f.shape
    out = np.empty((zs.size, ny, nx), np.float32)
    for j in prange(ny):
        for i in range(nx):
            k = 0
            for n in range(zs.size):
                zz = zs[n]
                if zz < z[0, j, i]:
                    out[n, j, i] = f[0, j, i] if np.isnan(fill) else fill
                    continue
                while k < nk - 2 and z[k + 1, j, i] < zz:
                    k += 1
                t = (zz - z[k, j, i]) / (z[k + 1, j, i] - z[k, j, i])
                if t > 1.0:
                    t = 1.0
                out[n, j, i] = f[k, j, i] * (1 - t) + f[k + 1, j, i] * t
    return out


def load(path, want=("u", "v", "w", "cloud", "precip", "dbz"), raw=False, wind_fill=0.0):
    """One frame on the regular grid. Fields (nz, ny, nx), row 0 = south.
    u, v, w m/s (below ground: 0, or with wind_fill=nan u and v hold the lowest level's value); liq = QCLOUD, ice = QICE+QSNOW, cloud = liq+ice, precip = QRAIN+QGRAUP in g/kg; dbz = REFL_10CM."""
    import netCDF4 as nc
    d = nc.Dataset(path)
    g = lambda k: np.asarray(d[k][0], np.float32)
    zw = (g("PH") + g("PHB")) / 9.81
    zm = .5 * (zw[:-1] + zw[1:])
    out = {"hgt": g("HGT"), "zm": zm if raw else None}
    if "u" in want:
        U = g("U")
        out["u"] = to_levels(.5 * (U[:, :, :-1] + U[:, :, 1:]), zm, ZS, wind_fill)
    if "v" in want:
        V = g("V")
        out["v"] = to_levels(.5 * (V[:, :-1] + V[:, 1:]), zm, ZS, wind_fill)
    if "w" in want:
        out["w"] = to_levels(g("W"), zw, ZS, 0.0)
    if "cloud" in want:                                   # liquid cloud water, and ice + snow (the anvil), apart
        out["liq"] = to_levels(g("QCLOUD") * 1e3, zm, ZS, 0.0)
        out["ice"] = to_levels((g("QICE") + g("QSNOW")) * 1e3, zm, ZS, 0.0)
        out["cloud"] = out["liq"] + out["ice"]
    if "precip" in want:
        out["precip"] = to_levels((g("QRAIN") + g("QGRAUP")) * 1e3, zm, ZS, 0.0)
    if "dbz" in want:
        out["dbz"] = to_levels(g("REFL_10CM"), zm, ZS, -30.0)
        out["dbz_low"] = g("REFL_10CM")[0]
    if "thetae" in want:                                  # Bolton-free simple form: theta * exp(Lv q / cp T)
        th = g("T") + 300.0
        p = g("P") + g("PB")
        T = th * (p / 1e5) ** .2854
        out["thetae"] = to_levels(th * np.exp(2.5e6 * g("QVAPOR") / (1004.0 * T)), zm, ZS, np.nan)
    for k in ("UP_HELI_MAX", "W_UP_MAX"):
        if k in d.variables:
            out[k] = g(k)
    out["lat"], out["lon"] = g("XLAT"), g("XLONG")
    d.close()
    return out


def vort_z(u, v, dx_m):
    """Vertical vorticity dv/dx - du/dy on the regular grid (centred differences), 1/s."""
    return np.gradient(v, dx_m, axis=2) - np.gradient(u, dx_m, axis=1)
