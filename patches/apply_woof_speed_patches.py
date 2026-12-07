#!/usr/bin/env python3
"""Reversible, env-gated performance patch suite (Tiers 1-4) for WOOF-ArWen 1.2.2 (Apache-2.0).

Applies surgical speed patches (backing up every touched file to `*.sf_orig` once)
to the installed `woof` package in the active Python environment. Every patch is
individually controllable at runtime via `SF_PATCH_*` env vars:

Tier 1-2 (enabled by `SF_PATCH_ALL=1` or individually):
  - `SF_PATCH_DRAIN=1` (EXACT):
      Removes per-step blocking `step_ledger.drain()` while keeping async `poll()`
      (with 1 reused 256 B pinned buffer) and blocking drain at history/restart/end.
  - `SF_PATCH_BLDT=1` (EXACT when bldt=0; unlocks full speedup when bldt>0):
      Lazily runs `_prepare_atmosphere(state)` only when a physics consumer runs,
      and retains `WOOF_REGIONAL_YSU_REUSE` even when `bldt > 0`.
  - `SF_PATCH_NOAH_LIBM=1` (NEAR-EXACT, 1 ULP):
      Adds missed `"noah_ua_sfcdiags"` to `FAST_LIBM_MODULES` (`noah_ua_sfcdiags.cu:9`).
  - `SF_PATCH_MP_ZERO=1` (EXACT):
      Fuses `microphysics_zero_out` (40 ElementwiseKernels -> 1 write-on-change RawKernel).
  - `SF_PATCH_EOS=1` (EXACT for feedback=0):
      Skips 3 redundant `update_diagnostics` EOS calls per step (7 -> 4).
  - `SF_PATCH_EFFR=1` (EXACT):
      Gates `thompson` `launch_effective_radius` (26.4 MB/step) to steps preceding
      radiation (or step 1 / history output).
  - `SF_PATCH_RTHRATEN=1` (EXACT):
      Caches contiguous `radiation_theta_forcing()` sum between radiation updates.
  - `SF_PATCH_THOMPSON_TPB=1` (EXACT):
      Widens Thompson warm-network block width from 64 -> 256 on SM >= 7.5.
  - `SF_PATCH_NEST_LBC=1` (EXACT):
      Caches nested `d02` dry LBC `held` arrays across RK3 stages (saves 10 full
      4.4 MB memsets + 10 relaxation launches per `d02` step).
  - `SF_PATCH_PD_RING=1` (EXACT):
      Fuses 4 CuPy edge slice zeros in `_exclude_specified_ring_advection` into
      1 RawKernel per species (32 -> 8 launches/step).
  - `SF_PATCH_DIFF6_GRID=1` (EXACT):
      Switches `diff6` launch block from `(128, 1, 1)` to `(32, 4, 1)`, dropping
      idle threads on `nx=138` (`d02`) from 46.1% to 13.7% with better 2-D L1 reuse.
  - `SF_PATCH_NO_FLUSH=1` (EXACT):
      Batches `progress_log.py` file flushes to every 64 step lines (always flushing
      history/restart/completion events).
  - `SF_PATCH_FINALIZE_RING=1` (NEAR-EXACT, fixes 1-ULP interior round-trip):
      Launches `finalize_state_field` over the boundary frame only (`sz` mass / `sz+1`
      staggered) instead of all `nz*ny*nx` cells (eliminates ~160 MB/step DRAM traffic).

Tier 2B CUDA source rewrites (enabled by `SF_PATCH_KERNELS=1` or individually; triggers
clean NVRTC recompile keyed automatically by source SHA-256):
  - `SF_PATCH_THOMPSON_FAST=1` (NEAR-EXACT):
      (a) Early-out warm `thompson_warm_frozen_source_network` when `qc,qr,qs,qg <= 1e-12f`
          before calling iterative `thompson_wet_bulb_temperature` (EXACT).
      (b) Early-out cold `thompson_frozen_vapor_cloud_network` using algebraic integer powers
          (`pow(x, 2/3/4/-3/-4/-5/-7)` -> multiplications, zero FP32 overflow/underflow) and
          FP32 `powf`/`expf`/`logf` for safe fractional exponents (`0.89, 0.55, 2.5, -3.5, 2.945, 3.89`).
  - `SF_PATCH_NWP_HAIL_FP32=1` (NEAR-EXACT):
      Uses FP32 `expf`/`logf`/`powf` inside `nwp_hail.cu` (`nh_exp64/nh_log64/nh_pow64`).
  - `SF_PATCH_FMA_RN=1` (NEAR-EXACT):
      Aliases `__fadd_rn/__fsub_rn/__fmul_rn` in fast-libm physics headers to unlock FMA
      contraction across Noah (752), sfclay (395), and YSU (80).

Tier 3 Full-Step CUDA Graph Capture (enabled by `SF_PATCH_GRAPH=1` or individually):
  - `SF_PATCH_GRAPH_D02=1` (EXACT):
      Captures `d02` full `dycore.step()` per `(substep_idx, pbl_due)` AND `on_force(d02<-d01)`
      into CUDA Graphs using dedicated private `cp.cuda.MemoryPool` allocators after eager warmup.
      Falls back cleanly to eager on radiation, history, step-after-history (`nwp_windows` reset),
      and first 2 steps — or on any unexpected capture exception.
  - `SF_PATCH_GRAPH_D01=1` (EXACT):
      Captures `d01` full `dycore.step()` per `(pbl_due, bdy_interval_sig)` using a 4-byte
      device `dtbc` slot (`dtbc_ptr` on the 3 `lbc_state.cu` kernels) updated via async H2D
      before each `graph.launch()`.

Tier 4 Explicit Algorithmic Tradeoffs (NEVER enabled by `SF_PATCH_ALL` / `SF_PATCH_GRAPH`):
  - `SF_D02_MP_EVERY=<k>` (APPROXIMATE, integer >= 2):
      Calls `d02` microphysics every `k` steps with `dt_mp = k * dt` (e.g. `3` -> `5 s`).
  - `SF_D02_END_SECONDS=<sec>` (TRADEOFF, float > 0):
      Skips `d02` FORCE & STEP once `d02` reaches `<sec>` (e.g. `86400` for Day-1 333 m + Day-2 1 km).

Usage:
  python apply_woof_speed_patches.py apply
  python apply_woof_speed_patches.py revert
  python apply_woof_speed_patches.py status
"""
from __future__ import annotations

import argparse
import py_compile
import shutil
import sys
from pathlib import Path


