#!/usr/bin/env bash
# One overnight physics test on a RunPod pod: the Santa Fe 1 km + 333 m nest, HRRR 00Z 6 Dec 2026, same domain as the
# 6 Dec runs. Usage: bash pod_run.sh TAG   (TAG selects the variant below). Results go to /workspace/out, served over
# HTTP on :8888 for the local orchestrator; the pod removes itself after a safety window if nobody collects them.
set -uo pipefail
TAG=$1
W=/workspace; OUT=$W/out; mkdir -p $OUT; cd $W
# size every thread pool to the container's CPU quota (pods see all host cores; the quota is what they get)
read Q P < /sys/fs/cgroup/cpu.max 2>/dev/null; if [ "${Q:-max}" != max ] && [ -n "${P:-}" ]; then NCPU=$(( (Q + P - 1) / P )); else NCPU=$(nproc); fi
export PYTHON_CPU_COUNT=$NCPU OMP_NUM_THREADS=$NCPU RAYON_NUM_THREADS=$NCPU MKL_NUM_THREADS=$NCPU OPENBLAS_NUM_THREADS=$NCPU NUMBA_NUM_THREADS=$NCPU
log(){ echo "[$(date -u +%H:%M:%S)] $*"; }
T0=$(date +%s)
B=thompson-mp8-ysu-mm5-noah-rte-rrtmgp-v1
H=thompson-mp28-mynn-gsd41-mynn-ruc-rrtmg-legacy-v1
HOURS=15; PROF=$B; CHOICES=""; PATCH=""; KEEP=""; CRASHFIND=0; DEXTRA=(); CYCLE=2026-12-06T00; FULL=0; BUF=50,0
case $TAG in
  t1-bref)    ;;                                                   # reference: physics B as run on 6 Dec
  t2-bmynn)   CHOICES=mynn ;;                                      # B with MYNN boundary and surface layer
  t3-bmyj)    CHOICES=myj ;;                                       # B with MYJ boundary layer and Eta surface layer
  t4-hrrrstd) PROF=$H; PATCH=stdland; KEEP="--keep-checkpoints 0" ;; # HRRR suite, standard land cover/soil on 333 m
  t5-crash)   PROF=$H; HOURS=3; KEEP="--keep-checkpoints 0"; CRASHFIND=1 ;;  # reproduce the RUC crash, then locate it
  t5-nosnow)  PROF=$H; HOURS=3; KEEP="--keep-checkpoints 0"; FULL=1; export WOOF_SNOW_ANALYSIS=off ;;  # t5 with the SNODAS start snow off (HRRR's own snow), 7 Dec
  t6-bstd)    PATCH=stdland ;;                                     # B with standard land cover/soil on 333 m
  t7-burban)  PATCH=bep,lcz ;;                                    # B + BEP urban canopy with LCZ urban types (TOML + namelists)
  t8-bnlcd)   PATCH=nlcd ;;                                       # B + Annual NLCD 30 m land cover (urban canopy not allowed on the nested HRRR route in WOOF 1.2.2)
  tor21)      CYCLE=2026-10-24T21; HOURS=6; PATCH=hist5; FULL=1; KEEP="--keep-checkpoints 0" ;;  # 24 Oct 2026 Santa Fe tornado case, physics B, all output kept
  tor23)      CYCLE=2026-10-24T23; HOURS=4; BUF=100,0; PATCH=hist5; FULL=1; KEEP="--keep-checkpoints 0" ;;  # tornado case from 5 pm MDT; parent grown so the storm starts inside it
  *) log "UNKNOWN_TAG $TAG"; exit 2 ;;
esac

# Serve results from the start, so the orchestrator can check the proxy path; and a safety timer that removes the pod.
( cd $OUT && python3 -m http.server 8888 --bind 0.0.0.0 > $W/http.log 2>&1 ) &
echo "pod $TAG started $(date -u)" > $OUT/hello.txt
( sleep 14400; echo "[safety] 4 h reached" >> $OUT/run.log; command -v runpodctl >/dev/null && [ -n "${RUNPOD_POD_ID:-}" ] && runpodctl remove pod "$RUNPOD_POD_ID" ) > /dev/null 2>&1 &

