#!/usr/bin/env bash
# Phase 0 stage 2 on the Colab L4: stage the WIF aerosol climatology (Thompson mp28 warning in stage 1),
# then a full 48 h 1 km forecast from the 18Z HRRR, timed, and a compact surface-field extract for our own maps.
set -uo pipefail
cd /content; . /content/woof-env/bin/activate
log(){ echo "[$(date -u +%H:%M:%S)] $*"; }
log "fetch-tables --wif"; woof fetch-tables --wif || log "WIF_FETCH_FAILED (continuing with warning)"
TOML=/content/sf1km_48h.toml
log "domain 48h cycle 2026-12-05T18"
woof domain --polygon /content/sf_1km_box.geojson --buffer-km 0 --root-dx 1 --source hrrr --cycle 2026-12-05T18 \
  --hours 48 --card 24gb --out "$TOML" --name santa-fe-1km-48h || { log "DOMAIN_FAILED"; exit 1; }
woof check "$TOML" || { log "CHECK_FAILED"; exit 1; }
log "go"; START=$(date +%s)
( while sleep 60; do echo "$(date -u +%H:%M) $(nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv,noheader)"; done ) > /content/gpu_48h.log 2>&1 &
MON=$!
woof go "$TOML"; RC=$?
kill $MON 2>/dev/null
log "go exit $RC after $(( $(date +%s) - START )) s"
[ $RC -eq 0 ] && log "PILOT_48h_DONE" || log "GO_FAILED"