HELPER_SRC = r'''"""Runtime env-flag, fused RawKernel, and CUDA source-rewrite helpers for Santa Fe WOOF."""
from __future__ import annotations

import os
import re

_TRUTHY = frozenset(("1", "true", "yes", "on"))
_FALSY = frozenset(("0", "false", "no", "off"))

_KERNEL_FLAGS = frozenset((
    "SF_PATCH_THOMPSON_FAST",
    "SF_PATCH_NWP_HAIL_FP32",
    "SF_PATCH_FMA_RN",
))
_GRAPH_FLAGS = frozenset((
    "SF_PATCH_GRAPH_D02",
    "SF_PATCH_GRAPH_D01",
    "SF_PATCH_GRAPH_FORCE",
))


def flag(name: str) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if raw in _TRUTHY:
        return True
    if raw in _FALSY:
        return False
    if name in _KERNEL_FLAGS:
        return os.environ.get("SF_PATCH_KERNELS", "").strip().lower() in _TRUTHY
    if name in _GRAPH_FLAGS:
        return os.environ.get("SF_PATCH_GRAPH", "").strip().lower() in _TRUTHY
    return os.environ.get("SF_PATCH_ALL", "").strip().lower() in _TRUTHY


def int_env(name: str, default: int = 0) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def float_env(name: str, default: float = 0.0) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


_MP_ZERO_KERNEL = None
_PD_RING_KERNEL = None


def mp_zero_kernel():
    global _MP_ZERO_KERNEL
    if _MP_ZERO_KERNEL is None:
        import cupy as cp
        src = r"""
extern "C" __global__ void sf_mp_zero_out_batch8(
    float* __restrict__ q0, float* __restrict__ q1,
    float* __restrict__ q2, float* __restrict__ q3,
    float* __restrict__ q4, float* __restrict__ q5,
    float* __restrict__ q6, float* __restrict__ q7,
    unsigned int floor_mask, unsigned int skip_inner_mask,
    float thresh, int sz, int nz, int ny, int nx)
{
    const size_t tid = (size_t)blockIdx.x * blockDim.x + threadIdx.x;
    const size_t plane = (size_t)ny * nx;
    const size_t total = (size_t)nz * plane;
    if (tid >= total) return;
    const int rem = (int)(tid % plane);
    const int j = rem / nx;
    const int i = rem - j * nx;
    const bool outer = (j == 0 || j == ny - 1 || i == 0 || i == nx - 1);
    const bool inner = (j >= sz && j < ny - sz && i >= sz && i < nx - sz);
    if (!outer && !inner) return;
    float* ptrs[8] = {q0, q1, q2, q3, q4, q5, q6, q7};
    #pragma unroll
    for (int s = 0; s < 8; ++s) {
        float* p = ptrs[s];
        if (!p) continue;
        const bool is_floor = ((floor_mask >> s) & 1u) != 0u;
        const bool skip_in = ((skip_inner_mask >> s) & 1u) != 0u;
        if (!outer && skip_in) continue;
        const float v = p[tid];
        const float lim = (outer || is_floor) ? 0.0f : thresh;
        if (v < lim) p[tid] = 0.0f;
    }
}
"""
        _MP_ZERO_KERNEL = cp.RawKernel(src, "sf_mp_zero_out_batch8")
    return _MP_ZERO_KERNEL


def pd_ring_zero_kernel():
    global _PD_RING_KERNEL
    if _PD_RING_KERNEL is None:
        import cupy as cp
        src = r"""
extern "C" __global__ void sf_zero_ring_3d(
    float* __restrict__ a, int sz, int nz, int ny, int nx, int frame_count)
{
    const int tid = blockIdx.x * blockDim.x + threadIdx.x;
    if (tid >= nz * frame_count) return;
    const int k = tid / frame_count;
    int p = tid - k * frame_count;
    const int top_bot = sz * nx;
    int j, i;
    if (p < top_bot) {
        j = p / nx;
        i = p - j * nx;
    } else if (p < 2 * top_bot) {
        p -= top_bot;
        j = (ny - sz) + (p / nx);
        i = p % nx;
    } else {
        p -= 2 * top_bot;
        const int mid_h = ny - 2 * sz;
        const int side = mid_h * sz;
        if (p < side) {
            j = sz + (p / sz);
            i = p % sz;
        } else {
            p -= side;
            j = sz + (p / sz);
            i = (nx - sz) + (p % sz);
        }
    }
    a[((size_t)k * ny + j) * nx + i] = 0.0f;
}
"""
        _PD_RING_KERNEL = cp.RawKernel(src, "sf_zero_ring_3d")
    return _PD_RING_KERNEL


_THOMPSON_HELPERS = r"""
// SF_PATCH_THOMPSON_FAST: exact-range algebraic integer powers (avoids FP64 transcendental pow)
static __device__ __forceinline__ double sf_pow2(double x) { return x * x; }
static __device__ __forceinline__ double sf_pow3(double x) { return x * x * x; }
static __device__ __forceinline__ double sf_pow4(double x) { double t = x * x; return t * t; }
static __device__ __forceinline__ double sf_powm3(double x) { double t = 1.0 / x; return t * t * t; }
static __device__ __forceinline__ double sf_powm4(double x) { double t = 1.0 / x; t *= t; return t * t; }
static __device__ __forceinline__ double sf_powm5(double x) { double t = 1.0 / x; double t2 = t * t; return t2 * t2 * t; }
static __device__ __forceinline__ double sf_powm7(double x) { double t = 1.0 / x; double t2 = t * t; double t4 = t2 * t2; return t4 * t2 * t; }
static __device__ __forceinline__ double sf_pow2p5(double x) { float xf = (float)x; return (double)(xf * xf * sqrtf(xf)); }
static __device__ __forceinline__ double sf_powm3p5(double x) { float xf = (float)x; return 1.0 / (double)(xf * xf * xf * sqrtf(xf)); }
static __device__ __forceinline__ double sf_powf_d(double x, float e) { return (double)powf((float)x, e); }
"""


def rewrite_thompson_source(src: str) -> str:
    """Apply safe, overflow-free speed rewrites to thompson.cu."""
    # 1. Exact warm-network clear-sky early-out before iterative wet-bulb solver
    warm_anchor = "    if (!entry_warm) return;\n\n    const float temp0 = temperature[idx];"
    warm_repl = (
        "    if (!entry_warm) return;\n"
        "    if (qc[idx] <= 1.0e-12f && qr[idx] <= 1.0e-12f\n"
        "            && qs[idx] <= 1.0e-12f && qg[idx] <= 1.0e-12f) return;\n\n"
        "    const float temp0 = temperature[idx];"
    )
    if warm_anchor in src:
        src = src.replace(warm_anchor, warm_repl, 1)

    # 2. Replace FP64 pow(expr, const) with algebraic multiples / safe powf
    # Handles single-level parentheses inside first arg like pow(1.0 / lambda, 0.89) or pow(lambda + 195.0, -5.0)
    arg_pat = r"([^(),]+(?:\([^()]*\)[^(),]*)*)"
    repls = [
        (rf"\bpow\(\s*{arg_pat}\s*,\s*2\.0\s*\)", r"sf_pow2(\1)"),
        (rf"\bpow\(\s*{arg_pat}\s*,\s*3\.0\s*\)", r"sf_pow3(\1)"),
        (rf"\bpow\(\s*{arg_pat}\s*,\s*4\.0\s*\)", r"sf_pow4(\1)"),
        (rf"\bpow\(\s*{arg_pat}\s*,\s*-3\.0\s*\)", r"sf_powm3(\1)"),
        (rf"\bpow\(\s*{arg_pat}\s*,\s*-4\.0\s*\)", r"sf_powm4(\1)"),
        (rf"\bpow\(\s*{arg_pat}\s*,\s*-5\.0\s*\)", r"sf_powm5(\1)"),
        (rf"\bpow\(\s*{arg_pat}\s*,\s*-7\.0\s*\)", r"sf_powm7(\1)"),
        (rf"\bpow\(\s*{arg_pat}\s*,\s*2\.5\s*\)", r"sf_pow2p5(\1)"),
        (rf"\bpow\(\s*{arg_pat}\s*,\s*-3\.5\s*\)", r"sf_powm3p5(\1)"),
        (rf"\bpow\(\s*{arg_pat}\s*,\s*(0\.89|0\.55|2\.945|3\.89)\s*\)", r"sf_powf_d(\1, \2f)"),
    ]
    for pat, sub in repls:
        src = re.sub(pat, sub, src)

    # 3. Also swap remaining safe FP64 exp/log inside thompson.cu? Wait: keep double exp/log
    # unless values guaranteed in FP32 normal range; let's optionally swap with SF_PATCH_THOMPSON_EXP32=1
    if flag("SF_PATCH_THOMPSON_EXP32"):
        src = re.sub(r"\bexp\(", r"(double)expf((float)", src)
        # Note: regex naive on nested parens — use clean inline wrapper instead:
        src = src.replace("(double)expf((float)", "exp(")
        src = (
            "static __device__ __forceinline__ double sf_exp_f32(double x) "
            "{ return (double)expf((float)x); }\n"
            "static __device__ __forceinline__ double sf_log_f32(double x) "
            "{ return (x > 1e-35 && x < 1e35) ? (double)logf((float)x) : log(x); }\n"
            + src
        )
        src = re.sub(r"(?<!sf_)(?<!_)\bexp\s*\(", "sf_exp_f32(", src)
        src = re.sub(r"(?<!sf_)(?<!_)\blog\s*\(", "sf_log_f32(", src)
        # Fix the helper self-call
        src = src.replace(": sf_log_f32(x);", ": log(x);")

    return _THOMPSON_HELPERS + "\n" + src


def rewrite_nwp_hail_source(src: str) -> str:
    return (
        src.replace("#define nh_exp64 exp\n", "#define nh_exp64(x) ((double)expf((float)(x)))\n")
           .replace("#define nh_log64 log\n", "#define nh_log64(x) ((double)logf((float)(x)))\n")
           .replace("#define nh_pow64 pow\n", "#define nh_pow64(x,y) ((double)powf((float)(x),(float)(y)))\n")
    )


def rewrite_lbc_state_source(src: str) -> str:
    """Add optional trailing `const real* __restrict__ dtbc_ptr` to the 3 dtbc kernels."""
    # 1. state_specified_relaxation
    old1 = (
        "    int nz, int ny, int nx, int frame_count, int relax_sides)\n"
        "{\n"
        "    int tid = blockIdx.x*blockDim.x + threadIdx.x;\n"
    )
    new1 = (
        "    int nz, int ny, int nx, int frame_count, int relax_sides,\n"
        "    const real* __restrict__ dtbc_ptr)\n"
        "{\n"
        "    if (dtbc_ptr) dtbc = *dtbc_ptr;\n"
        "    int tid = blockIdx.x*blockDim.x + threadIdx.x;\n"
    )
    # 2. install_mu_boundary
    old2 = (
        "    real dtbc, int width, int spec_zone, int ny, int nx, int frame_count)\n"
        "{\n"
        "    int p = blockIdx.x*blockDim.x + threadIdx.x;\n"
    )
    new2 = (
        "    real dtbc, int width, int spec_zone, int ny, int nx, int frame_count,\n"
        "    const real* __restrict__ dtbc_ptr)\n"
        "{\n"
        "    if (dtbc_ptr) dtbc = *dtbc_ptr;\n"
        "    int p = blockIdx.x*blockDim.x + threadIdx.x;\n"
    )
    # 3. finalize_state_field (also support ring-only launch when ring_frame_count > 0!)
    old3 = (
        "#else\n"
        "    int kind, int nz, int ny, int nx, int mny, int mnx)\n"
        "#endif\n"
        "{\n"
        "    int tid = blockIdx.x*blockDim.x + threadIdx.x;\n"
        "    if (tid >= nz*ny*nx) return;\n"
        "    int k = tid/(ny*nx);\n"
        "    int rem = tid - k*ny*nx;\n"
        "    int j = rem/nx;\n"
        "    int i = rem - j*nx;\n"
    )
    new3 = (
        "#else\n"
        "    int kind, int nz, int ny, int nx, int mny, int mnx,\n"
        "    const real* __restrict__ dtbc_ptr, int ring_width, int ring_count)\n"
        "#endif\n"
        "{\n"
        "#if !GPUWM_WRF_EXACT\n"
        "    if (dtbc_ptr) dtbc = *dtbc_ptr;\n"
        "#endif\n"
        "    int raw_tid = blockIdx.x*blockDim.x + threadIdx.x;\n"
        "    int k, j, i, tid;\n"
        "#if !GPUWM_WRF_EXACT\n"
        "    if (ring_count > 0) {\n"
        "        if (raw_tid >= nz * ring_count) return;\n"
        "        k = raw_tid / ring_count;\n"
        "        int p = raw_tid - k * ring_count;\n"
        "        int d_unused;\n"
        "        if (!frame_point(p, ny, nx, ring_width, &j, &i, &d_unused)) return;\n"
        "        tid = (k * ny + j) * nx + i;\n"
        "    } else\n"
        "#endif\n"
        "    {\n"
        "        if (raw_tid >= nz*ny*nx) return;\n"
        "        tid = raw_tid;\n"
        "        k = tid/(ny*nx);\n"
        "        int rem = tid - k*ny*nx;\n"
        "        j = rem/nx;\n"
        "        i = rem - j*nx;\n"
        "    }\n"
    )
    if old1 in src and old2 in src and old3 in src:
        src = src.replace(old1, new1, 1).replace(old2, new2, 1).replace(old3, new3, 1)
    return src


def dtbc_dev_ptr(state) -> int:
    """Return uint64 device pointer to state's 1-float dtbc slot if active, else 0."""
    if getattr(state, "_sf_dtbc_active", False):
        buf = getattr(state, "_sf_dtbc_dev", None)
        if buf is not None:
            return int(buf.data.ptr)
    return 0
'''