{
log "machine $TAG"; nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader; echo "nproc $(nproc) quota $(cat /sys/fs/cgroup/cpu.max 2>/dev/null) threads $NCPU"
echo "runpodctl: $(command -v runpodctl || echo none); RUNPOD_POD_ID set: ${RUNPOD_POD_ID:+yes}; RUNPOD_API_KEY set: ${RUNPOD_API_KEY:+yes}"
log "install"
command -v uv >/dev/null || pip install -q uv || pip install -q --break-system-packages uv
uv venv -q $W/woof-env --python 3.13 && uv pip install -q --python $W/woof-env/bin/python 'recast-woof[all-cu12]==1.2.2' || { log INSTALL_FAILED; log END; exit 1; }
. $W/woof-env/bin/activate; woof --version
woof fetch-tables && woof fetch-tables --wif && woof fetch-geog --datasets wrf || { log SETUP_FAILED; log END; exit 1; }
log "setup done after $(( $(date +%s) - T0 )) s"

# Physics choices: resolve the scheme ids from WOOF's own catalog so a wrong name fails here, not on the GPU.
CH_JSON=""
if [ -n "$CHOICES" ]; then
  woof physics-catalog --json > $OUT/physics_catalog.json 2> $OUT/physics_catalog.err
  CH_JSON=$(python3 $W/pick_choices.py $OUT/physics_catalog.json $CHOICES) || { log "CHOICES_FAILED $CHOICES"; cat $OUT/physics_catalog.err | tail -3; log END; exit 1; }
  log "physics choices: $CH_JSON"
fi
TOML=$W/sf_$TAG.toml
ARGS=(--polygon $W/sf_nest333_box.geojson --buffer-km $BUF --root-dx 1 --chain 3 --source hrrr --cycle $CYCLE
      --hours $HOURS --card 24gb --physics-profile $PROF --out $TOML --name sf-$TAG)
[ -n "$CH_JSON" ] && ARGS+=(--physics-choices "$CH_JSON")
[ ${#DEXTRA[@]} -gt 0 ] && ARGS+=("${DEXTRA[@]}")
woof domain "${ARGS[@]}" > $OUT/domain.log 2>&1; RC=$?
if [ $RC -ne 0 ] && [ -n "$CH_JSON" ]; then
  # Keep physics B as the base: emit the plain B experiment, then write the mix into it with the physics catalog.
  log "domain refused profile + choices; emitting $PROF and applying the choices with physics-catalog --into"; tail -5 $OUT/domain.log
  ARGS2=(); skip=0; for a in "${ARGS[@]}"; do if [ $skip = 1 ]; then skip=0; continue; fi; [ "$a" = "--physics-choices" ] && { skip=1; continue; }; ARGS2+=("$a"); done
  woof domain "${ARGS2[@]}" > $OUT/domain.log 2>&1 || { log DOMAIN_FAILED; tail -20 $OUT/domain.log; log END; exit 1; }
  woof physics-catalog --check "$CH_JSON" --into $TOML --out $W/sf_${TAG}_mix.toml > $OUT/into.log 2>&1 || { log INTO_FAILED; tail -20 $OUT/into.log; log END; exit 1; }
  TOML=$W/sf_${TAG}_mix.toml
elif [ $RC -ne 0 ]; then log DOMAIN_FAILED; tail -20 $OUT/domain.log; log END; exit 1; fi
python3 $W/patch_toml.py $TOML "$PATCH" || { log PATCH_FAILED; log END; exit 1; }
grep -E '^# PHYSICS|^(bl_pbl_physics|sf_sfclay_physics|sf_surface_physics|sf_urban_physics|use_wudapt_lcz|mp_physics|num_land_cat) ' $TOML
cp $TOML $OUT/; cp ${TOML%.toml}*.namelist.input $OUT/ 2>/dev/null
if ! woof check $TOML > $OUT/check.log 2>&1; then
  if [[ "$PATCH" == *lcz* ]]; then
    log "check refused the LCZ urban tables; retrying the urban canopy with WRF's three default urban types"; tail -8 $OUT/check.log
    python3 $W/patch_toml.py $TOML nolcz; cp $TOML $OUT/
    woof check $TOML > $OUT/check.log 2>&1 || { log CHECK_FAILED; tail -25 $OUT/check.log; log END; exit 1; }
  elif [[ "$PATCH" == *hist5* ]]; then
    log "check refused the 5-min output; re-emitting with WOOF's default output intervals"; tail -8 $OUT/check.log; cp $OUT/check.log $OUT/check_hist5_refused.log
    rm -f ${TOML%.toml}.*; woof domain "${ARGS[@]}" > $OUT/domain.log 2>&1 || { log DOMAIN_FAILED; log END; exit 1; }
    PATCH=""; cp $TOML $OUT/; woof check $TOML > $OUT/check.log 2>&1 || { log CHECK_FAILED; tail -25 $OUT/check.log; log END; exit 1; }
  else log CHECK_FAILED; tail -25 $OUT/check.log; log END; exit 1; fi
fi

( while sleep 60; do echo "$(date -u +%H:%M) $(nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv,noheader)"; done ) > $OUT/gpu.log 2>&1 &
MON=$!
log "go $TAG ($PROF)"; S=$(date +%s)
woof go $TOML --products none $KEEP > $OUT/go.log 2>&1; RC=$?
kill $MON 2>/dev/null
log "go exit $RC after $(( $(date +%s) - S )) s; total $(( $(date +%s) - T0 )) s"
if [ $RC -ne 0 ] && [[ "$PATCH" == *hist5* ]] && cat $OUT/go.log $(ls -d $W/sf_$TAG-go/run-* 2>/dev/null | tail -1)/launch.log 2>/dev/null | grep -qiE "outside the certified|history_interval"; then
  log "go refused the 5-min output; re-emitting with WOOF's default output intervals"; cat $OUT/go.log | grep -iE "outside the certified|history_interval" | tail -3
  cp $OUT/go.log $OUT/go_hist5_refused.log
  rm -f ${TOML%.toml}.*; woof domain "${ARGS[@]}" > $OUT/domain.log 2>&1 && woof check $TOML > $OUT/check.log 2>&1 || { log CHECK_FAILED; log END; exit 1; }
  PATCH=""; cp $TOML $OUT/; S=$(date +%s); woof go $TOML --products none $KEEP > $OUT/go.log 2>&1; RC=$?
  log "go (default output) exit $RC after $(( $(date +%s) - S )) s"
fi
RUN=$(ls -d $W/sf_$TAG-go/run-* 2>/dev/null | tail -1)
[ -n "$RUN" ] && cp $RUN/launch.log $OUT/launch.log 2>/dev/null
[ -n "$RUN" ] && find $RUN -maxdepth 3 \( -name 'namelist*' -o -name '*.json' \) -size -2M -exec cp {} $OUT/ \; 2>/dev/null
tail -40 $OUT/go.log | grep -E 'must be finite|Error|FAIL|SUCCESS' | tail -5

if [ $CRASHFIND = 1 ]; then
  log "crash finder: checkpoints"; find $W/sf_$TAG-go -name 'gpuwmrst_*' | sort | tee $OUT/checkpoints.txt
  CK=$(find $W/sf_$TAG-go -name 'gpuwmrst_d01_*' | sort | tail -1)
  if [ -n "$CK" ]; then
    # Replay from the newest checkpoint before the crash with per-step health diagnostics (woof go --restart).
    log "replay: woof go --restart $(basename $CK) --health-debug"
    timeout 2400 woof go $TOML --restart "$CK" --products none --health-debug > $OUT/resume_health.log 2>&1; RC2=$?
    if [ $RC2 = 2 ]; then
      PREP=$(ls -d $RUN/chain/*prep* 2>/dev/null | head -1)
      log "replay refused (exit 2); retrying with --prepared-root $PREP --wps-namelist $W/sf_$TAG.namelist.wps"
      timeout 2400 woof go $TOML --restart "$CK" --prepared-root "$PREP" --wps-namelist $W/sf_$TAG.namelist.wps --products none --health-debug > $OUT/resume_health.log 2>&1; RC2=$?
    fi
    log "replay exit $RC2"
    find $W/sf_$TAG-go -newer $OUT/checkpoints.txt -type f \( -iname '*health*' -o -name 'launch.log' \) -size -200M -exec sh -c 'cp "$1" "'$OUT'/replay_$(basename "$(dirname "$1")")_$(basename "$1")"' _ {} \; 2>/dev/null
    grep -h -n -i -E 'finite|nan|health|column|cell|i=|j=' $OUT/resume_health.log $OUT/replay_*health* 2>/dev/null | tail -60 > $OUT/resume_health_hits.txt
  else log "no checkpoint found"; fi
fi

log "extract"
[ -n "$RUN" ] && $W/woof-env/bin/python $W/extract_diag.py "$RUN" $OUT $TAG > $OUT/extract.log 2>&1; log "extract exit $?"; tail -6 $OUT/extract.log
if [ $FULL = 1 ]; then
  log "pack: every netCDF output, compressed losslessly"; $W/woof-env/bin/python $W/pack_full.py $W/sf_$TAG-go $OUT > $OUT/pack.log 2>&1; log "pack exit $?"; tail -2 $OUT/pack.log
fi
ls -la $OUT > $OUT/manifest.txt
log "RESULTS_READY"
log END
} > $OUT/run.log 2>&1

# Keep serving for up to 90 min so the orchestrator can collect, then remove the pod (if the CLI and pod id exist).
sleep 5400
command -v runpodctl >/dev/null && [ -n "${RUNPOD_POD_ID:-}" ] && runpodctl remove pod "$RUNPOD_POD_ID"
