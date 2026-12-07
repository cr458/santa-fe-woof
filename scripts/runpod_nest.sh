#!/usr/bin/env bash
# Timed RunPod test of the Santa Fe 1 km + 333 m nest: same cycle (HRRR 00Z 6 Dec) and domain as the Colab L4 retry.
# Usage: bash runpod_nest.sh [physics-profile]
set -uo pipefail
PROF=${1:-thompson-mp28-mynn-gsd41-mynn-ruc-rrtmg-legacy-v1}
# the container sees 256 host cores but its cgroup quota is ~31 CPUs; size every pool to the quota
export PYTHON_CPU_COUNT=32 OMP_NUM_THREADS=32 RAYON_NUM_THREADS=32 MKL_NUM_THREADS=32 OPENBLAS_NUM_THREADS=32 NUMBA_NUM_THREADS=32
W=/workspace; mkdir -p $W; cd $W
log(){ echo "[$(date -u +%H:%M:%S)] $*"; }
T0=$(date +%s)
log "machine"; nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv; echo "nproc $(nproc)"; free -g | head -2; df -h $W | tail -1
log "install"
command -v uv >/dev/null || pip install -q uv || pip install -q --break-system-packages uv || { curl -LsSf https://astral.sh/uv/install.sh | sh && export PATH=$HOME/.local/bin:$PATH; }
command -v uv >/dev/null || { log INSTALL_FAILED; exit 1; }
uv venv -q $W/woof-env --python 3.13 && uv pip install -q --python $W/woof-env/bin/python 'recast-woof[all-cu12]==1.2.2' || { log INSTALL_FAILED; exit 1; }
. $W/woof-env/bin/activate; woof --version
woof fetch-tables && woof fetch-tables --wif && woof fetch-geog --datasets wrf || { log SETUP_FAILED; exit 1; }
log "setup done after $(( $(date +%s) - T0 )) s"
( while sleep 60; do echo "$(date -u +%H:%M) $(nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv,noheader)"; done ) > $W/gpu_rp.log 2>&1 &
MON=$!
woof domain --polygon $W/sf_nest333_box.geojson --buffer-km 50,0 --root-dx 1 --chain 3 --source hrrr --cycle 2026-12-06T00 \
  --hours 15 --card 24gb --physics-profile "$PROF" --out $W/sf_nest_rp.toml --name sf-nest-rp || { log DOMAIN_FAILED; exit 1; }
woof check $W/sf_nest_rp.toml || { log CHECK_FAILED; exit 1; }
log "go ($PROF)"; S=$(date +%s)
woof go $W/sf_nest_rp.toml --products none; RC=$?
kill $MON 2>/dev/null
log "go exit $RC after $(( $(date +%s) - S )) s; total $(( $(date +%s) - T0 )) s"
[ $RC -eq 0 ] && log "NEST_DONE" || log "GO_FAILED"
log "END"