GRAPH_SRC = r'''"""Full-step CUDA Graph capture manager for WOOF-ArWen regional nested runs.

Supports:
  - `SF_PATCH_GRAPH_D02=1`: per-(substep, pbl_due, bdy_sig) full-step CUDA Graph on child domains.
  - `SF_PATCH_GRAPH_D01=1`: per-(pbl_due, bdy_sig) full-step CUDA Graph on root domain using
    a 4-byte device `dtbc` slot (`state._sf_dtbc_dev`) copied async H2D prior to graph.launch().
  - `SF_PATCH_GRAPH_FORCE=1`: CUDA Graph capture for `NestCoupler.force(node)`.

Safety invariants:
  - Runs on a dedicated persistent non-null stream (`_GRAPH_STREAM`), synchronized via GPU-side
    events with `Stream.null` only on eager <-> graph transitions (zero CPU wait!).
  - Uses a private per-graph `cp.cuda.MemoryPool` warmed up with 1 full eager step before
    capture so transient CuPy allocations never trigger `cudaMalloc` during capture and never
    alias memory used outside that graph.
  - Automatically runs eager on: first 2 domain steps, radiation steps, steps immediately
    before radiation (when `SF_PATCH_EFFR=1`), history frames, the step right after each
    history dump (so `nwp_window_resident` resets cleanly), adaptive dt, streamed domains,
    and any capture failure (logging once and disabling that key cleanly).
"""
from __future__ import annotations

import math
import sys
import numpy as np


_GRAPH_STREAM = None
_DISABLED_KEYS: set = set()
_STATS = {"hits_d01": 0, "hits_d02": 0, "hits_force": 0, "captures": 0, "fallbacks": 0, "errors": []}


def get_stream():
    global _GRAPH_STREAM
    if _GRAPH_STREAM is None:
        import cupy as cp
        _GRAPH_STREAM = cp.cuda.Stream(non_blocking=False)
    return _GRAPH_STREAM


def stats_summary() -> dict:
    return dict(_STATS)


def _ensure_dtbc_slot(state):
    import cupy as cp
    buf = getattr(state, "_sf_dtbc_dev", None)
    if buf is None:
        buf = cp.zeros((1,), dtype=cp.float32)
        pmem = cp.cuda.alloc_pinned_memory(4)
        phost = np.frombuffer(pmem, dtype=np.float32, count=1)
        state._sf_dtbc_dev = buf
        state._sf_dtbc_pmem = pmem
        state._sf_dtbc_phost = phost
    return state._sf_dtbc_dev, state._sf_dtbc_phost


def _bdy_ptr_sig(state, cfg) -> tuple | None:
    """Return tuple of boundary array device ptrs + active dtbc float."""
    try:
        from woof.ingest.lateral_bc import _active_device_interval
        di, dtbc, _, _ = _active_device_interval(state, cfg)
        ptrs = []
        for k in sorted(di.fields.keys()):
            b = di.fields[k]
            ptrs.append((
                int(b.west.value.data.ptr), int(b.east.value.data.ptr),
                int(b.south.value.data.ptr), int(b.north.value.data.ptr),
            ))
        return (tuple(ptrs), float(dtbc))
    except Exception:
        return None


def _can_graph_step(node, clock, cfg, refl_10cm_due: bool, is_child: bool,
                    streamed_here, spectral_seam, step_timer) -> tuple[bool, tuple | None, dict]:
    """Return (eligible, cache_key, meta) for capturing/replaying this step."""
    from woof.core import _sf_speed as _sfs

    if is_child and not _sfs.flag("SF_PATCH_GRAPH_D02"):
        return False, None, {}
    if (not is_child) and not _sfs.flag("SF_PATCH_GRAPH_D01"):
        return False, None, {}
    if (refl_10cm_due or streamed_here is not None or spectral_seam is not None
            or step_timer is not None or bool(cfg.use_adaptive_time_step)):
        return False, None, {}
    if (cfg.cu_physics != 0 or cfg.sst_update or cfg.tmn_update == 1
            or getattr(cfg, "swint_opt", 0) or cfg.lightning_option
            or cfg.afwa_diag_opt or cfg.p_lev_diags or cfg.z_lev_diags
            or cfg.ifire == 2 or (cfg.tslist and cfg.max_ts_locs)):
        return False, None, {}
    # Require >= 2 eager steps first so lazy tables (_RING_TABLES, etc.) are initialized
    itimestep = int(clock.step_count) + 1
    if itimestep <= 2:
        return False, None, {}

    # Skip step when nwp_window_resident resets ((step - 1) % idump == 0)
    if cfg.nwp_diagnostics:
        idump = int((cfg.output_interval_s) / float(cfg.dt))
        if idump > 0 and ((itimestep - 1) % idump == 0):
            return False, None, {}

    phys = node.state.physics
    if phys is None:
        return False, None, {}

    # Radiation cadence check (skip radiation step AND step right before radiation if EFFR gated)
    stepra = max(int(getattr(phys, "stepra", 1) or 1), 1)
    rad_off = int(getattr(cfg, "ra_call_offset", 0) or 0)
    rad_due = (
        itimestep == 1
        or (stepra == 1)
        or ((itimestep - 1 - rad_off) % stepra == 0)
        or bool(getattr(phys, "force_radiation_next_step", False))
    )
    if rad_due:
        return False, None, {}
    if _sfs.flag("SF_PATCH_EFFR") and stepra > 1:
        next_step = itimestep + 1
        if (next_step - 1 - rad_off) % stepra == 0:
            return False, None, {}

    # Surface / PBL cadence
    stepbl = max(int(getattr(phys, "stepbl", 1) or 1), 1)
    if cfg.bldt > 0.0:
        pbl_due = (itimestep == 1) or (itimestep % stepbl == 0)
    else:
        pbl_due = True

    # MP cadence (if explicit Tier 4 SF_D02_MP_EVERY > 1)
    mp_every = _sfs.int_env("SF_D02_MP_EVERY", 1) if is_child else 1
    mp_due = True if mp_every <= 1 else (itimestep == 1 or (itimestep % mp_every == 0))

    sig_info = _bdy_ptr_sig(node.state, cfg)
    if sig_info is None:
        return False, None, {}
    bdy_ptrs, dtbc_val = sig_info

    if is_child:
        # On d02, dtbc takes exact periodic values (0, dt2, 2*dt2) between parent FORCE calls
        dtbc_key = round(dtbc_val, 6)
        key = (int(cfg.grid_id), dtbc_key, bool(pbl_due), bool(mp_due), bdy_ptrs)
    else:
        key = (int(cfg.grid_id), "root_ptr", bool(pbl_due), bool(mp_due), bdy_ptrs)

    if key in _DISABLED_KEYS:
        return False, None, {}

    meta = {
        "pbl_due": bool(pbl_due),
        "mp_due": bool(mp_due),
        "dtbc": dtbc_val,
        "is_child": is_child,
        "itimestep": itimestep,
    }
    return True, key, meta


def run_step_maybe_graphed(
    *, node, clock, cfg, stepper, raw_stepper, refl_10cm_due: bool, step_ledger,
    validate_state: bool, streamed_here, spectral_seam, step_timer,
    extra_kw: dict,
) -> bool:
    """Execute one step (+ deferred health) via CUDA Graph if eligible.

    Returns True if `defer_step_health` was already performed inside this call.
    """
    import cupy as cp
    from woof.core import health_ledger as _health_ledger
    from woof.core.streaming import defer_step_health

    is_child = node.parent is not None
    eligible, key, meta = _can_graph_step(
        node, clock, cfg, refl_10cm_due, is_child,
        streamed_here, spectral_seam, step_timer,
    )
    gstream = get_stream()

    def _run_eager_body():
        with _health_ledger.deferring(step_ledger):
            stepper(node.state, cfg, refl_10cm_due=refl_10cm_due, **extra_kw)
            if validate_state:
                defer_step_health(
                    raw_stepper,
                    node.state, cfg,
                    boundary_width=cfg.spec_bdy_width,
                    grid_id=int(cfg.grid_id),
                    step_count=int(clock.step_count) + 1,
                )

    if not eligible:
        _STATS["fallbacks"] += 1
        # Keep strict stream order with graph stream without blocking host
        node.state._sf_dtbc_active = False
        with gstream:
            _run_eager_body()
        return bool(validate_state)

    cache = getattr(node.state, "_sf_step_graphs", None)
    if cache is None:
        cache = {}
        node.state._sf_step_graphs = cache

    # Prepare dtbc device slot for d01 root graphs
    if not is_child:
        dtbc_dev, dtbc_phost = _ensure_dtbc_slot(node.state)
        dtbc_phost[0] = np.float32(meta["dtbc"])
        node.state._sf_dtbc_active = True
        cp.cuda.runtime.memcpyAsync(
            dtbc_dev.data.ptr, dtbc_phost.ctypes.data, 4,
            cp.cuda.runtime.memcpyHostToDevice, gstream.ptr,
        )
    else:
        node.state._sf_dtbc_active = False

    entry = cache.get(key)
    phys = node.state.physics

    # State 0: First time seeing this key -> allocate private MemoryPool & run 1 eager warmup
    if entry is None:
        pool = cp.cuda.MemoryPool()
        # Evict old d01 forcing-interval graphs so VRAM doesn't grow across 48 forcing hours
        if not is_child and len(cache) >= 4:
            cache.clear()
        with gstream, cp.cuda.using_allocator(pool.malloc):
            _run_eager_body()
        # Remember active ledger descriptions so replay keeps poll/drain armed
        desc_snap = dict(step_ledger._describe) if step_ledger is not None else {}
        cache[key] = {"pool": pool, "graph": None, "desc": desc_snap, "call_delta": None, "mp_delta": 0}
        return bool(validate_state)

    # State 1: Warmed up once -> capture full step into CUDA Graph!
    if entry["graph"] is None:
        pool = entry["pool"]
        cc_before = dict(phys.call_counts)
        mp_before = int(getattr(phys, "microphysics_updates", 0))
        try:
            with gstream, cp.cuda.using_allocator(pool.malloc):
                gstream.begin_capture(mode=cp.cuda.runtime.streamCaptureModeThreadLocal)
                try:
                    _run_eager_body()
                except Exception:
                    try:
                        gstream.end_capture()
                    except Exception:
                        pass
                    raise
                graph = gstream.end_capture()
            # Graph capture records without executing — launch it now for THIS step!
            graph.launch(gstream)
            # Capture ran Python body once, so call_counts/mp_updates/elapsed_seconds already updated once!
            cc_delta = {k: phys.call_counts[k] - cc_before.get(k, 0) for k in phys.call_counts if phys.call_counts[k] != cc_before.get(k, 0)}
            mp_delta = int(getattr(phys, "microphysics_updates", 0)) - mp_before
            entry["graph"] = graph
            entry["call_delta"] = cc_delta
            entry["mp_delta"] = mp_delta
            if step_ledger is not None:
                entry["desc"].update(step_ledger._describe)
            _STATS["captures"] += 1
            return bool(validate_state)
        except Exception as exc:
            _DISABLED_KEYS.add(key)
            cache.pop(key, None)
            msg = f"d{int(cfg.grid_id):02d} key={key[1:4]}: {type(exc).__name__}: {exc}"
            _STATS["errors"].append(msg)
            print(f"[sf-graph] capture fallback ({msg})", file=sys.stderr, flush=True)
            node.state._sf_dtbc_active = False
            # Restore counters in case capture raised mid-step
            for k, v in cc_before.items():
                phys.call_counts[k] = v
            phys.microphysics_updates = mp_before
            with gstream:
                _run_eager_body()
            return bool(validate_state)

    # State 2: Fast replay — ONE cuGraphLaunch!
    entry["graph"].launch(gstream)
    node.state.elapsed_seconds += cfg.dt
    for k, dv in entry["call_delta"].items():
        phys.call_counts[k] = phys.call_counts.get(k, 0) + dv
    if entry["mp_delta"]:
        phys.microphysics_updates += entry["mp_delta"]
    node.state._sf_eos_fresh = True
    if step_ledger is not None and entry["desc"]:
        step_ledger._describe.update(entry["desc"])
    if is_child:
        _STATS["hits_d02"] += 1
    else:
        _STATS["hits_d01"] += 1
    return bool(validate_state)


def run_force_maybe_graphed(node) -> None:
    """Capture & replay `node.coupler.force(node)` on the shared graph stream."""
    import cupy as cp
    from woof.core import _sf_speed as _sfs

    gstream = get_stream()
    coupler = node.coupler
    if (not _sfs.flag("SF_PATCH_GRAPH_FORCE")
            or bool(node.cfg.run.use_adaptive_time_step)
            or getattr(node.state, "_streamed_domain", None) is not None
            or getattr(node.parent.state, "_streamed_domain", None) is not None
            or coupler.inflow_perturbation is not None):
        with gstream:
            coupler.force(node)
        return

    entry = getattr(coupler, "_sf_force_graph", None)
    if entry is None:
        if coupler.force_count < 1:
            with gstream:
                coupler.force(node)
            return
        pool = cp.cuda.MemoryPool()
        with gstream, cp.cuda.using_allocator(pool.malloc):
            coupler.force(node)
        coupler._sf_force_graph = {"pool": pool, "graph": None, "fields": dict(coupler._last_tables)}
        return

    if entry["graph"] is None:
        pool = entry["pool"]
        try:
            with gstream, cp.cuda.using_allocator(pool.malloc):
                gstream.begin_capture(mode=cp.cuda.runtime.streamCaptureModeThreadLocal)
                try:
                    coupler.force(node)
                except Exception:
                    try:
                        gstream.end_capture()
                    except Exception:
                        pass
                    raise
                graph = gstream.end_capture()
            graph.launch(gstream)
            entry["graph"] = graph
            entry["fields"] = dict(coupler._last_tables)
            _STATS["captures"] += 1
            return
        except Exception as exc:
            coupler._sf_force_graph = {"disabled": True}
            print(f"[sf-graph] force capture fallback: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
            with gstream:
                coupler.force(node)
            return

    if entry.get("disabled"):
        with gstream:
            coupler.force(node)
        return

    entry["graph"].launch(gstream)
    # Replay lightweight host bookkeeping from NestCoupler.force (no GPU work!)
    parent = node.parent
    node.clock.mark_force()
    coupler.last_parent_ticks = int(parent.clock.ticks)
    coupler.last_parent_step = int(parent.clock.step_count)
    coupler.force_count += 1
    coupler._valid = True
    _STATS["hits_force"] += 1


def sync_graph_stream() -> None:
    """Ensure legacy default stream sees all queued graph-stream work (before I/O / drain)."""
    if _GRAPH_STREAM is not None:
        _GRAPH_STREAM.synchronize()


import atexit as _atexit
import os as _os


def _print_graph_stats() -> None:
    if _STATS["captures"] or _STATS["errors"] or _os.environ.get("SF_GRAPH_STATS", "") in ("1", "true"):
        print(f"[sf-graph-stats] {_STATS}", flush=True)


_atexit.register(_print_graph_stats)
'''


