"""Tool test: does PyVista/VTK render offscreen here (no X, no sudo)? Timed sphere + volume."""
import time, sys
import numpy as np
t0 = time.time()
import pyvista as pv
pv.OFF_SCREEN = True
out = sys.argv[1]
p = pv.Plotter(off_screen=True, window_size=(1600, 1000))
g = pv.ImageData(dimensions=(80, 80, 60))
x, y, z = np.meshgrid(*(np.linspace(-1, 1, n) for n in (80, 80, 60)), indexing="ij")
g["v"] = np.exp(-4 * (x**2 + y**2 + z**2)).ravel(order="F")
p.add_mesh(g.contour([0.5]), color="#e08a5a", smooth_shading=True)
p.add_volume(g, scalars="v", cmap="Greys", opacity="linear")
p.enable_depth_peeling()
p.show(screenshot=out)
print("ok", time.time() - t0, p.ren_win.ReportCapabilities()[:400] if hasattr(p, "ren_win") and p.ren_win else "")
