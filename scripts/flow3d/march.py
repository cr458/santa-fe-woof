"""Numba ray-marcher that adds air (cloud volume, isosurfaces, 3D lines, ground drape and cloud shadow) to the
terrain block drawn by make_obliques.render(). It uses that renderer's camera and per-pixel terrain depth, so the
terrain hides air behind it and the air hides terrain behind it.

Geometry (as in make_obliques): a pixel (u, v) is the ray
    x, y = C + d * (fwd + a * right),   z_exaggerated_km = zc - b * d,   a = (u + .5 - ox) / f,  b = (v + .5 - oy) / f
with d the horizontal depth in km. Volumes are regular grids (nz, ny, nx): x = gx0 + i * gdx (km), y = gy0 + j * gdx,
z = gz0 + k * gdz (m above sea level).
"""
from __future__ import annotations

import numpy as np
from numba import njit, prange


@njit(inline="always")
def tri(vol, fx, fy, fz):
    nz, ny, nx = vol.shape
    if fx < 0.0 or fy < 0.0 or fz < 0.0 or fx > nx - 1.001 or fy > ny - 1.001 or fz > nz - 1.001:
        return 0.0
    i, j, k = int(fx), int(fy), int(fz)
    tx, ty, tz = fx - i, fy - j, fz - k
    c00 = vol[k, j, i] * (1 - tx) + vol[k, j, i + 1] * tx
    c01 = vol[k, j + 1, i] * (1 - tx) + vol[k, j + 1, i + 1] * tx
    c10 = vol[k + 1, j, i] * (1 - tx) + vol[k + 1, j, i + 1] * tx
    c11 = vol[k + 1, j + 1, i] * (1 - tx) + vol[k + 1, j + 1, i + 1] * tx
    return (c00 * (1 - ty) + c01 * ty) * (1 - tz) + (c10 * (1 - ty) + c11 * ty) * tz


@njit(inline="always")
def bil(a, fx, fy):
    ny, nx = a.shape
    if fx < 0.0:
        fx = 0.0
    if fy < 0.0:
        fy = 0.0
    if fx > nx - 1.001:
        fx = nx - 1.001
    if fy > ny - 1.001:
        fy = ny - 1.001
    i, j = int(fx), int(fy)
    tx, ty = fx - i, fy - j
    return (a[j, i] * (1 - tx) + a[j, i + 1] * tx) * (1 - ty) + (a[j + 1, i] * (1 - tx) + a[j + 1, i + 1] * tx) * ty


@njit(parallel=True, fastmath=True, cache=True)
def sun_volume(dens, gdx, gdz, sx, sy, sz, kext, step_km, nstep):
    """Transmittance of sunlight reaching each cell: exp(-kext * integral of dens along the ray to the sun).
    (sx, sy, sz): unit vector toward the sun in true km."""
    nz, ny, nx = dens.shape
    out = np.empty(dens.shape, np.float32)
    ddx, ddy, ddz = sx * step_km / gdx, sy * step_km / gdx, sz * step_km * 1e3 / gdz
    for k in prange(nz):
        for j in range(ny):
            for i in range(nx):
                fx, fy, fz = i + .5 * ddx, j + .5 * ddy, k + .5 * ddz
                tau = 0.0
                for _ in range(nstep):
                    if fz > nz - 1.001 or fx < 0 or fy < 0 or fx > nx - 1.001 or fy > ny - 1.001:
                        break
                    tau += tri(dens, fx, fy, fz)
                    fx += ddx
                    fy += ddy
                    fz += ddz
                out[k, j, i] = np.exp(-kext * tau * step_km)
    return out


