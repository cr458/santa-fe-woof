"""Patch an emitted WOOF experiment TOML (and, where needed, the namelists WOOF wrote beside it) for an overnight variant.

    python3 patch_toml.py FILE.toml [MODE[,MODE...]]

stdland  [static.highres] keeps the 30 m Copernicus terrain but the standard 30-arc-second land cover and soil.
nlcd     [static.highres] with Annual NLCD 30 m land cover (US).
bep      the BEP multi-layer urban canopy: sf_urban_physics = 2 in the TOML [shared] table AND in the emitted
         namelists, which the HRRR route checks against the TOML.
lcz      use_wudapt_lcz = 1 (Local Climate Zone urban types), TOML and namelists.
nolcz    use_wudapt_lcz = 0, TOML and namelists (fallback when the LCZ tables are refused).
"""
import glob
import os
import re
import sys

path = sys.argv[1]
modes = [m for m in (sys.argv[2] if len(sys.argv) > 2 else "").split(",") if m]
s = open(path).read()
stem = path[:-5] if path.endswith(".toml") else path
NAMELISTS = glob.glob(stem + ".namelist.input") + glob.glob(stem + ".stock.namelist.input")
CACHE = 'cache_root = "/workspace/highres-cache"\n'


def highres_block(block):
    global s
    if re.search(r"^\[static\.highres\]", s, re.M):
        s = re.sub(r"^\[static\.highres\]\n(?:(?!\[).*\n)*", block, s, flags=re.M)
    else:
        s = s.rstrip("\n") + "\n\n" + block


def set_toml_shared(key, value, after="sf_urban_physics"):
    global s
    if re.search(r"^" + key + r"\s*=", s, re.M):
        s = re.sub(r"^" + key + r"\s*=.*$", f"{key} = {value}", s, flags=re.M)
    else:
        s, n = re.subn(r"^(" + after + r"\s*=.*)$", r"\1" + f"\n{key} = {value}", s, count=1, flags=re.M)
        if not n:
            sys.exit(f"could not place {key} in the TOML")


def set_namelist(key, value, after=None):
    for f in NAMELISTS:
        t = open(f).read()
        m = re.search(r"^(\s*)" + key + r"\s*=\s*([^\n]*)$", t, re.M)
        ref = m or (re.search(r"^(\s*)" + after + r"\s*=\s*([^\n]*)$", t, re.M) if after else None)
        if not ref:
            sys.exit(f"{f}: neither {key} nor {after} found")
        n = len([x for x in ref.group(2).split(",") if x.strip()])
        line = f"{ref.group(1)}{key:<36}= " + ", ".join([str(value)] * n) + ","
        t = t.replace(m.group(0), line) if m else t.replace(ref.group(0), ref.group(0) + "\n" + line)
        open(f, "w").write(t)
        print("namelist", os.path.basename(f), key, "=", value)


for mode in modes:
    if mode == "stdland":
        highres_block('[static.highres]\nenabled = true\nfields = "terrain"\n' + CACHE)
    elif mode == "nlcd":
        highres_block('[static.highres]\nenabled = true\nfields = "all"\nlandcover_source = "annual-nlcd"\n' + CACHE)
    elif mode == "bep":
        set_toml_shared("sf_urban_physics", 2, after="sf_surface_physics")
        set_namelist("sf_urban_physics", 2)
    elif mode == "lcz":
        set_toml_shared("use_wudapt_lcz", 1)
        set_namelist("use_wudapt_lcz", 1, after="sf_urban_physics")
    elif mode == "nolcz":
        set_toml_shared("use_wudapt_lcz", 0)
        set_namelist("use_wudapt_lcz", 0, after="sf_urban_physics")
    elif mode == "hist5":
        # output every 15 min on d01 and every 5 min on d02: the two [[domain]] blocks in order, and the namelists
        if len(re.findall(r"^history_interval_s\s*=", s, re.M)) != 2:
            sys.exit("hist5: expected exactly two history_interval_s lines in the TOML")
        vals = iter(["900.0", "300.0"])
        s = re.sub(r"^history_interval_s\s*=.*$", lambda m: f"history_interval_s = {next(vals)}", s, flags=re.M)
        for f in NAMELISTS:
            t, n = re.subn(r"^(\s*history_interval_s\s*=\s*)[^\n]*$", r"\g<1>900, 300,", open(f).read(), flags=re.M)
            if n != 1:
                sys.exit(f"{f}: history_interval_s not found once")
            open(f, "w").write(t)
            print("namelist", os.path.basename(f), "history_interval_s = 900, 300")
    else:
        sys.exit(f"unknown patch {mode}")
open(path, "w").write(s)
print("patched", ",".join(modes) or "(none)", "| namelists:", [os.path.basename(f) for f in NAMELISTS])
