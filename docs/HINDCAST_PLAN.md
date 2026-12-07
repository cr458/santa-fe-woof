# Hindcasts at scale, verification and local post-processing: scope

6 December 2026. Nothing here has run yet. The costs come from the Phase 0 pilot (pilot/pilot_48h_timings.json).

## Question

- Does WOOF at 1 km beat HRRR at local stations?
- Does a local correction built on WOOF beat NBM, the calibrated blend?

The decisive test is a local correction trained on NBM + HRRR, against the same correction with WOOF added.

## What a run costs (measured on the Colab L4, 2.73 CU/h)

| Run | End to end, as run in the pilot | GPU busy | If preparation overlaps the GPU |
|---|---|---|---|
| 48 h | 60 min (2.7 CU) | 42 min | ~42-48 min, ~2.0 CU |
| 24 h | ~30 min (est.) | ~21 min | ~21-25 min, ~1.0-1.1 CU |

- The pilot left the GPU idle for the first 16 minutes while the CPU downloaded HRRR and built the start state.
- The fix is a two-stage pipeline on each machine. `woof go --prepare-only` builds the next run's inputs on the
  CPU while the GPU integrates the current one. WOOF's prepared bundles are portable, so this is supported.
- Drop WOOF's own map rendering for hindcasts: thousands of PNGs we don't use.
- Keep only an hourly surface-field extract, about 20 MB per run in float16, plus the station series.