@njit(parallel=True, fastmath=True, cache=True)
def ground(img, dpx, C, zc, fwd, right, f, ox, oy, ve, q, gx0, gy0, gz0, gdx, gdz, sunT, drape_rgba, shadow, region,
           haze, d_near, d_far):
    """The terrain image with a field laid on the ground (drape_rgba, premultiplied, on the model grid) and the
    cloud's shadow (sunT sampled just above the ground). Walls of the block are left alone."""
    H, W = dpx.shape
    out = img.copy()
    nz, ny, nx = sunT.shape
    rx0, rx1, ry0, ry1 = region
    for v in prange(H):
        b = (v + .5 - oy) / f
        for u in range(W):
            dterr = dpx[v, u]
            if not np.isfinite(dterr):
                continue
            a = (u + .5 - ox) / f
            ax_, ay_ = fwd[0] + a * right[0], fwd[1] + a * right[1]
            br, bg, bb = img[v, u, 0], img[v, u, 1], img[v, u, 2]
            px, py = C[0] + dterr * ax_, C[1] + dterr * ay_
            tol = .03 + 3.0 * q * dterr
            if not (px > rx0 + tol and px < rx1 - tol and py > ry0 + tol and py < ry1 - tol):
                continue
            fx, fy = (px - gx0) / gdx, (py - gy0) / gdx
            hz = haze * (dterr - d_near) / (d_far - d_near)
            da = bil(drape_rgba[:, :, 3], fx, fy)
            if da > 0.003:
                k_ = da * (1 - hz)
                lr, lg, lb = bil(drape_rgba[:, :, 0], fx, fy) / da, bil(drape_rgba[:, :, 1], fx, fy) / da, \
                    bil(drape_rgba[:, :, 2], fx, fy) / da
                lum = (br + bg + bb) / 2.82                    # terrain shading carried under the colour
                if lum > 1.0:
                    lum = 1.0
                br = br * (1 - k_) + lr * lum * k_
                bg = bg * (1 - k_) + lg * lum * k_
                bb = bb * (1 - k_) + lb * lum * k_
            if shadow > 0:
                zg = (zc - b * dterr) / ve * 1e3 + 60.0
                fz = (zg - gz0) / gdz
                if fz < 0:
                    fz = 0.0
                st = 1.0
                if not (fx < 0 or fy < 0 or fx > nx - 1.001 or fy > ny - 1.001):
                    st = tri(sunT, fx, fy, fz)
                sh = 1 - shadow * (1 - st) * (1 - hz)
                br, bg, bb = br * sh, bg * sh, bb * (sh + (1 - sh) * .12)
            out[v, u, 0], out[v, u, 1], out[v, u, 2] = br, bg, bb
    return out


