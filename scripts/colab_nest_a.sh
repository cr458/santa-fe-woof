#!/usr/bin/env bash
# Retry of the 1 km + 333 m Santa Fe nest (first try failed: RUC "transp must be finite" ~2 h in,
# under the chain route's default thompson-mp8-mynn-mynn-ruc-rte-rrtmgp-implemented-unverified-v1).
# A: same domain and the same HRRR 00Z 6 Dec cycle, forcing the HRRR-shape suite the 48 h pilot ran cleanly.
# B (only if A dies on a non-finite field): the Noah/YSU suite, which avoids RUC entirely.
set -uo pipefail
cd /content
log(){ echo "[$(date -u +%H:%M:%S)] $*"; }
log "machine"; nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv; nproc
log "install"
uv venv -q /content/woof-env --python python3 && uv pip install -q --python /content/woof-env/bin/python 'recast-woof[all-cu12]==1.2.2' || { log INSTALL_FAILED; exit 1; }
. /content/woof-env/bin/activate; woof --version
woof fetch-tables || { log TABLES_FAILED; exit 1; }
woof fetch-tables --wif || { log WIF_FAILED; exit 1; }
woof fetch-geog --datasets wrf || { log GEOG_FAILED; exit 1; }

( while sleep 60; do echo "$(date -u +%H:%M) $(nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv,noheader)"; done ) > /content/gpu_nest.log 2>&1 &
MON=$!

attempt(){  # $1 tag, $2 physics profile
  local tag=$1 prof=$2 toml=/content/sf_nest_$1.toml
  log "domain $tag ($prof)"
  woof domain --polygon /content/sf_nest333_box.geojson --buffer-km 50,0 --root-dx 1 --chain 3 --source hrrr --cycle 2026-12-06T00 \
    --hours 15 --card 24gb --physics-profile "$prof" --out "$toml" --name "sf-nest-$tag" || { log "DOMAIN_${tag}_FAILED"; return 2; }
  grep -m1 '^# PHYSICS' "$toml"
  woof check "$toml" || { log "CHECK_${tag}_FAILED"; return 2; }
  log "go $tag"; local start=$(date +%s)
  woof go "$toml" --products none 2>&1 | tee /content/go_$tag.log; local rc=${PIPESTATUS[0]}
  log "go $tag exit $rc after $(( $(date +%s) - start )) s"
  return $rc
}

attempt a thompson-mp28-mynn-gsd41-mynn-ruc-rrtmg-legacy-v1; RC=$?
if [ $RC -eq 0 ]; then log "NEST_DONE a"
elif [ $RC -ne 2 ] && grep -q -E 'must be finite|non-finite' /content/go_a.log; then
  log "A failed on a non-finite field; trying B"
  attempt b thompson-mp8-ysu-mm5-noah-rte-rrtmgp-v1 && log "NEST_DONE b" || log "GO_FAILED b"
else log "GO_FAILED a"; fi
kill $MON 2>/dev/null
log "END"