**100 CU (~$10) buys about 90 one-day runs or about 45 two-day runs.** Storms cost about 20% more per step than
calm days (WOOF's own numbers), so plan on the lower end.

## Batching and parallelism

- **Queue:** a manifest of runs (`hindcast/queue.jsonl`: cycle, length, status, attempts). An orchestrator on this
  workstation hands runs to Colab workers and pulls results back. This is the pattern the pilot used
  (`colab exec` + background job + poll + download), made into a loop.
- **Worker on each Colab L4 session:**
  1. Install WOOF 1.2.2 with the `all-cu12` extra, pinned. That takes ~3 min, plus the 2.4 GB geography download.
  2. Prepare cycle n+1 on the CPU while forecasting cycle n on the GPU.
  3. Extract stations and surface fields.
  4. Write `done/<cycle>.npz`.
- **Orchestrator:** pulls results, checks them (48 frames, no NaNs, sane ranges), marks them done, re-queues
  failures (two tries), and stops idle sessions. Results go to this workstation and are copied to a GCS bucket.
- **Several sessions in parallel:** Colab's limit on simultaneous GPU sessions for this account is unknown. Test with
  two at the start. Sessions die after ~12-24 h, so the orchestrator must re-create them and resume the queue
  (claim, release on failure).
- **Wall time:** ~90 one-day runs at ~23 min is ~35 GPU-hours. That's about 1.5 days on one session, or under a day
  on two or three.
- **Faster alternative:** H100s by the minute (SF Compute, as for Aeromancy). Many runs in parallel, no session
  babysitting, and probably 3-4x faster per run (unmeasured). Price one run there before choosing.
- **Not here:** WOOF's data preparation on this workstation. 56 cores would make it fast, but the disk has only
  15 GB free and WOOF needs 26 GB of geography.

## Price check, 6 Dec (Saturday)

- **SF Compute live price table:**
  - h100-1: $0.0594/min ($3.56/h, 10% weekend discount);
  - H100 batch jobs: $3.37/h per GPU;
  - cpu-8: $0.58/h;
  - a node idling for its 15 min window costs $0.89 at most.
- **SF Compute balance:** $0; the earlier credits have expired, but a card is on file.
- **Colab L4:** 2.73 CU/h, about $0.27/h at $10 per 100 CU.

| Per 24 h run | Colab L4 (measured) | H100 alone (estimate) | H100, 4 runs sharing the card (estimate) |
|---|---|---|---|
| GPU minutes | ~21-23 | ~4-7 | ~2-3 each |
| Cost per run | ~$0.10 | ~$0.25-0.45 | ~$0.10-0.20 |
| 90 runs | ~$10, ~1-1.5 days | ~$25-40, ~half a day | ~$10-20, a few hours |

- The H100 figures are a guess. The H100 moves memory about 11 times faster than the L4, but our 21,000-column grid
  is too small to fill it alone. Sharing one card between several runs is what WOOF measured at 2.1x throughput
  on a large card.
- One test run (~$2, after adding credit) would replace the guess with a measurement.
- Data preparation can run on cpu-8 nodes at $0.58/h, so the GPU only forecasts.

## Consumer GPU rentals, 6 Dec

- **Live vast.ai offers** (verified, on-demand, single GPU), lowest to median $/h:
  - RTX 3080 Ti $0.13;
  - RTX 3090 $0.17-0.24;
  - RTX 5080 $0.21;
  - RTX 5070 Ti $0.20-0.40;
  - RTX 4090 $0.43-0.61;
  - RTX 5090 $0.50-0.54.
- **RunPod list prices:** RTX 3090 $0.50, RTX 4090 $0.89, RTX 5090 $1.39, A5000 $0.27.
- **Estimated time and cost per 24 h run.** GPU minutes scale from the L4's measured 21 min by memory bandwidth, with
  60-100% of perfect scaling:

  | Card | GPU min | $/run | 90 runs |
  |---|---|---|---|
  | Colab L4 (measured) | 21 | 0.10 | ~$9 |
  | RTX 3080 Ti (12 GB) | 8-13 | 0.02-0.03 | $2-3 |
  | RTX 3090 (24 GB) | 8-13 | 0.02-0.05 | $2-5 |
  | RTX 5080 (16 GB) | 8-14 | 0.03-0.05 | $3-4 |
  | RTX 4090 (24 GB) | 7-12 | 0.05-0.12 | $5-11 |
  | RTX 5090 (32 GB) | 4-7 | 0.04-0.07 | $3-6 |

- **On fast cards the CPU becomes the limit.** Preparing a 24 h run took ~13 min on 12 vCPU, so choose hosts with
  16-32 cores and prepare 2-3 cycles in parallel.
- **Pick the hindcast card to match production.** Forecasts are not bit-identical across GPU types or builds.
- **Not done yet:** one measured test hour on a 3090 (~$0.20) would replace these estimates.

## Which days

- **Core set:** consecutive days, one 24 h run per day from the 12Z HRRR, for winter 2025-26 (1 Dec to about 28
  Feb). HRRR and NBM for that winter are on AWS (checked).
  - Consecutive days, not hand-picked storms. A correction trained on picked days learns the wrong weather mix.
- **Add-ons:**
  - the autumn 2026 storms (Oct 21-25 and Nov 1-2), where MRMS, Stage IV and SNOTEL are already in
    ~/sw_rain_2026/data;
  - 48 h runs on a subset, for day 2.
- **Live data:** once the daily forecast runs, every live run adds training data at no extra hindcast cost.
- **Physics:** freeze one configuration first, including the WIF aerosol file. If we want to compare two
  configurations, spend ~10 CU on 10 days of each before the main batch.

## Truth and baselines

- **Stations:**
  - airports: KSAF, KLAM, KLVS, KAXX (IEM);
  - SNOTEL hourly 921/922/854/708/1254/1083/1173/491 (NRCS AWDB, IEM as fallback);
  - RAWS through public MADIS (WOOF's scoreboard reads it);
  - CoCoRaHS daily rain and snow.
  - Hold out about a third of stations, plus whole weeks, for testing.
- **Gridded:** URMA as a second, map-wide truth, keeping in mind that its first guess is HRRR.
- **Baselines, same cycle:**
  - HRRR (AWS);
  - NBM (AWS);
  - persistence/climatology as a floor.
- **Scoring:**
  - follow WOOF's scoreboard method (frozen station list, 6.5 K/km height adjustment, same-cycle baseline);
  - report peak stations that the 500 m height cap would drop separately, rather than losing them;
  - metrics: mean absolute error for temperature and wind; hit rates and CRPS for precipitation and snow;
  - uncertainty from a bootstrap over blocks of days.

## Post-processing: established methods first

- **Stage A, no GPU, starts now, uses years of data:** per-station MOS (linear regression on forecast, hour and
  season) trained on HRRR + NBM, against raw NBM. This is the headroom check: how much local correction alone gains.
- **Stage B:** the same model with WOOF features added (WOOF value, WOOF minus HRRR, model-vs-real ground height),
  trained on the hindcast winter. It must beat Stage A on held-out days and stations.
- **Probabilistic version:**
  - EMOS / non-homogeneous Gaussian regression (Gneiting et al. 2005) for temperature and wind;
  - censored, shifted gamma regression (Scheuerer & Hamill 2015) for precipitation.
- **Challenger:** gradient-boosted quantile regression only if it beats the established models on the
  pre-registered metrics.
- **From points to the map:** regress station corrections on elevation, aspect and valley depth, applied to the
  1 km grid. URMA serves as a check, not the target.

## Order of work

1. **Now, no spend:**
   - write the frozen protocol (cases, stations, splits, metrics);
   - build the orchestrator and worker;
   - start Stage A (HRRR + NBM + station archives).
2. **After buying 100 CU:**
   - one 2-session test (parallel limit, pipelined timing);
   - 10-day physics check if wanted;
   - then the main winter batch.
3. **Score the hindcasts, then the Stage B decision:** does WOOF add skill over a local correction of NBM + HRRR?

## Decisions for Christopher

1. Winter 2025-26, one 24 h run a day from 12Z: yes or no.
2. Results bucket in GCS (a new bucket, or a folder in an existing one).
3. Price one H100 run on SF Compute as the faster alternative: yes or no.
4. Start Stage A (the no-GPU headroom check) now.
