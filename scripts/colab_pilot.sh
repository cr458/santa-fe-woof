#!/usr/bin/env bash
# Phase 0 pilot on a Colab L4: install WOOF, check the card, run a 6 h 1 km forecast over the Santa Fe box, time it.
# Usage on the VM: bash /content/colab_pilot.sh 6h   (then, if timing allows: bash /content/colab_pilot.sh 24h)
set -uo pipefail
STAGE=${1:-6h}
cd /content
log(){ echo "[$(date -u +%H:%M:%S)] $*"; }
if [ "$STAGE" = "6h" ]; then
  log "machine"; nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv; nproc; free -g | head -2; df -h /content | tail -1
  log "install"
  if command -v uv >/dev/null; then uv venv -q /content/woof-env --python python3 && uv pip install -q --python /content/woof-env/bin/python 'recast-woof[all-cu12]'
  else python3 -m venv /content/woof-env && /content/woof-env/bin/pip install -q 'recast-woof[all-cu12]'; fi || { log "INSTALL_FAILED"; exit 1; }
  . /content/woof-env/bin/activate
  woof --version
  log "fetch-tables"; time woof fetch-tables || { log "TABLES_FAILED"; exit 1; }
  log "fetch-geog"; time woof fetch-geog --datasets wrf || { log "GEOG_FAILED"; exit 1; }
  log "doctor"; woof doctor || log "doctor reported problems (see above)"
  CYCLE=latest; HOURS=6
else
  . /content/woof-env/bin/activate
  CYCLE=${CYCLE:-2026-12-05T18}; HOURS=24
fi
TOML=/content/sf1km_${STAGE}.toml
log "domain ($STAGE, cycle $CYCLE)"
woof domain --polygon /content/sf_1km_box.geojson --buffer-km 0 --root-dx 1 --source hrrr --cycle "$CYCLE" \
  --hours "$HOURS" --card 24gb --out "$TOML" --name "santa-fe-1km-$STAGE" || { log "DOMAIN_FAILED"; exit 1; }
log "check"; woof check "$TOML" || { log "CHECK_FAILED"; exit 1; }
log "dry-run"; woof go "$TOML" --dry-run || { log "DRYRUN_FAILED"; exit 1; }
log "go"; START=$(date +%s)
( while sleep 60; do nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv,noheader; done ) > /content/gpu_${STAGE}.log 2>&1 &
MON=$!
woof go "$TOML"; RC=$?
kill $MON 2>/dev/null
log "go exit $RC after $(( $(date +%s) - START )) s"
[ $RC -eq 0 ] && log "PILOT_${STAGE}_DONE" || log "GO_FAILED"
