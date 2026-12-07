"""Survey of the run: per frame, the strongest updraft, helicity, reflectivity, rotation and storm position.
Writes figures/flow3d/survey.json (numbers quoted in the README are from here)."""
import json, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "nest_stills"))
import flow_data as fd
import make_stills as M
from pyproj import Geod
GEOD = Geod(ellps="WGS84")
fs, ts = fd.files()
G = M.G2
xs = G.x0 + G.dx * np.arange(G.shape[1]); ys = G.y0 + G.sy * G.dx * np.arange(G.shape[0])
px, py = M.xy(fd.PATH_START[1], fd.PATH_START[0]); qx, qy = M.xy(fd.PATH_END[1], fd.PATH_END[0])
print("grid", G.x0, G.y0, G.sy, G.shape, "path", px, py, qx, qy)
rows = []
for f, t in zip(fs, ts):
    d = fd.load(f)
    assert d["lat"].shape == G.shape
    if not rows:
        x, y = M.PM(d["lon"], d["lat"]); x, y = x / 1e3, y / 1e3
        XX, YY = np.meshgrid(xs, ys)
        err = max(np.abs(x - XX).max(), np.abs(y - YY).max()) * 1e3
        print("grid fit error m", err); assert err < 5
    w = d["w"]; k, j, i = np.unravel_index(np.argmax(w), w.shape)
    uh = d["UP_HELI_MAX"]; ju, iu = np.unravel_index(np.argmax(uh), uh.shape)
    az, _, dist = GEOD.inv(fd.PATH_START[1], fd.PATH_START[0], float(d["lon"][ju, iu]), float(d["lat"][ju, iu]))
    vz = fd.vort_z(d["u"], d["v"], G.dx * 1e3)
    agl = fd.ZS[:, None, None] - d["hgt"][None]
    low = (agl > 300) & (agl < 1500)
    vl = np.where(low, vz, 0); kv, jv, iv = np.unravel_index(np.argmax(vl), vl.shape)
    cl = d["cloud"] > .05
    top = fd.ZS[np.where(cl.any(axis=(1, 2)))[0].max()] if cl.any() else 0
    m10 = w > 10
    cx = float((XX[None] * m10).sum() / max(m10.sum(), 1)); cy = float((YY[None] * m10).sum() / max(m10.sum(), 1))
    r = dict(t=fd.mdt(t), wmax=float(w.max()), w_z=float(fd.ZS[k]), w_xy=[float(xs[i]), float(ys[j])],
             uh=float(uh.max()), uh_xy=[float(xs[iu]), float(ys[ju])], uh_km=dist / 1e3, uh_az=az % 360,
             dbz=float(d["dbz"].max()), dbz_near_uh=float(d["dbz"][:, max(ju-9,0):ju+10, max(iu-9,0):iu+10].max()),
             vort_low=float(vl.max()), vort_xy=[float(xs[iv]), float(ys[jv])], vort_z=float(fd.ZS[kv]),
             cloud_top=float(top), n_w10=int(m10.sum()), w10_xy=[cx, cy],
             wupmax=float(d["W_UP_MAX"].max()) if "W_UP_MAX" in d else None)
    rows.append(r)
    print(r["t"], f"w {r['wmax']:.1f} @{r['w_z']/1e3:.1f}km ({r['w_xy'][0]:.1f},{r['w_xy'][1]:.1f})  uh {r['uh']:.0f} {r['uh_km']:.1f}km az{r['uh_az']:.0f}  dbz {r['dbz']:.0f}/{r['dbz_near_uh']:.0f}  vort {r['vort_low']:.4f} ({r['vort_xy'][0]:.1f},{r['vort_xy'][1]:.1f})  top {top/1e3:.1f}  nw10 {r['n_w10']} ({cx:.1f},{cy:.1f})", flush=True)
out = ROOT = Path(__file__).resolve().parents[2] / "figures" / "flow3d" / "survey.json"
out.write_text(json.dumps(dict(path_xy=[[px, py], [qx, qy]], frames=rows), indent=1))