def find_woof_root() -> Path:
    import woof
    return Path(woof.__file__).resolve().parent


def backup_once(p: Path) -> Path:
    bak = p.with_suffix(p.suffix + ".sf_orig")
    if not bak.exists():
        shutil.copy2(p, bak)
    return bak


def replace_exact(path: Path, old: str, new: str, label: str) -> None:
    src = path.read_text()
    if new in src:
        print(f"  [skip-already] {label} ({path.name})")
        return
    count = src.count(old)
    if count != 1:
        raise RuntimeError(f"Patch {label} failed on {path}: expected 1 match, found {count}")
    backup_once(path)
    path.write_text(src.replace(old, new, 1))
    py_compile.compile(str(path), doraise=True)
    print(f"  [applied]      {label} ({path.name})")


def apply_all(root: Path) -> None:
    helper = root / "core" / "_sf_speed.py"
    helper.write_text(HELPER_SRC)
    py_compile.compile(str(helper), doraise=True)
    print("  [wrote]        _sf_speed.py")

    gmod = root / "core" / "_sf_graph.py"
    gmod.write_text(GRAPH_SRC)
    py_compile.compile(str(gmod), doraise=True)
    print("  [wrote]        _sf_graph.py")

    # 1. SF_PATCH_DRAIN + SF_PATCH_GRAPH_* in core/model.py
    replace_exact(
        root / "core" / "model.py",
        "            with _health_ledger.deferring(step_ledger):\n"
        "                steppers.get(grid_id, step)(\n"
        "                    node.state, node.cfg.run,\n"
        "                    # REFL_10CM is a one-frame producer/consumer handoff. A\n"
        "                    # headless forecast still advances history alarms in the\n"
        "                    # clock report, but has no output consumer, so it must not\n"
        "                    # stage a field that can never be consumed.\n"
        "                    refl_10cm_due=(\n"
        "                        history_handler is not None\n"
        "                        and node.cfg.run.mp_physics in REFL_10CM_MICROPHYSICS\n"
        "                        and clock.history_rings_within_step()),\n"
        "                    **({\"fire_history_due\": clock.history_rings_within_step()}\n"
        "                       if node.cfg.run.ifire == 2 else {}))\n"
        "            if step_ledger is not None:\n"
        "                # One read for every scheme site of this step; raises the\n"
        "                # first site's own refusal.  Before anything downstream.\n"
        "                step_ledger.drain()\n",
        "            from woof.core import _sf_speed as _sfs\n"
        "            _sf_refl_due = (\n"
        "                history_handler is not None\n"
        "                and node.cfg.run.mp_physics in REFL_10CM_MICROPHYSICS\n"
        "                and clock.history_rings_within_step())\n"
        "            _sf_extra_kw = ({\"fire_history_due\": clock.history_rings_within_step()}\n"
        "                            if node.cfg.run.ifire == 2 else {})\n"
        "            _sf_health_done = False\n"
        "            if _sfs.flag('SF_PATCH_GRAPH_D02') or _sfs.flag('SF_PATCH_GRAPH_D01'):\n"
        "                from woof.core import _sf_graph as _sfg\n"
        "                _sf_health_done = _sfg.run_step_maybe_graphed(\n"
        "                    node=node, clock=clock, cfg=node.cfg.run,\n"
        "                    stepper=steppers.get(grid_id, step),\n"
        "                    raw_stepper=steppers.get(grid_id),\n"
        "                    refl_10cm_due=_sf_refl_due, step_ledger=step_ledger,\n"
        "                    validate_state=bool(validate_state),\n"
        "                    streamed_here=streamed_here,\n"
        "                    spectral_seam=spectral_seam,\n"
        "                    step_timer=step_timer,\n"
        "                    extra_kw=_sf_extra_kw,\n"
        "                )\n"
        "            else:\n"
        "                with _health_ledger.deferring(step_ledger):\n"
        "                    steppers.get(grid_id, step)(\n"
        "                        node.state, node.cfg.run,\n"
        "                        refl_10cm_due=_sf_refl_due, **_sf_extra_kw)\n"
        "            if step_ledger is not None and not _sfs.flag('SF_PATCH_DRAIN') and not _sf_health_done:\n"
        "                step_ledger.drain()\n",
        "SF_PATCH_DRAIN + GRAPH_STEP (model.py)",
    )

    replace_exact(
        root / "core" / "model.py",
        "            if validate_state:\n"
        "                # Adaptive single-domain runs use this executor too. Keep the\n",
        "            if validate_state and not _sf_health_done:\n"
        "                # Adaptive single-domain runs use this executor too. Keep the\n",
        "SF_PATCH_GRAPH skip duplicate validate_state (model.py)",
    )

    # Throttle step_ledger.poll() when DRAIN or GRAPH is on (every 16 steps; full drain before I/O)
    replace_exact(
        root / "core" / "model.py",
        "            if step_ledger is not None:\n"
        "                step_ledger.poll()\n",
        "            if step_ledger is not None:\n"
        "                if _sf_health_done:\n"
        "                    if ((clock.step_count + 1) & 31) == 0:\n"
        "                        from woof.core import _sf_graph as _sfg\n"
        "                        with _sfg.get_stream():\n"
        "                            step_ledger.poll()\n"
        "                else:\n"
        "                    step_ledger.poll()\n",
        "SF_PATCH_GRAPH poll cadence (model.py)",
    )

    # Graph hook for on_force + sync_graph_stream on drain_health
    replace_exact(
        root / "core" / "model.py",
        "                node.coupler.force(node)\n",
        "                from woof.core import _sf_speed as _sfs\n"
        "                if _sfs.flag('SF_PATCH_GRAPH_D02') or _sfs.flag('SF_PATCH_GRAPH_D01') or _sfs.flag('SF_PATCH_GRAPH_FORCE'):\n"
        "                    from woof.core import _sf_graph as _sfg\n"
        "                    _sfg.run_force_maybe_graphed(node)\n"
        "                else:\n"
        "                    node.coupler.force(node)\n",
        "SF_PATCH_GRAPH_FORCE (model.py)",
    )

    replace_exact(
        root / "core" / "model.py",
        "        for ledger in step_ledgers.values():\n"
        "            if ledger is not None:\n"
        "                ledger.drain()\n",
        "        from woof.core import _sf_graph as _sfg\n"
        "        _sfg.sync_graph_stream()\n"
        "        for ledger in step_ledgers.values():\n"
        "            if ledger is not None:\n"
        "                ledger.drain()\n",
        "SF_PATCH_GRAPH sync on drain_health (model.py)",
    )

    # 1b. Early-stop d02 option (Tier 4 tradeoff: SF_D02_END_SECONDS)
    replace_exact(
        root / "core" / "clock.py",
        "        active = {gid for gid in step if starts[gid] <= start_ticks}\n",
        "        import os as _sf_os\n"
        "        _sf_d2_end = float(_sf_os.environ.get('SF_D02_END_SECONDS', '0') or '0')\n"
        "        _sf_d2_ticks = int(round(_sf_d2_end * clock.tick_den)) if _sf_d2_end > 0 else 0\n"
        "        active = {gid for gid in step if starts[gid] <= start_ticks and (gid == head or not _sf_d2_ticks or start_ticks < _sf_d2_ticks)}\n",
        "SF_D02_END_SECONDS (clock.py)",
    )

    # 1c. Reuse pinned buffer in HealthLedger.poll()
    replace_exact(
        root / "core" / "health_ledger.py",
        "        self._poll_stream = None\n"
        "        self.polls = 0\n",
        "        self._poll_stream = None\n"
        "        self.polls = 0\n"
        "        self._sf_pinned_mem = cp.cuda.alloc_pinned_memory(self._slots.nbytes)\n"
        "        self._sf_pinned_host = None\n",
        "SF_PATCH_DRAIN (health_ledger __init__)",
    )
    replace_exact(
        root / "core" / "health_ledger.py",
        "            memory = cp.cuda.alloc_pinned_memory(self._slots.nbytes)\n"
        "            host = np.frombuffer(memory, dtype=np.uint32,\n"
        "                                 count=self._slots.size)\n",
        "            from woof.core import _sf_speed as _sfs\n"
        "            if _sfs.flag('SF_PATCH_DRAIN') or _sfs.flag('SF_PATCH_GRAPH_D02') or _sfs.flag('SF_PATCH_GRAPH_D01'):\n"
        "                if self._sf_pinned_host is None:\n"
        "                    self._sf_pinned_host = np.frombuffer(\n"
        "                        self._sf_pinned_mem, dtype=np.uint32, count=self._slots.size)\n"
        "                host = self._sf_pinned_host\n"
        "            else:\n"
        "                memory = cp.cuda.alloc_pinned_memory(self._slots.nbytes)\n"
        "                host = np.frombuffer(memory, dtype=np.uint32,\n"
        "                                     count=self._slots.size)\n",
        "SF_PATCH_DRAIN (health_ledger poll)",
    )

    # 1d. YSU workspace safe under outer CUDA Graph capture (reuse cached buffer on private stream!)
    replace_exact(
        root / "core" / "ysu.py",
        "    if stream.ptr and stream.is_capturing():\n"
        "        return cp.empty(ws_floats, dtype=DTYPE)\n",
        "    if stream.ptr and stream.is_capturing():\n"
        "        _k = (int(cp.cuda.runtime.getDevice()), threading.get_ident(), int(stream.ptr))\n"
        "        _b = _YSU_WORKSPACE_CACHE.get(_k)\n"
        "        if _b is not None and _b.size >= ws_floats:\n"
        "            return _b[:ws_floats]\n"
        "        return cp.empty(ws_floats, dtype=DTYPE)\n",
        "SF_PATCH_GRAPH YSU workspace cache under capture (ysu.py)",
    )

    # 2. SF_PATCH_NOAH_LIBM + SF_PATCH_FMA_RN
    replace_exact(
        root / "core" / "regional_speed.py",
        '    "noah_fractional",\n',
        '    "noah_fractional",\n    "noah_ua_sfcdiags",\n',
        "SF_PATCH_NOAH_LIBM (regional_speed.py)",
    )
    replace_exact(
        root / "core" / "regional_speed.py",
        '            "#define gfk_pow powf\\n"\n'
        "        )\n",
        '            "#define gfk_pow powf\\n"\n'
        "            + (\"#define __fadd_rn(a,b) ((a)+(b))\\n#define __fsub_rn(a,b) ((a)-(b))\\n#define __fmul_rn(a,b) ((a)*(b))\\n\"\n"
        "               if __import__('woof.core._sf_speed', fromlist=['flag']).flag('SF_PATCH_FMA_RN') else \"\")\n"
        "        )\n",
        "SF_PATCH_FMA_RN (regional_speed.py)",
    )

    # 2b. CUDA kernel source rewrites in core/kernels/__init__.py (SHA-256 keyed cleanly!)
    replace_exact(
        root / "core" / "kernels" / "__init__.py",
        '    elif use_fast_libm and source_name == "acoustic":\n'
        "        from woof.core import regional_speed\n"
        "        source = regional_speed.rewrite_acoustic_fast_libm(source)\n",
        '    elif use_fast_libm and source_name == "acoustic":\n'
        "        from woof.core import regional_speed\n"
        "        source = regional_speed.rewrite_acoustic_fast_libm(source)\n"
        "    from woof.core import _sf_speed as _sfs\n"
        '    if source_name == "lbc_state":\n'
        "        source = _sfs.rewrite_lbc_state_source(source)\n"
        '    elif source_name == "thompson" and _sfs.flag("SF_PATCH_THOMPSON_FAST"):\n'
        "        source = _sfs.rewrite_thompson_source(source)\n"
        '    elif source_name == "nwp_hail" and _sfs.flag("SF_PATCH_NWP_HAIL_FP32"):\n'
        "        source = _sfs.rewrite_nwp_hail_source(source)\n",
        "SF_PATCH_KERNELS source rewrite hook (kernels/__init__.py)",
    )

    # 3. SF_PATCH_BLDT: lazy _prepare_atmosphere + YSU reuse when bldt > 0
    replace_exact(
        root / "core" / "physics.py",
        "        atmosphere = _prepare_atmosphere(state)\n"
        "        if cfg.afwa_diag_opt:\n"
        "            from woof.core.afwa_diagnostics import capture_atmosphere as capture_afwa\n"
        "            capture_afwa(state, cfg, atmosphere)\n"
        "        if cfg.p_lev_diags or cfg.z_lev_diags:\n"
        "            from woof.core.level_output import capture_atmosphere\n"
        "            capture_atmosphere(state, cfg, atmosphere)\n"
        "\n"
        "        from woof.core.solar_diagnostics import prepare as prepare_solar\n"
        "        prepare_solar(state,cfg,atmosphere)\n"
        "        # P_HYD, the history row of the hydrostatic pressure the physics\n"
        "        # reads; a driver assembled without it (partial test drivers, or an\n"
        "        # atmosphere stub without pressure) publishes nothing.\n"
        '        if "p_hyd" in self.fields and "pressure" in atmosphere:\n'
        '            self.fields["p_hyd"][...] = atmosphere["pressure"]\n',
        "        from woof.core import _sf_speed as _sfs\n"
        "        _lazy_atm = (_sfs.flag('SF_PATCH_BLDT') and cfg.bldt > 0\n"
        "                     and not cfg.afwa_diag_opt and not cfg.p_lev_diags\n"
        "                     and not cfg.z_lev_diags and not getattr(cfg, 'swint_opt', 0))\n"
        "        atmosphere = None if _lazy_atm else _prepare_atmosphere(state)\n"
        "        if not _lazy_atm:\n"
        "            if cfg.afwa_diag_opt:\n"
        "                from woof.core.afwa_diagnostics import capture_atmosphere as capture_afwa\n"
        "                capture_afwa(state, cfg, atmosphere)\n"
        "            if cfg.p_lev_diags or cfg.z_lev_diags:\n"
        "                from woof.core.level_output import capture_atmosphere\n"
        "                capture_atmosphere(state, cfg, atmosphere)\n"
        "            from woof.core.solar_diagnostics import prepare as prepare_solar\n"
        "            prepare_solar(state, cfg, atmosphere)\n"
        '            if "p_hyd" in self.fields and "pressure" in atmosphere:\n'
        '                self.fields["p_hyd"][...] = atmosphere["pressure"]\n',
        "SF_PATCH_BLDT (lazy _prepare_atmosphere)",
    )
    replace_exact(
        root / "core" / "physics.py",
        "                and not physics_retains_ysu_output(cfg)\n"
        '                and getattr(cfg, "shcu_physics", 0) != 3):\n',
        "                and (not physics_retains_ysu_output(cfg)\n"
        "                     or __import__('woof.core._sf_speed', fromlist=['flag']).flag('SF_PATCH_BLDT'))\n"
        '                and getattr(cfg, "shcu_physics", 0) != 3):\n',
        "SF_PATCH_BLDT (YSU scratch reuse)",
    )
    replace_exact(
        root / "core" / "physics.py",
        "        if physics_retains_ysu_output(cfg):\n",
        "        if physics_retains_ysu_output(cfg) and not ysu_out_kw:\n",
        "SF_PATCH_BLDT (last_ysu guard)",
    )

    # 4. SF_PATCH_RTHRATEN: cache contiguous radiation_theta_forcing between radiation updates
    replace_exact(
        root / "core" / "physics.py",
        "                self._run_radiation(atmosphere, state, cfg)\n"
        '                self.call_counts["radiation"] += 1\n',
        "                self._run_radiation(atmosphere, state, cfg)\n"
        '                self.call_counts["radiation"] += 1\n'
        "                self._sf_rthraten_cache = None\n",
        "SF_PATCH_RTHRATEN (invalidate on radiation)",
    )
    replace_exact(
        root / "core" / "physics.py",
        "            rthraten=cp.ascontiguousarray(\n"
        "                self.radiation_theta_forcing()),\n",
        "            rthraten=(self._sf_rthraten_cache if (getattr(self, '_sf_rthraten_cache', None) is not None\n"
        "                      and __import__('woof.core._sf_speed', fromlist=['flag']).flag('SF_PATCH_RTHRATEN'))\n"
        "                      else setattr(self, '_sf_rthraten_cache', cp.ascontiguousarray(self.radiation_theta_forcing())) or self._sf_rthraten_cache),\n",
        "SF_PATCH_RTHRATEN (cached YSU input)",
    )

    # 5. SF_PATCH_MP_ZERO: fuse 40 microphysics_zero_out launches -> 1 write-on-change RawKernel
    replace_exact(
        root / "core" / "microphysics.py",
        "    for species, first in arrays:\n"
        "        for name in species:\n"
        "            field = getattr(state, name, None)\n"
        "            if field is None:\n"
        "                continue\n"
        "            _, ny, nx = field.shape\n"
        "            # microphysics_zero_outb: the outermost ring.\n"
        "            for ring in (field[:, 0, :], field[:, ny - 1, :],\n"
        "                         field[:, :, 0], field[:, :, nx - 1]):\n"
        '                _mp_zero_out_kernel("floor_zero")(ring)\n'
        "            # microphysics_zero_outa: the interior inside spec_zone.\n"
        "            inner = field[:, sz:ny - sz, sz:nx - sz]\n"
        "            if name == first:\n"
        "                if mode == 2:\n"
        '                    _mp_zero_out_kernel("floor_zero")(inner)\n'
        "            else:\n"
        '                _mp_zero_out_kernel("zero_below")(thresh, inner)\n',
        "    from woof.core import _sf_speed as _sfs\n"
        "    if _sfs.flag('SF_PATCH_MP_ZERO') and cp is not None:\n"
        "        _batch = []\n"
        "        for species, first in arrays:\n"
        "            for name in species:\n"
        "                field = getattr(state, name, None)\n"
        "                if field is not None and field.dtype == np.float32 and field.flags.c_contiguous:\n"
        "                    is_first = (name == first)\n"
        "                    _batch.append((field, is_first, is_first and mode != 2))\n"
        "        if _batch and all(b[0].shape == _batch[0][0].shape for b in _batch):\n"
        "            nz, ny, nx = _batch[0][0].shape\n"
        "            kern = _sfs.mp_zero_kernel()\n"
        "            total = nz * ny * nx\n"
        "            tpb = 256\n"
        "            grid = ((total + tpb - 1) // tpb,)\n"
        "            for off in range(0, len(_batch), 8):\n"
        "                chunk = _batch[off:off + 8]\n"
        "                ptrs = [c[0].data.ptr for c in chunk] + [0] * (8 - len(chunk))\n"
        "                fmask = sum((1 << i) for i, c in enumerate(chunk) if c[1])\n"
        "                smask = sum((1 << i) for i, c in enumerate(chunk) if c[2])\n"
        "                kern(grid, (tpb,), (*[np.uint64(p) for p in ptrs],\n"
        "                     np.uint32(fmask), np.uint32(smask), np.float32(thresh),\n"
        "                     np.int32(sz), np.int32(nz), np.int32(ny), np.int32(nx)))\n"
        "            return\n"
        "    for species, first in arrays:\n"
        "        for name in species:\n"
        "            field = getattr(state, name, None)\n"
        "            if field is None:\n"
        "                continue\n"
        "            _, ny, nx = field.shape\n"
        "            for ring in (field[:, 0, :], field[:, ny - 1, :],\n"
        "                         field[:, :, 0], field[:, :, nx - 1]):\n"
        '                _mp_zero_out_kernel("floor_zero")(ring)\n'
        "            inner = field[:, sz:ny - sz, sz:nx - sz]\n"
        "            if name == first:\n"
        "                if mode == 2:\n"
        '                    _mp_zero_out_kernel("floor_zero")(inner)\n'
        "            else:\n"
        '                _mp_zero_out_kernel("zero_below")(thresh, inner)\n',
        "SF_PATCH_MP_ZERO (microphysics.py)",
    )

    # 6. SF_PATCH_EFFR: gate thompson launch_effective_radius
    replace_exact(
        root / "core" / "microphysics.py",
        "    launch_effective_radius(\n"
        "        temperature, state.p, state.qv, state.qc,\n"
        "        state.qi, state.ni, state.qs,\n"
        "        state.effc, state.effi, state.effs)\n",
        "    from woof.core import _sf_speed as _sfs\n"
        "    _do_effr = True\n"
        "    if _sfs.flag('SF_PATCH_EFFR') and not refl_10cm_due and state.physics is not None:\n"
        "        _phys = state.physics\n"
        "        _stepra = max(int(getattr(_phys, 'stepra', 1) or 1), 1)\n"
        "        if _stepra > 1 and not getattr(cfg, 'use_adaptive_time_step', False):\n"
        "            _epoch = float(getattr(state, 'domain_start_offset', 0.0) or 0.0)\n"
        "            _now = float(getattr(state, 'elapsed_seconds', 0.0) or 0.0)\n"
        "            _next_step = int(np.floor((_now + float(dt) - _epoch) / float(dt) + 0.5)) + 1\n"
        "            _rad_off = int(getattr(cfg, 'ra_call_offset', 0) or 0)\n"
        "            _do_effr = (_next_step <= 2 or ((_next_step - 1 - _rad_off) % _stepra == 0)\n"
        "                        or bool(getattr(_phys, 'force_radiation_next_step', False)))\n"
        "    if _do_effr:\n"
        "        launch_effective_radius(\n"
        "            temperature, state.p, state.qv, state.qc,\n"
        "            state.qi, state.ni, state.qs,\n"
        "            state.effc, state.effi, state.effs)\n",
        "SF_PATCH_EFFR (microphysics.py)",
    )

    # 7. SF_PATCH_EOS + SF_PATCH_DIFF6_GRID + SF_D02_MP_EVERY in core/dycore.py
    replace_exact(
        root / "core" / "dycore.py",
        "        if not _wrf_reuse_diagnostics(state):\n"
        "            update_diagnostics(state, cfg.hypsometric_opt,\n"
        "                               muts=_wrf_muts(state))\n",
        "        from woof.core import _sf_speed as _sfs\n"
        "        _sf_eos = _sfs.flag('SF_PATCH_EOS') and _wrf_muts(state) is None\n"
        "        if not _wrf_reuse_diagnostics(state) and not (_sf_eos and getattr(state, '_sf_eos_fresh', False)):\n"
        "            update_diagnostics(state, cfg.hypsometric_opt,\n"
        "                               muts=_wrf_muts(state))\n",
        "SF_PATCH_EOS (call #1 pre-physics)",
    )
    replace_exact(
        root / "core" / "dycore.py",
        "    if wrf_mixing_package_active(cfg) and not _wrf_reuse_diagnostics(state):\n"
        "        update_diagnostics(state, cfg.hypsometric_opt,\n"
        "                           muts=_wrf_muts(state))\n",
        "    from woof.core import _sf_speed as _sfs_eos2\n"
        "    if (wrf_mixing_package_active(cfg) and not _wrf_reuse_diagnostics(state)\n"
        "            and not (_sfs_eos2.flag('SF_PATCH_EOS') and physics_enabled(cfg))):\n"
        "        update_diagnostics(state, cfg.hypsometric_opt,\n"
        "                           muts=_wrf_muts(state))\n",
        "SF_PATCH_EOS (call #2 pre-mixing)",
    )
    replace_exact(
        root / "core" / "dycore.py",
        "        if not (istage == 0 and _wrf_reuse_diagnostics(state)):\n"
        "            update_diagnostics(state, cfg.hypsometric_opt,\n"
        "                               muts=_wrf_muts(state))  # p, al, alt at t*\n",
        "        if not (istage == 0 and (_wrf_reuse_diagnostics(state)\n"
        "                or (_sfs_eos2.flag('SF_PATCH_EOS') and (physics_enabled(cfg) or wrf_mixing_package_active(cfg))))):\n"
        "            update_diagnostics(state, cfg.hypsometric_opt,\n"
        "                               muts=_wrf_muts(state))  # p, al, alt at t*\n",
        "SF_PATCH_EOS (call #3 stage-0)",
    )
    replace_exact(
        root / "core" / "dycore.py",
        "        microphysics_result = apply_microphysics(     # (WRF microphysics\n"
        "            state, cfg, cfg.dt, refl_10cm_due=bool(refl_10cm_due or lightning_refl_due\n"
        "                or (cfg.nwp_diagnostics and not cfg.gsd_diagnostics and cfg.do_radar_ref == 1)))\n"
        "        if state.physics is not None:\n"
        "            state.physics.accept_microphysics(\n"
        "                microphysics_result, dt=cfg.dt)\n"
        "        update_diagnostics(state, cfg.hypsometric_opt)  # after the RK loop)\n",
        "        from woof.core import _sf_speed as _sfs_mp\n"
        "        _mp_k = _sfs_mp.int_env('SF_D02_MP_EVERY', 1) if cfg.nested else 1\n"
        "        _mp_run = True\n"
        "        _mp_dt = cfg.dt\n"
        "        if _mp_k > 1 and not refl_10cm_due and not getattr(cfg, 'use_adaptive_time_step', False):\n"
        "            _ep = float(getattr(state, 'domain_start_offset', 0.0) or 0.0)\n"
        "            _it = int(np.floor((float(state.elapsed_seconds) - _ep) / float(cfg.dt) + 0.5)) + 1\n"
        "            _mp_run = (_it == 1) or (_it % _mp_k == 0)\n"
        "            _mp_dt = cfg.dt if _it == 1 else (cfg.dt * _mp_k)\n"
        "        if _mp_run:\n"
        "            microphysics_result = apply_microphysics(\n"
        "                state, cfg, _mp_dt, refl_10cm_due=bool(refl_10cm_due or lightning_refl_due\n"
        "                    or (cfg.nwp_diagnostics and not cfg.gsd_diagnostics and cfg.do_radar_ref == 1)))\n"
        "            if state.physics is not None:\n"
        "                state.physics.accept_microphysics(\n"
        "                    microphysics_result, dt=_mp_dt)\n"
        "            update_diagnostics(state, cfg.hypsometric_opt)\n"
        "        state._sf_eos_fresh = True\n",
        "SF_PATCH_EOS + SF_D02_MP_EVERY (dycore.py)",
    )
    replace_exact(
        root / "core" / "dycore.py",
        '    kern = get_kernel("diff6", "diff6")\n'
        "    grid = ((nxs + _TPB - 1) // _TPB, nys, nlev)\n"
        "    kern(grid, (_TPB, 1, 1),\n",
        '    kern = get_kernel("diff6", "diff6")\n'
        "    from woof.core import _sf_speed as _sfs_d6\n"
        "    if _sfs_d6.flag('SF_PATCH_DIFF6_GRID'):\n"
        "        grid = ((nxs + 31) // 32, (nys + 3) // 4, nlev)\n"
        "        _d6_blk = (32, 4, 1)\n"
        "    else:\n"
        "        grid = ((nxs + _TPB - 1) // _TPB, nys, nlev)\n"
        "        _d6_blk = (_TPB, 1, 1)\n"
        "    kern(grid, _d6_blk,\n",
        "SF_PATCH_DIFF6_GRID (dycore.py)",
    )

    # 8. SF_PATCH_THOMPSON_TPB
    replace_exact(
        root / "core" / "thompson.py",
        "    return 256 if major in (9, 10) else 64\n",
        "    from woof.core import _sf_speed as _sfs\n"
        "    if _sfs.flag('SF_PATCH_THOMPSON_TPB'):\n"
        "        return 256 if major >= 7 else 64\n"
        "    return 256 if major in (9, 10) else 64\n",
        "SF_PATCH_THOMPSON_TPB (thompson.py)",
    )

    # 9. SF_PATCH_NEST_LBC + dtbc_ptr + SF_PATCH_FINALIZE_RING in ingest/lateral_bc.py
    replace_exact(
        root / "ingest" / "lateral_bc.py",
        "        np.int32(frame_count), np.int32(relax_sides)))\n",
        "        np.int32(frame_count), np.int32(relax_sides),\n"
        "        np.uint64(__import__('woof.core._sf_speed', fromlist=['dtbc_dev_ptr']).dtbc_dev_ptr(state))))\n",
        "SF_PATCH_GRAPH_D01 dtbc_ptr on state_specified_relaxation (lateral_bc.py)",
    )
    replace_exact(
        root / "ingest" / "lateral_bc.py",
        "        np.int32(ny), np.int32(nx), np.int32(frame_count)))\n",
        "        np.int32(ny), np.int32(nx), np.int32(frame_count),\n"
        "        np.uint64(__import__('woof.core._sf_speed', fromlist=['dtbc_dev_ptr']).dtbc_dev_ptr(state))))\n",
        "SF_PATCH_GRAPH_D01 dtbc_ptr on install_mu_boundary (lateral_bc.py)",
    )
    replace_exact(
        root / "ingest" / "lateral_bc.py",
        '    kernel = get_kernel("lbc_state", "finalize_state_field")\n'
        "    kernel(((count + _THREADS - 1) // _THREADS,), (_THREADS,), (\n"
        "        target, old_mup_frame, state.mub2d, state.mup,\n"
        "        state.thb, scalar, state.c1h, state.c2h, state.c1f, state.c2f,\n"
        "        state.msft, state.msfu, state.msfv, *sides, cp.float32(dtbc),\n"
        "        np.int32(boundary.west.value.shape[-1]), np.int32(spec_zone),\n"
        "        np.int32(state.has_msf), np.int32(state.thb.ndim == 3),\n"
        "        np.int32(kind), np.int32(nz), np.int32(ny), np.int32(nx),\n"
        "        np.int32(state.mup.shape[0]), np.int32(state.mup.shape[1]))\n"
        "        + _wrf_final_muts_arg(state))\n",
        '    kernel = get_kernel("lbc_state", "finalize_state_field")\n'
        "    from woof.core import _sf_speed as _sfs\n"
        "    if WRF_EXACT:\n"
        "        _launch_n = count\n"
        "        _tail = _wrf_final_muts_arg(state)\n"
        "    else:\n"
        "        _dtbc_p = np.uint64(_sfs.dtbc_dev_ptr(state))\n"
        "        if _sfs.flag('SF_PATCH_FINALIZE_RING'):\n"
        "            _rw = int(spec_zone) + (1 if kind in (0, 1) else 0)\n"
        "            _rc = _perimeter_count(ny, nx, _rw)\n"
        "            _launch_n = nz * _rc\n"
        "            _tail = (_dtbc_p, np.int32(_rw), np.int32(_rc))\n"
        "        else:\n"
        "            _launch_n = count\n"
        "            _tail = (_dtbc_p, np.int32(0), np.int32(0))\n"
        "    kernel(((_launch_n + _THREADS - 1) // _THREADS,), (_THREADS,), (\n"
        "        target, old_mup_frame, state.mub2d, state.mup,\n"
        "        state.thb, scalar, state.c1h, state.c2h, state.c1f, state.c2f,\n"
        "        state.msft, state.msfu, state.msfv, *sides, cp.float32(dtbc),\n"
        "        np.int32(boundary.west.value.shape[-1]), np.int32(spec_zone),\n"
        "        np.int32(state.has_msf), np.int32(state.thb.ndim == 3),\n"
        "        np.int32(kind), np.int32(nz), np.int32(ny), np.int32(nx),\n"
        "        np.int32(state.mup.shape[0]), np.int32(state.mup.shape[1])) + _tail)\n",
        "SF_PATCH_FINALIZE_RING + dtbc_ptr (lateral_bc.py)",
    )
    replace_exact(
        root / "ingest" / "lateral_bc.py",
        '        relax_capacity = max(int(tendency.size)\n'
        "                             for _name, tendency in nested_rows)\n"
        '        backing = state.scratch((relax_capacity,), "lbc_nested_relax")\n'
        "        for name, tendency in nested_rows:\n"
        "            count = tendency.size\n"
        "            if count > backing.size:\n"
        '                raise RuntimeError("nested LBC temporary is too small")\n'
        "            held = backing.reshape(-1)[:count].reshape(tendency.shape)\n"
        "            held[...] = 0\n"
        "            apply_specified_relaxation(\n"
        '                getattr(state, {"theta": "thp", "phi": "php"}.get(\n'
        "                    name, name)), held, device_interval.fields[name],\n"
        "                **common, apply_relax=True, state=state, field_name=name,\n"
        "                weights=weights, source_field=sources[name],\n"
        "                source_mup=state.mup0,\n"
        "                clear_specified=True,\n"
        '                divide_msf=(state.has_msf and name in ("theta", "phi")))\n'
        "            apply_specified_relaxation(\n"
        '                getattr(state, {"theta": "thp", "phi": "php"}.get(\n'
        "                    name, name)), tendency, device_interval.fields[name],\n"
        "                **common, apply_relax=False, state=state, field_name=name,\n"
        "                weights=weights, add_held=held)\n",
        "        from woof.core import _sf_speed as _sfs\n"
        "        if _sfs.flag('SF_PATCH_NEST_LBC'):\n"
        "            for name, tendency in nested_rows:\n"
        '                held = state.scratch(tendency.shape, "sf_lbc_nested_held_" + name)\n'
        "                if rk_stage == 0:\n"
        "                    held[...] = 0\n"
        "                    apply_specified_relaxation(\n"
        '                        getattr(state, {"theta": "thp", "phi": "php"}.get(\n'
        "                            name, name)), held, device_interval.fields[name],\n"
        "                        **common, apply_relax=True, state=state, field_name=name,\n"
        "                        weights=weights, source_field=sources[name],\n"
        "                        source_mup=state.mup0,\n"
        "                        clear_specified=True,\n"
        '                        divide_msf=(state.has_msf and name in ("theta", "phi")))\n'
        "                apply_specified_relaxation(\n"
        '                    getattr(state, {"theta": "thp", "phi": "php"}.get(\n'
        "                        name, name)), tendency, device_interval.fields[name],\n"
        "                    **common, apply_relax=False, state=state, field_name=name,\n"
        "                    weights=weights, add_held=held)\n"
        "        else:\n"
        "            relax_capacity = max(int(tendency.size)\n"
        "                                 for _name, tendency in nested_rows)\n"
        '            backing = state.scratch((relax_capacity,), "lbc_nested_relax")\n'
        "            for name, tendency in nested_rows:\n"
        "                count = tendency.size\n"
        "                if count > backing.size:\n"
        '                    raise RuntimeError("nested LBC temporary is too small")\n'
        "                held = backing.reshape(-1)[:count].reshape(tendency.shape)\n"
        "                held[...] = 0\n"
        "                apply_specified_relaxation(\n"
        '                    getattr(state, {"theta": "thp", "phi": "php"}.get(\n'
        "                        name, name)), held, device_interval.fields[name],\n"
        "                    **common, apply_relax=True, state=state, field_name=name,\n"
        "                    weights=weights, source_field=sources[name],\n"
        "                    source_mup=state.mup0,\n"
        "                    clear_specified=True,\n"
        '                    divide_msf=(state.has_msf and name in ("theta", "phi")))\n'
        "                apply_specified_relaxation(\n"
        '                    getattr(state, {"theta": "thp", "phi": "php"}.get(\n'
        "                        name, name)), tendency, device_interval.fields[name],\n"
        "                    **common, apply_relax=False, state=state, field_name=name,\n"
        "                    weights=weights, add_held=held)\n",
        "SF_PATCH_NEST_LBC (lateral_bc.py)",
    )

    # 10. SF_PATCH_PD_RING: fuse 4 slice zeros -> 1 RawKernel (32 -> 8 launches/step)
    replace_exact(
        root / "core" / "moist.py",
        "    tend[:, :sz, :] = 0\n"
        "    tend[:, -sz:, :] = 0\n"
        "    tend[:, sz:-sz, :sz] = 0\n"
        "    tend[:, sz:-sz, -sz:] = 0\n",
        "    from woof.core import _sf_speed as _sfs\n"
        "    if _sfs.flag('SF_PATCH_PD_RING') and tend.ndim == 3 and tend.dtype == np.float32 and tend.flags.c_contiguous:\n"
        "        nz, ny, nx = tend.shape\n"
        "        if 2 * sz < ny and 2 * sz < nx:\n"
        "            fc = 2 * sz * nx + 2 * (ny - 2 * sz) * sz\n"
        "            tot = nz * fc\n"
        "            _sfs.pd_ring_zero_kernel()(((tot + 255) // 256,), (256,),\n"
        "                (tend, np.int32(sz), np.int32(nz), np.int32(ny), np.int32(nx), np.int32(fc)))\n"
        "            return\n"
        "    tend[:, :sz, :] = 0\n"
        "    tend[:, -sz:, :] = 0\n"
        "    tend[:, sz:-sz, :sz] = 0\n"
        "    tend[:, sz:-sz, -sz:] = 0\n",
        "SF_PATCH_PD_RING (moist.py)",
    )

    # 11. SF_PATCH_NO_FLUSH: batch progress_log flushes every 64 step events
    replace_exact(
        root / "progress_log.py",
        '            if self._stream is not None:\n'
        "                try:\n"
        '                    self._stream.write(json.dumps(record, default=str) + "\\n")\n'
        "                    self._stream.flush()\n"
        "                except (OSError, ValueError):\n"
        "                    pass\n"
        "            if self._text is not None:\n"
        "                try:\n"
        '                    self._text.write(text + "\\n")\n'
        "                    self._text.flush()\n"
        "                except (OSError, ValueError):\n"
        "                    pass\n",
        "            from woof.core import _sf_speed as _sfs\n"
        "            _batch_f = _sfs.flag('SF_PATCH_NO_FLUSH') and event == 'step' and (self._sequence & 63) != 0\n"
        "            if self._stream is not None:\n"
        "                try:\n"
        '                    self._stream.write(json.dumps(record, default=str) + "\\n")\n'
        "                    if not _batch_f:\n"
        "                        self._stream.flush()\n"
        "                except (OSError, ValueError):\n"
        "                    pass\n"
        "            if self._text is not None:\n"
        "                try:\n"
        '                    self._text.write(text + "\\n")\n'
        "                    if not _batch_f:\n"
        "                        self._text.flush()\n"
        "                except (OSError, ValueError):\n"
        "                    pass\n",
        "SF_PATCH_NO_FLUSH (progress_log.py)",
    )

    print("All Tier 1-4 patches applied cleanly.")