@njit(parallel=True, fastmath=True, cache=True)
def march(img, dpx, C, zc, fwd, right, f, ox, oy, ve, q,
          gx0, gy0, gz0, gdx, gdz,
          dens, sunT, kext, cap, col_lit, col_shadow,
          iso, iso_level, iso_col, iso_alpha, iso_zmax,
          line_rgb, line_dep, line_a, xray, sun, step_km, occ):
    """Composite the air over the (already draped) terrain image `img` (H, W, 3 float32). Returns the image and
    the transmittance of the air in front of the ground (so another ground can be swapped in: out + T * (g2 - g1)).

    dens      cloud density (g/kg) with its sunlight volume sunT; extinction kext per km per g/kg; the cloud never
              hides more than `cap` of what is behind it (so the inside of the storm stays readable).
    iso       (n, nz, ny, nx) fields, each drawn as a shaded surface at iso_level[n] in iso_col[n] with opacity
              iso_alpha[n], only below iso_zmax[n] metres.
    line_*    one nearest line sample per pixel (colour, depth km, alpha) drawn at its own depth.
    occ       (nz/4, ny/4, nx/4) flags from occupancy(): 0 where a 4-cell block and its neighbours hold nothing.
    """
    H, W = dpx.shape
    out = np.empty_like(img)
    Tout = np.empty((H, W), np.float32)
    nz, ny, nx = dens.shape
    n_iso = iso.shape[0]
    xmax, ymax = gx0 + (nx - 1) * gdx, gy0 + (ny - 1) * gdx
    ztop_m = gz0 + (nz - 1) * gdz
    for v in prange(H):
        b = (v + .5 - oy) / f
        prev = np.zeros(max(n_iso, 1), np.float32)
        for u in range(W):
            a = (u + .5 - ox) / f
            ax_, ay_ = fwd[0] + a * right[0], fwd[1] + a * right[1]
            dterr = dpx[v, u]
            br, bg, bb = img[v, u, 0], img[v, u, 1], img[v, u, 2]
            # ---- ray through the box
            d0, d1 = 0.0, dterr if np.isfinite(dterr) else 1e9
            if abs(ax_) > 1e-9:
                t0, t1 = (gx0 - C[0]) / ax_, (xmax - C[0]) / ax_
                if t0 > t1:
                    t0, t1 = t1, t0
                d0, d1 = max(d0, t0), min(d1, t1)
            if abs(ay_) > 1e-9:
                t0, t1 = (gy0 - C[1]) / ay_, (ymax - C[1]) / ay_
                if t0 > t1:
                    t0, t1 = t1, t0
                d0, d1 = max(d0, t0), min(d1, t1)
            zt, zb = ztop_m / 1e3 * ve, gz0 / 1e3 * ve
            if abs(b) > 1e-9:
                t0, t1 = (zc - zt) / b, (zc - zb) / b
                if t0 > t1:
                    t0, t1 = t1, t0
                d0, d1 = max(d0, t0), min(d1, t1)
            cr = cg = cb = 0.0
            Tc, Ts = 1.0, 1.0                              # transmittance through cloud, through surfaces
            ld, la = line_dep[v, u], line_a[v, u]
            line_done = la <= 0.0
            if d1 > d0:
                ray_len = np.sqrt(ax_ * ax_ + ay_ * ay_ + (b / ve) * (b / ve))
                dd = step_km / ray_len
                h = (u * 73856093) ^ (v * 19349663)
                jit = ((h & 1023) / 1023.0)
                d = d0 + jit * dd
                first = True
                while d < d1:
                    if (not line_done) and d >= ld:
                        T = Tc * Ts
                        wl = Ts * max(Tc, xray) * la
                        e = wl - T * la
                        cr = cr * (1 - e) + line_rgb[v, u, 0] * e + T * la * line_rgb[v, u, 0]
                        cg = cg * (1 - e) + line_rgb[v, u, 1] * e + T * la * line_rgb[v, u, 1]
                        cb = cb * (1 - e) + line_rgb[v, u, 2] * e + T * la * line_rgb[v, u, 2]
                        Ts *= (1 - la)
                        line_done = True
                    x, y = C[0] + d * ax_, C[1] + d * ay_
                    zm = (zc - b * d) / ve * 1e3
                    fx, fy, fz = (x - gx0) / gdx, (y - gy0) / gdx, (zm - gz0) / gdz
                    if fx >= 0.0 and fy >= 0.0 and fz >= 0.0 and occ[int(fz) >> 2, int(fy) >> 2, int(fx) >> 2] == 0:
                        d += 3.0 * dd                      # empty block (and empty neighbours): stride through it
                        first = True
                        continue
                    for n in range(n_iso):
                        val = tri(iso[n], fx, fy, fz) - iso_level[n]
                        if (not first) and zm < iso_zmax[n] and ((prev[n] < 0.0) != (val < 0.0)) and Ts > 0.02:
                            # surface normal from the field gradient (true km), at the crossing
                            t = prev[n] / (prev[n] - val)
                            dh = d - dd * (1 - t)
                            hx, hy = (C[0] + dh * ax_ - gx0) / gdx, (C[1] + dh * ay_ - gy0) / gdx
                            hzc = ((zc - b * dh) / ve * 1e3 - gz0) / gdz
                            gx_ = (tri(iso[n], hx + .5, hy, hzc) - tri(iso[n], hx - .5, hy, hzc)) / gdx
                            gy_ = (tri(iso[n], hx, hy + .5, hzc) - tri(iso[n], hx, hy - .5, hzc)) / gdx
                            gz_ = (tri(iso[n], hx, hy, hzc + .5) - tri(iso[n], hx, hy, hzc - .5)) / (gdz / 1e3)
                            gn = np.sqrt(gx_ * gx_ + gy_ * gy_ + gz_ * gz_) + 1e-12
                            nxn, nyn, nzn = -gx_ / gn, -gy_ / gn, -gz_ / gn      # outward (toward lower values)
                            lam = nxn * sun[0] + nyn * sun[1] + nzn * sun[2]
                            vdot = abs(nxn * ax_ + nyn * ay_ + nzn * (-b / ve)) / ray_len
                            shd = .62 + .30 * max(lam, 0.0) + .10 * max(-lam, 0.0)
                            shd *= .72 + .28 * vdot
                            shd += .10 * max(nzn, 0.0)
                            T = Tc * Ts
                            al = iso_alpha[n]
                            cr += T * al * min(iso_col[n, 0] * shd, 1.0)
                            cg += T * al * min(iso_col[n, 1] * shd, 1.0)
                            cb += T * al * min(iso_col[n, 2] * shd, 1.0)
                            Ts *= (1 - al)
                        prev[n] = val
                    first = False
                    if Tc > 1 - cap:
                        rho = tri(dens, fx, fy, fz)
                        if rho > 1e-4:
                            al = 1 - np.exp(-kext * rho * step_km)
                            if Tc * (1 - al) < 1 - cap:
                                al = 1 - (1 - cap) / Tc
                            st = tri(sunT, fx, fy, fz)
                            T = Tc * Ts
                            cr += T * al * (col_shadow[0] + (col_lit[0] - col_shadow[0]) * st)
                            cg += T * al * (col_shadow[1] + (col_lit[1] - col_shadow[1]) * st)
                            cb += T * al * (col_shadow[2] + (col_lit[2] - col_shadow[2]) * st)
                            Tc *= (1 - al)
                    if Ts < 0.01:
                        break
                    d += dd
            if not line_done and ld <= (dterr if np.isfinite(dterr) else 1e9) + .05 + 2.5 * q * ld:
                T = Tc * Ts
                wl = Ts * max(Tc, xray) * la
                e = wl - T * la
                cr = cr * (1 - e) + line_rgb[v, u, 0] * e + T * la * line_rgb[v, u, 0]
                cg = cg * (1 - e) + line_rgb[v, u, 1] * e + T * la * line_rgb[v, u, 1]
                cb = cb * (1 - e) + line_rgb[v, u, 2] * e + T * la * line_rgb[v, u, 2]
                Ts *= (1 - la)
            T = Tc * Ts
            out[v, u, 0] = cr + T * br
            out[v, u, 1] = cg + T * bg
            out[v, u, 2] = cb + T * bb
            Tout[v, u] = T
    return out, Tout


