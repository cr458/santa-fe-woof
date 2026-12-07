"""Resolve --physics-choices JSON for an overnight variant from `woof physics-catalog --json`.

    python3 pick_choices.py physics_catalog.json {mynn|myj|urban}

Prints the JSON object; exits 1 (listing what the catalog offers) if a scheme can't be found.
"""
import json
import sys

cat = json.load(open(sys.argv[1]))
want = sys.argv[2]
fams = {f["id"]: f for f in cat.get("families", [])}


def find(family, *needles):
    f = fams.get(family)
    if not f:
        return None
    for s in f.get("schemes", []):  # an exact id/choice match wins (so "bep" never picks "bep-bem")
        if s.get("implemented") is not False and len(needles) == 1 and needles[0] in (s.get("id"), s.get("choice")):
            return s.get("choice") or s.get("id")
    for s in f.get("schemes", []):
        if s.get("implemented") is False:
            continue
        text = " ".join(str(s.get(k, "")) for k in ("id", "choice", "label")).lower()
        if all(n in text for n in needles):
            return s.get("choice") or s.get("id")
    return None


plan = {"mynn": [("pbl", ("mynn",)), ("surface_layer", ("mynn",))],
        "myj": [("pbl", ("myj",)), ("surface_layer", ("eta",))],
        "urban": [("urban", ("slucm",))],
        "bep": [("urban", ("bep",))]}[want]
out, missing = {}, []
for fam, needles in plan:
    sid = find(fam, *needles)
    (out.__setitem__(fam, sid) if sid else missing.append(f"{fam}:{'/'.join(needles)}"))
if missing:
    for fam, _ in plan:
        f = fams.get(fam, {})
        print(fam, "offers:", [(s.get("choice"), s.get("label")) for s in f.get("schemes", [])], file=sys.stderr)
    print("missing", missing, file=sys.stderr)
    sys.exit(1)
print(json.dumps(out))