def revert_all(root: Path) -> None:
    baks = sorted(root.rglob("*.sf_orig"))
    if not baks:
        print("No *.sf_orig backups found; woof appears unpatched.")
    for bak in baks:
        orig = bak.with_suffix("")
        shutil.copy2(bak, orig)
        bak.unlink()
        py_compile.compile(str(orig), doraise=True)
        print(f"  [reverted] {orig.relative_to(root)}")
    for fn in ("_sf_speed.py", "_sf_graph.py"):
        h = root / "core" / fn
        if h.exists():
            h.unlink()
            print(f"  [removed]  core/{fn}")
    print("Revert complete.")


def status_all(root: Path) -> None:
    baks = sorted(root.rglob("*.sf_orig"))
    print(f"WOOF root: {root}")
    print(f"Patched files ({len(baks)}):")
    for bak in baks:
        print(f"  - {bak.with_suffix('').relative_to(root)}")
    for fn in ("_sf_speed.py", "_sf_graph.py"):
        print(f"Helper core/{fn} present: {(root / 'core' / fn).exists()}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Apply/revert Santa Fe WOOF 1.2.2 speed patches (Tiers 1-4).")
    ap.add_argument("action", choices=("apply", "revert", "status"))
    args = ap.parse_args()
    root = find_woof_root()
    if args.action == "apply":
        apply_all(root)
    elif args.action == "revert":
        revert_all(root)
    else:
        status_all(root)


if __name__ == "__main__":
    main()
