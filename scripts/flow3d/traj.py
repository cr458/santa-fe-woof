"""Air paths through the model wind: RK4 on the regular grid, with the wind interpolated in time between the 5-minute
frames along the storm's motion (advection correction: each frame is shifted with the storm to the wanted time before
the two are blended, so a moving updraft is not smeared into two half-strength copies).

Positions: x, y in model-projection km, z in metres above sea level. A path ends when it leaves the 333 m grid.
"""
from __future__ import annotations

import numpy as np
from numba import njit, prange

from march import tri, bil


@njit(inline="always")
def wind(U, V, W, times, cx, cy, gx0, gy0, gz0, gdx, gdz, x, y, z, t, rel):
    nt = U.shape[0]
    fz = (z - gz0) / gdz
    if fz < 0.0:
        fz = 0.0
    if nt == 1:
        fx, fy = (x - gx0) / gdx, (y - gy0) / gdx
        u, v, w = tri(U[0], fx, fy, fz), tri(V[0], fx, fy, fz), tri(W[0], fx, fy, fz)
    else:
        dT = times[1] - times[0]
        a = int((t - times[0]) / dT)
        if a < 0:
            a = 0
        if a > nt - 2:
            a = nt - 2
        s = (t - times[a]) / dT
        xa, ya = x - cx * (t - times[a]), y - cy * (t - times[a])            # where this air column was at frame a
        xb, yb = x + cx * (times[a + 1] - t), y + cy * (times[a + 1] - t)
        fxa, fya, fxb, fyb = (xa - gx0) / gdx, (ya - gy0) / gdx, (xb - gx0) / gdx, (yb - gy0) / gdx
        nx, ny = U.shape[3], U.shape[2]
        if fxa < 0 or fya < 0 or fxa > nx - 1.001 or fya > ny - 1.001:      # shifted point off the grid: other frame
            s = 1.0
        if fxb < 0 or fyb < 0 or fxb > nx - 1.001 or fyb > ny - 1.001:
            if s == 1.0:
                fxa, fya, fxb, fyb = (x - gx0) / gdx, (y - gy0) / gdx, (x - gx0) / gdx, (y - gy0) / gdx
                s = (t - times[a]) / dT
            else:
                s = 0.0
        u = (1 - s) * tri(U[a], fxa, fya, fz) + s * tri(U[a + 1], fxb, fyb, fz)
        v = (1 - s) * tri(V[a], fxa, fya, fz) + s * tri(V[a + 1], fxb, fyb, fz)
        w = (1 - s) * tri(W[a], fxa, fya, fz) + s * tri(W[a + 1], fxb, fyb, fz)
    if rel:
        u -= cx * 1e3
        v -= cy * 1e3
    return u, v, w


@njit(parallel=True, cache=True)
def advect(U, V, W, times, hgt, cx, cy, gx0, gy0, gz0, gdx, gdz, p0, t0, dt, nstep, rel):
    """p0 (n, 3) start points, t0 (n,) start times (s); dt may be negative (backward). cx, cy: storm motion km/s.
    Returns paths (n, nstep + 1, 3), NaN after a path leaves the grid, and w (m/s) along them."""
    n = p0.shape[0]
    nz, ny, nx = U.shape[1:]
    out = np.full((n, nstep + 1, 3), np.nan, np.float32)
    wout = np.full((n, nstep + 1), np.nan, np.float32)
    xmax, ymax, zmax = gx0 + (nx - 1.01) * gdx, gy0 + (ny - 1.01) * gdx, gz0 + (nz - 1.01) * gdz
    for m in prange(n):
        x, y, z, t = p0[m, 0], p0[m, 1], p0[m, 2], t0[m]
        for k in range(nstep + 1):
            if not (x > gx0 and x < xmax and y > gy0 and y < ymax and z < zmax):
                break
            if (t < times[0] - 1.0 or t > times[-1] + 1.0) and U.shape[0] > 1:
                break
            zg = bil(hgt, (x - gx0) / gdx, (y - gy0) / gdx) + 15.0
            if z < zg:
                z = zg
            u1, v1, w1 = wind(U, V, W, times, cx, cy, gx0, gy0, gz0, gdx, gdz, x, y, z, t, rel)
            out[m, k, 0], out[m, k, 1], out[m, k, 2] = x, y, z
            wout[m, k] = w1
            if k == nstep:
                break
            h = dt
            u2, v2, w2 = wind(U, V, W, times, cx, cy, gx0, gy0, gz0, gdx, gdz, x + .5e-3 * h * u1, y + .5e-3 * h * v1,
                              z + .5 * h * w1, t + .5 * h, rel)
            u3, v3, w3 = wind(U, V, W, times, cx, cy, gx0, gy0, gz0, gdx, gdz, x + .5e-3 * h * u2, y + .5e-3 * h * v2,
                              z + .5 * h * w2, t + .5 * h, rel)
            u4, v4, w4 = wind(U, V, W, times, cx, cy, gx0, gy0, gz0, gdx, gdz, x + 1e-3 * h * u3, y + 1e-3 * h * v3,
                              z + h * w3, t + h, rel)
            x += 1e-3 * h * (u1 + 2 * u2 + 2 * u3 + u4) / 6
            y += 1e-3 * h * (v1 + 2 * v2 + 2 * v3 + v4) / 6
            z += h * (w1 + 2 * w2 + 2 * w3 + w4) / 6
            t += h
    return out, wout


def storm_motion(fields, dx_km, dt_s, max_km=6.0):
    """Mean displacement between successive 2D fields (e.g. column-maximum reflectivity) by cross-correlation, with a
    parabolic sub-cell peak. Returns (cx, cy) km/s per pair."""
    from scipy.signal import fftconvolve
    out = []
    m = int(max_km / dx_km)
    for a, b in zip(fields[:-1], fields[1:]):
        a0, b0 = a - a.mean(), b - b.mean()
        cc = fftconvolve(b0, a0[::-1, ::-1], mode="full")
        cy0, cx0 = a.shape[0] - 1, a.shape[1] - 1
        win = cc[cy0 - m:cy0 + m + 1, cx0 - m:cx0 + m + 1]
        j, i = np.unravel_index(np.argmax(win), win.shape)

        def sub(l, c, r):
            den = l - 2 * c + r
            return 0.0 if den == 0 else .5 * (l - r) / den
        dj = sub(win[j - 1, i], win[j, i], win[j + 1, i]) if 0 < j < 2 * m else 0.0
        di = sub(win[j, i - 1], win[j, i], win[j, i + 1]) if 0 < i < 2 * m else 0.0
        out.append(((i + di - m) * dx_km / dt_s, (j + dj - m) * dx_km / dt_s))
    return np.array(out)
