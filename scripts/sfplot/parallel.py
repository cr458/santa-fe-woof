"""Safe multiprocessing helpers for batch figure sets and animation frame rendering.

Resets Agg + bundled Inter font state per worker process and pins BLAS/OpenMP threads
to 1 inside workers so parallel renders scale cleanly without thread oversubscription.
"""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import shutil
import subprocess
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Callable, Iterable, Sequence

from .style import BASE, configure


def _worker_init(base_pt: float, mpl_config_dir: str | None) -> None:
    os.environ["OMP_NUM_THREADS"] = "1"
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    os.environ["MKL_NUM_THREADS"] = "1"
    os.environ["NUMEXPR_NUM_THREADS"] = "1"
    if mpl_config_dir:
        os.environ["MPLCONFIGDIR"] = mpl_config_dir
    import matplotlib

    matplotlib.use("Agg", force=True)
    configure(base=base_pt, force=True)


def render_batch(
    items: Sequence,
    worker_fn: Callable,
    *,
    max_workers: int | None = None,
    base_pt: float = BASE,
    start_method: str = "spawn",
    ordered: bool = True,
    progress_every: int = 0,
) -> list:
    """Execute ``worker_fn(item)`` safely across worker processes.

    ``worker_fn`` must be picklable (top-level function) when ``max_workers > 1``.
    Automatically drops to single-process execution for 0/1 items or ``max_workers == 1``.
    Default ``max_workers`` caps at ``min(cpu_count, 12, len(items))`` to stay memory-safe
    even on high-core hosts (e.g. 56 cores).
    """
    items = list(items)
    n = len(items)
    if n == 0:
        return []
    ncpu = os.cpu_count() or 1
    nw = min(ncpu, 12, n) if max_workers is None else max(1, min(int(max_workers), ncpu, n))
    if nw == 1:
        configure(base=base_pt)
        return [worker_fn(it) for it in items]

    ctx = mp.get_context(start_method)
    mpl_dir = os.environ.get("MPLCONFIGDIR")
    results: list = [None] * n
    done = 0
    with ProcessPoolExecutor(
        max_workers=nw,
        mp_context=ctx,
        initializer=_worker_init,
        initargs=(base_pt, mpl_dir),
    ) as ex:
        fut_to_idx = {ex.submit(worker_fn, it): idx for idx, it in enumerate(items)}
        for fut in as_completed(fut_to_idx):
            idx = fut_to_idx[fut]
            results[idx] = fut.result()
            done += 1
            if progress_every and (done % progress_every == 0 or done == n):
                print(f"[sfplot.parallel] {done}/{n} complete", flush=True)
    return results if ordered else [r for r in results if r is not None]


def find_ffmpeg() -> str:
    """Locate ``ffmpeg`` binary on PATH or in ``sw_rain_2026/.venv_video``."""
    on_path = shutil.which("ffmpeg")
    if on_path:
        return on_path
    py = Path("/home/christopherren/sw_rain_2026/.venv_video/bin/python")
    if py.is_file():
        return subprocess.run(
            [str(py), "-c", "import imageio_ffmpeg as i; print(i.get_ffmpeg_exe())"],
            check=True, capture_output=True, text=True,
        ).stdout.strip()
    raise FileNotFoundError("ffmpeg not found on PATH or in sw_rain_2026/.venv_video")


def encode_mp4(
    frame_dir: Path | str,
    out_mp4: Path | str,
    *,
    pattern: str = "%05d.png",
    fps: int = 30,
    crf: int = 18,
    preset: str = "medium",
    poster_idx: int | None = None,
) -> dict:
    """Encode numbered PNG frames to H.264 MP4 (``yuv420p``, ``+faststart``)."""
    fdir = Path(frame_dir)
    out = Path(out_mp4)
    out.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            find_ffmpeg(), "-y", "-loglevel", "error",
            "-framerate", str(fps), "-i", str(fdir / pattern),
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", str(crf),
            "-preset", preset, "-movflags", "+faststart", str(out),
        ],
        check=True,
    )
    frames = sorted(fdir.glob("*.png"))
    poster_path = None
    if poster_idx is not None and frames:
        poster_path = out.with_name(f"{out.stem}_poster.png")
        shutil.copy(frames[poster_idx], poster_path)
    info = {
        "file": str(out),
        "frames": len(frames),
        "fps": fps,
        "seconds": round(len(frames) / max(fps, 1), 1),
        "mb": round(out.stat().st_size / 1e6, 2),
        "poster": str(poster_path) if poster_path else None,
    }
    out.with_name(f"{out.stem}_info.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    return info
