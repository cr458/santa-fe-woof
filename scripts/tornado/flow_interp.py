#!/usr/bin/env python3
"""Motion-compensated time interpolation of reflectivity fields for the smooth animation (not cross-fades).

    /home/christopherren/santa_fe_woof/.venv_flow/bin/python -I scripts/tornado/flow_interp.py <in.npz> <out.npy> \
        <t0_epoch> <t1_epoch> <step_s> <winsize_px> [<field_key>]

For each pair of consecutive real outputs A (time ta) and B (time tb) the dense optical flow is computed both ways
with OpenCV's Farneback method on the dBZ field mapped to 8 bits (0 below 10 dBZ, 255 at 65 dBZ), then smoothed
(Gaussian, sigma = winsize / 4 px) so storms move as wholes. For an output time t with w = (t - ta) / (tb - ta):

    I_t(x) = (1 - w) * A(x - w * F_AB(x)) + w * B(x - (1 - w) * F_BA(x))

i.e. both neighbours are warped along the flow to time t and blended by time weight; at w = 0 or 1 the real field is
returned unchanged. Warps are bilinear; outside the grid the value is -10 dBZ (no echo). This is the standard
nowcasting extrapolation idea (advect the field by its optical-flow motion) used for interpolation between frames.
Writes float16 (n_out, ny, nx) to out.npy and the output times to out.npy with "_time" appended to the stem.
"""
import sys

import cv2
import numpy as np


def to8(a):
    return (np.clip((a - 10.0) / 55.0, 0, 1) * 255).astype(np.uint8)


def flow(a, b, win):
    f = cv2.calcOpticalFlowFarneback(to8(a), to8(b), None, 0.5, 5, win, 5, 7, 1.5, 0)
    s = max(win / 4.0, 1.0)
    return cv2.GaussianBlur(f, (0, 0), s)


def warp(a, fx, fy):
    ny, nx = a.shape
    gx, gy = np.meshgrid(np.arange(nx, dtype=np.float32), np.arange(ny, dtype=np.float32))
    return cv2.remap(a.astype(np.float32), (gx - fx).astype(np.float32), (gy - fy).astype(np.float32), interpolation=cv2.INTER_LINEAR,
                     borderMode=cv2.BORDER_CONSTANT, borderValue=-10.0)


def main(src, out, t0, t1, step, win, key="refc"):
    win = int(win)
    z = np.load(src)
    T = z["time"].astype(float)
    F = np.where(np.isfinite(z[key]), z[key], -10.0).astype(np.float32)
    F = np.maximum(F, -10.0)
    times = np.arange(float(t0), float(t1) + 0.5, float(step))
    assert T[0] <= times[0] + 1 and T[-1] >= times[-1] - 1, (T[0], T[-1], times[0], times[-1])
    res = np.empty((len(times),) + F.shape[1:], np.float16)
    cache = {}
    for n, t in enumerate(times):
        i = int(np.searchsorted(T, t, side="right") - 1)
        i = min(max(i, 0), len(T) - 2)
        ta, tb = T[i], T[i + 1]
        w = (t - ta) / (tb - ta)
        if w <= 1e-6:
            res[n] = F[i]
            continue
        if w >= 1 - 1e-6:
            res[n] = F[i + 1]
            continue
        if i not in cache:
            cache.clear()
            cache[i] = (flow(F[i], F[i + 1], win), flow(F[i + 1], F[i], win))
        fab, fba = cache[i]
        a = warp(F[i], w * fab[..., 0], w * fab[..., 1])
        b = warp(F[i + 1], (1 - w) * fba[..., 0], (1 - w) * fba[..., 1])
        res[n] = (1 - w) * a + w * b
    np.save(out, res)
    np.save(out.replace(".npy", "_time.npy"), times)
    sp = np.median(np.hypot(*np.moveaxis(flow(F[len(T) // 2], F[len(T) // 2 + 1], win), -1, 0)))
    print(f"{src.split('/')[-1]}:{key} -> {out.split('/')[-1]}: {len(times)} frames from {len(T)} real outputs, "
          f"median flow magnitude at mid-run {sp:.2f} px per output step", flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:])