@njit(cache=True)
def splat_lines(line_rgb, line_dep, line_a, us, vs, deps, rads, cols, alphas, rim):
    """Draw line samples as shaded discs into the nearest-sample buffers. us, vs: pixel centres; rads: px radius;
    cols (n, 3); rim: darkening of the disc edge (gives the lines a round, cased look)."""
    H, W = line_dep.shape
    for n in range(us.size):
        r = rads[n]
        if r <= 0:
            continue
        u0, v0 = us[n], vs[n]
        i0, i1 = int(np.floor(u0 - r)), int(np.ceil(u0 + r))
        j0, j1 = int(np.floor(v0 - r)), int(np.ceil(v0 + r))
        for j in range(max(j0, 0), min(j1 + 1, H)):
            for i in range(max(i0, 0), min(i1 + 1, W)):
                rr = np.sqrt((i + .5 - u0) ** 2 + (j + .5 - v0) ** 2) / r
                if rr > 1.0:
                    continue
                dz = deps[n] - .0005 * (1 - rr * rr)           # the disc centre wins over a neighbour's edge
                if dz < line_dep[j, i]:
                    s = 1.0 - rim * rr ** 3
                    line_dep[j, i] = dz
                    line_rgb[j, i, 0] = cols[n, 0] * s
                    line_rgb[j, i, 1] = cols[n, 1] * s
                    line_rgb[j, i, 2] = cols[n, 2] * s
                    line_a[j, i] = alphas[n]


def occupancy(dens, iso, iso_level):
    """Coarse map of where there is anything to draw: 4 x 4 x 4-cell blocks holding cloud or values at or above a
    surface's level, grown by one block so that stepping fast through empty blocks cannot jump a surface."""
    from scipy.ndimage import maximum_filter
    m = dens > 1e-4
    for n in range(iso.shape[0]):
        m |= iso[n] >= iso_level[n]
    nz, ny, nx = m.shape
    pz, py, px = (-nz) % 4, (-ny) % 4, (-nx) % 4
    m = np.pad(m, ((0, pz + 4), (0, py + 4), (0, px + 4)))
    b = m.reshape(m.shape[0] // 4, 4, m.shape[1] // 4, 4, m.shape[2] // 4, 4).any(axis=(1, 3, 5))
    return maximum_filter(b.astype(np.uint8), size=3)
