#!/usr/bin/env bash
# Single high-resolution test: 1 km parent (50 km around the nest box) + 333 m nest over Santa Fe, ~15 h from the latest HRRR.
set -uo pipefail
cd /content
log(){ echo "[$(date -u +%H:%M:%S)] $*"; }
log "machine"; nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv; nproc
log "install"
uv venv -q /content/woof-env --python python3 && uv pip install -q --python /content/woof-env/bin/python 'recast-woof[all-cu12]==1.2.2' || { log INSTALL_FAILED; exit 1; }
. /content/woof-env/bin/activate; woof --version
woof fetch-tables || { log TABLES_FAILED; exit 1; }
woof fetch-tables --wif || log "WIF fetch failed"
woof fetch-geog --datasets wrf || { log GEOG_FAILED; exit 1; }
log "domain"
woof domain --polygon /content/sf_nest333_box.geojson --buffer-km 50,0 --root-dx 1 --chain 3 --source hrrr --cycle latest \
  --hours 15 --card 24gb --out /content/sf_nest.toml --name sf-1km-333m || { log DOMAIN_FAILED; exit 1; }
woof check /content/sf_nest.toml || { log CHECK_FAILED; exit 1; }
log "go"; START=$(date +%s)
( while sleep 60; do echo "$(date -u +%H:%M) $(nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv,noheader)"; done ) > /content/gpu_nest.log 2>&1 &
MON=$!
woof go /content/sf_nest.toml --products none; RC=$?
kill $MON 2>/dev/null
log "go exit $RC after $(( $(date +%s) - START )) s"
[ $RC -eq 0 ] && log "NEST_DONE" || log "GO_FAILED"
