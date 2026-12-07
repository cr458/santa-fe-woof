"""Scene set-up shared by the flow3d figures: terrain block (make_obliques, imported unchanged), camera, the base
vector layer (roads, city limit) burnt into the terrain image, and the call into the ray-marcher."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[0] / "nest_stills"))
sys.path.insert(0, str(HERE.parents[0] / "tornado"))
import make_obliques as OB  # noqa: E402
import make_stills as M  # noqa: E402
import flow_data as fd  # noqa: E402
import march as MR  # noqa: E402

from make_stills import INK, INK2, mm, plt  # noqa: E402
from matplotlib.colors import to_rgb  # noqa: E402

ROOT = M.ROOT
OUT = ROOT / "figures" / "flow3d"
G = M.G2
assert G.sy == 1.0 and G.shape == (162, 138)
GX0, GY0, GDX = G.x0, G.y0, G.dx
REGION = (M.X0, M.X1, M.Y0, M.Y1)
SUN_AZ, SUN_ALT = M.SUN_AZ, M.SUN_ALT                       # the hillshade's light, reused for cloud and surfaces
_a, _h = np.radians(SUN_AZ), np.radians(SUN_ALT)
SUN = np.array([np.sin(_a) * np.cos(_h), np.cos(_a) * np.cos(_h), np.sin(_h)])
PATH_XY = np.array([M.xy(fd.PATH_START[1], fd.PATH_START[0]), M.xy(fd.PATH_END[1], fd.PATH_END[0])])

UPDRAFT = "#e08a5a"                                         # house orange (the "increase" side of the diverging ramp)
ROTATION = "#463480"                                        # house categorical violet
CLOUD_LIT = np.array(to_rgb("#f3f5f7"), np.float32)
CLOUD_SHADOW = np.array(to_rgb("#6f7b89"), np.float32)


def pad_top(img, dpx, cam, ztop_m):
    """Grow the canvas upward so the air above the block fits (as xsec_fable.pad_top)."""
    rx0, rx1, ry0, ry1 = cam["region"]
    v = min(OB.to_screen(cam, x, y, ztop_m / 1e3 * cam["ve"])[1][0] for x in (rx0, rx1) for y in (ry0, ry1))
    pad = int(max(0, -v + .012 * cam["Wp"]))
    if pad:
        img = np.vstack([np.ones((pad, img.shape[1], 3), np.float32), img])
        dpx = np.vstack([np.full((pad, dpx.shape[1]), np.inf, np.float32), dpx])
        cam = dict(cam, oy=cam["oy"] + pad, Hp=cam["Hp"] + pad)
    return img, dpx, cam


def base_vectors(img, dpx, cam, extra=None):
    """Roads and the city limit (make_obliques.draw_vectors, depth-tested) drawn into the terrain image itself, so
    cloud in front of them covers them. extra(ax) may add more ground marks."""
    ss = cam["ss"]
    Hp, Wp = img.shape[:2]
    fig = plt.figure(figsize=(Wp / ss / 100, Hp / ss / 100), dpi=100 * ss)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, Wp / ss)
    ax.set_ylim(Hp / ss, 0)
    ax.set_axis_off()
    fig.patch.set_alpha(0)
    OB.draw_vectors(ax, cam, dpx, False)
    if extra:
        extra(ax)
    fig.canvas.draw()
    rgba = np.asarray(fig.canvas.buffer_rgba()).astype(np.float32) / 255
    plt.close(fig)
    assert rgba.shape[:2] == (Hp, Wp), (rgba.shape, Hp, Wp)
    a = rgba[..., 3:]
    return img * (1 - a) + rgba[..., :3] * a


FABRIC_FIXED = M.CACHE / "fabric_wide_30_m_no_building_no.npz"     # written by make_anim / make_wind; read only here


def fabric(terr):
    """make_obliques.fabric() without the OSM ways tagged building=no (about 125 site outlines, e.g. Synergia Ranch,
    that the shared layer draws as buildings). Same fix as make_anim.anim_fabric(); its cache is reused if present."""
    shared = OB.fabric(terr, False)
    streets = [c for c, col, op in shared if op == .26]
    assert len(streets) == 1
    if FABRIC_FIXED.exists():
        b = np.load(FABRIC_FIXED)["buildings"]
    else:
        polys = [g for t, g in OB.osm_layers()["buildings"] if t.get("building") != "no"]
        b = OB.raster(terr, polys=polys, ss=4).astype(np.float32)
    assert b.shape == terr.z.shape
    return [(streets[0], INK, .26), (b, INK, .45)]


def terrain(view, width=2400, ss=2, ztop_m=13500.0, vectors=True):
    terr = OB.wide_terrain()
    rgb = np.broadcast_to(np.array(to_rgb(M.LAND_HI)), (*terr.z.shape, 3))
    img, dpx, cam = OB.render(terr, rgb, view, layers=fabric(terr), ss=ss, width=width)
    img, dpx, cam = pad_top(img, dpx, cam, ztop_m)
    cam["view"] = view
    if vectors:
        img = base_vectors(img, dpx, cam)
    return img.astype(np.float32), dpx, cam


def cam_depth_range(cam):
    rx0, rx1, ry0, ry1 = cam["region"]
    d = [cam["proj"](np.array([x]), np.array([y]), np.array([0.0]))[2][0] for x in (rx0, rx1) for y in (ry0, ry1)]
    return min(d) * .98, max(d) * 1.01


def empty_lines(cam):
    H, W = cam["Hp"], cam["Wp"]
    return (np.zeros((H, W, 3), np.float32), np.full((H, W), np.inf, np.float32), np.zeros((H, W), np.float32))


def add_lines(lines, cam, pts, cols, width_px, alpha=1.0, rim=.45, taper=None, head=None):
    """Splat one 3D polyline. pts (n, 3): x km, y km, z m. cols (n, 3) or one colour. width_px in final (1x) pixels;
    taper: per-point multiplier of the width; head=(length_px, width_px): an arrowhead at the last point."""
    pts = np.asarray(pts, float)
    if len(pts) < 2:
        return
    ss = cam["ss"]
    u, v, dep = OB.to_screen(cam, pts[:, 0], pts[:, 1], pts[:, 2] / 1e3 * cam["ve"])
    cols = np.broadcast_to(np.asarray(cols, float), (len(pts), 3))
    wid = np.broadcast_to(np.asarray(width_px if taper is None else width_px * np.asarray(taper), float), (len(pts),))
    seg = np.hypot(np.diff(u), np.diff(v))
    n = np.maximum(1, np.ceil(seg / .7).astype(int))
    tt = np.concatenate([i + np.arange(k) / k for i, k in enumerate(n)] + [[len(pts) - 1.0]])
    idx = np.arange(len(pts))
    f = lambda a: np.interp(tt, idx, a)
    cc = np.stack([f(cols[:, c]) for c in range(3)], 1)
    al = np.broadcast_to(np.asarray(alpha, float), (len(pts),))
    uu, vv, rad = f(u), f(v), f(wid) * ss / 2
    if head is not None:
        cum = np.concatenate([[0], np.cumsum(np.hypot(np.diff(uu), np.diff(vv)))])
        from_end = (cum[-1] - cum) / ss
        if cum[-1] / ss > 1.5 * head[0]:
            m = from_end < head[0]
            rad[m] = head[1] * ss / 2 * from_end[m] / head[0]
    MR.splat_lines(lines[0], lines[1], lines[2], uu, vv, f(dep).astype(np.float64), rad, cc, f(al), rim)


def air(img, dpx, cam, dens=None, sunT=None, kext=1.0, cap=.9, iso=(), lines=None, xray=.0, drape=None, shadow=.35,
        step_km=.1, lit=CLOUD_LIT, shade=CLOUD_SHADOW, full=False):
    """iso: list of (field, level, colour, alpha[, zmax_m])."""
    nz = fd.NZ
    if dens is None:
        dens = np.zeros((nz, *G.shape), np.float32)
    if sunT is None:
        sunT = np.ones((nz, *G.shape), np.float32)
    if iso:
        isof = np.stack([i[0] for i in iso]).astype(np.float32)
    else:
        isof = np.zeros((0, nz, *G.shape), np.float32)
    lev = np.array([i[1] for i in iso], np.float32)
    col = np.array([to_rgb(i[2]) for i in iso], np.float32).reshape(-1, 3)
    alp = np.array([i[3] for i in iso], np.float32)
    zmx = np.array([i[4] if len(i) > 4 else 1e9 for i in iso], np.float32)
    if lines is None:
        lines = empty_lines(cam)
    if drape is None:
        drape = np.zeros((*G.shape, 4), np.float32)
    base = ground(img, dpx, cam, sunT, drape, shadow)
    out, T = MR.march(base, dpx, cam["C"], cam["zc"], cam["fwd"], cam["right"], cam["f"], cam["ox"], cam["oy"],
                      cam["ve"], cam["q"], GX0, GY0, fd.Z0, GDX, fd.DZ, dens, sunT, kext, cap,
                      lit.astype(np.float32), shade.astype(np.float32), isof, lev, col, alp, zmx,
                      lines[0], lines[1], lines[2], xray, SUN, step_km,
                      MR.occupancy(dens, isof, lev))
    return (out, T, base) if full else out


def ground(img, dpx, cam, sunT, drape, shadow=.3):
    dn, df = cam_depth_range(cam)
    return MR.ground(img, dpx, cam["C"], cam["zc"], cam["fwd"], cam["right"], cam["f"], cam["ox"], cam["oy"],
                     cam["ve"], cam["q"], GX0, GY0, fd.Z0, GDX, fd.DZ, sunT, drape.astype(np.float32), shadow,
                     np.array(cam["region"], float), cam["view"].get("haze", .2), dn, df)


def sun_volume(dens, kext):
    return MR.sun_volume(dens, GDX, fd.DZ, SUN[0], SUN[1], SUN[2], kext, .2, 70)


def drape_rgba(field, cmap, norm, lo, alpha=.8):
    """Premultiplied RGBA on the model grid for a ground field; transparent below lo (soft edge over 3 units)."""
    c = cmap(norm(field))[..., :3]
    a = np.clip((field - lo) / 3.0, 0, 1) * alpha
    return np.dstack([c * a[..., None], a]).astype(np.float32)


def footprint_rgba(mask, colour, fill=.22, edge=.85):
    """Premultiplied RGBA for a ground footprint: a light fill with a firmer rim."""
    from scipy.ndimage import binary_erosion, gaussian_filter
    m = mask.astype(np.float32)
    rim = m - binary_erosion(mask, iterations=1).astype(np.float32)
    a = np.clip(gaussian_filter(m, .6) * fill + gaussian_filter(rim, .5) * edge, 0, 1)
    return np.dstack([np.array(to_rgb(colour), np.float32)[None, None, :] * a[..., None], a]).astype(np.float32)


def over(top, bottom):
    """Premultiplied 'top over bottom'."""
    return top + bottom * (1 - top[..., 3:])
