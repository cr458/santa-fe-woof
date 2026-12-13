#!/usr/bin/env python3
"""Patch installed WOOF `tools/hrrr_single_domain_benchmark.py` so `d01` prepared
caches pass `land_state_context(...)` into `resolve_prepared_noah_surface(...)`,
enabling SNODAS observed snow analysis on `d01` (matching `d02`).

Subcommands:
  apply   Save `.sf_orig` once and patch all 3 `d01` prepared-cache call sites (idempotent).
  check   Exit 0 if patched or fixed upstream; exit 1 if unpatched.
  revert  Restore `tools/hrrr_single_domain_benchmark.py` from `.sf_orig`.
"""
from __future__ import annotations

import argparse
import importlib.util
import py_compile
import re
import shutil
import sys
from pathlib import Path

MARKER = "# SF_PATCH_D01_SNODAS"

_REPLACEMENTS: tuple[tuple[str, str, str], ...] = (
    (
        "_write_chained_head",
        "    root_surface = resolve_prepared_noah_surface(\n"
        "        root_met, dc.run, static, soil_mesh=soil_mesh)",
        f"    {MARKER}\n"
        "    from woof.ingest.land_state import land_state_context as _sf_land_state_context\n"
        "    root_surface = resolve_prepared_noah_surface(\n"
        "        root_met, dc.run, static, soil_mesh=soil_mesh,\n"
        "        land_state=_sf_land_state_context(grid, initial_snapshot.valid_time))",
    ),
    (
        "_write_posted_head",
        "    root_surface = resolve_prepared_noah_surface(\n"
        "        root_met, dc.run, static, soil_mesh=soil_mesh, surface=reused_surface)",
        f"    {MARKER}\n"
        "    from woof.ingest.land_state import land_state_context as _sf_land_state_context\n"
        "    root_surface = resolve_prepared_noah_surface(\n"
        "        root_met, dc.run, static, soil_mesh=soil_mesh, surface=reused_surface,\n"
        "        land_state=(None if reused_surface is not None\n"
        "                    else _sf_land_state_context(grid, initial_snapshot.valid_time)))",
    ),
    (
        "one-shot prepared_cache",
        "            root_surface = resolve_prepared_noah_surface(\n"
        "                root_met, dc.run, static, soil_mesh=soil_mesh)",
        f"            {MARKER}\n"
        "            from woof.ingest.land_state import land_state_context as _sf_land_state_context\n"
        "            root_surface = resolve_prepared_noah_surface(\n"
        "                root_met, dc.run, static, soil_mesh=soil_mesh,\n"
        "                land_state=_sf_land_state_context(grid, initial_snapshot.valid_time))",
    ),
)


def _find_target() -> Path:
    """Locate `tools/hrrr_single_domain_benchmark.py` in the active Python env."""
    spec = importlib.util.find_spec("tools.hrrr_single_domain_benchmark")
    if spec is None or not spec.origin:
        raise RuntimeError(
            "Could not locate `tools.hrrr_single_domain_benchmark` in active Python environment"
        )
    target = Path(spec.origin).resolve()
    if not target.is_file():
        raise FileNotFoundError(f"Target file does not exist: {target}")
    return target


def _all_calls_have_land_state(src: str) -> bool:
    """Return True if at least one `resolve_prepared_noah_surface(` call exists and all pass `land_state=`."""
    matches = list(re.finditer(r"(?<!def )\bresolve_prepared_noah_surface\s*\(", src))
    if not matches:
        return False
    for m in matches:
        depth = 0
        end = m.end() - 1
        for i in range(end, len(src)):
            ch = src[i]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break
        if "land_state=" not in src[m.start():end]:
            return False
    return True


def _status(src: str) -> str:
    if MARKER in src:
        return "patched"
    if _all_calls_have_land_state(src):
        return "upstream_fixed"
    return "unpatched"


def cmd_check(target: Path) -> int:
    st = _status(target.read_text(encoding="utf-8"))
    print(f"patch_woof_d01_snodas: {st} ({target})")
    return 0 if st in ("patched", "upstream_fixed") else 1


def cmd_apply(target: Path) -> int:
    src = target.read_text(encoding="utf-8")
    st = _status(src)
    if st in ("patched", "upstream_fixed"):
        print(f"patch_woof_d01_snodas: already {st} ({target})")
        return 0

    for label, old, _ in _REPLACEMENTS:
        cnt = src.count(old)
        if cnt != 1:
            raise RuntimeError(
                f"Expected exact count=1 for {label} call site in {target}, found {cnt}"
            )

    patched = src
    for label, old, new in _REPLACEMENTS:
        patched = patched.replace(old, new, 1)

    if not _all_calls_have_land_state(patched):
        raise RuntimeError(f"Verification failed after patching {target}: a call still lacks land_state=")

    backup = target.with_name(target.name + ".sf_orig")
    if not backup.exists():
        shutil.copy2(target, backup)
    target.write_text(patched, encoding="utf-8")
    py_compile.compile(str(target), doraise=True)
    print(f"patch_woof_d01_snodas: applied 3/3 d01 SNODAS call sites ({target})")
    return 0


def cmd_revert(target: Path) -> int:
    backup = target.with_name(target.name + ".sf_orig")
    if not backup.exists():
        print(f"patch_woof_d01_snodas: no backup at {backup}")
        return 0
    shutil.copy2(backup, target)
    py_compile.compile(str(target), doraise=True)
    print(f"patch_woof_d01_snodas: reverted from {backup}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Patch d01 SNODAS land_state in WOOF CPU prep.")
    ap.add_argument("action", choices=("apply", "check", "revert"))
    args = ap.parse_args(argv)
    target = _find_target()
    if args.action == "check":
        return cmd_check(target)
    if args.action == "apply":
        return cmd_apply(target)
    return cmd_revert(target)


if __name__ == "__main__":
    sys.exit(main())
