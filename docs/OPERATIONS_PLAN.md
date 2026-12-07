# Operating the Santa Fe WOOF forecast: setup plan

6 December 2026. Target: four 48 h forecasts a day from HRRR 00/06/12/18Z, on a rented RTX 3090 that is billed
only while it runs. Each forecast should be on the site about 2-2.5 h after the HRRR cycle time, and every run is
scored against stations.

## What Christopher sets up (accounts, keys, money)

Enter keys yourself into files or secret stores, never into the chat. For example, type
`! vastai set api-key <key>` in this session, or write the key to a `chmod 600` file.

| # | What | Why | Cost |
|---|---|---|---|
| 1 | vast.ai account, card, ~$20 credit, API key | Rents the GPU per run | ~$10-20/month |
| 2 | Storage bucket: Cloudflare R2 (free egress) or GCS (already have GCP), plus a key scoped to that bucket only | Run outputs and the site's data files | ~$0-3/month |
| 3 | Site hosting: Cloudflare Pages (or a GCS bucket behind a CDN), plus a domain name | The public site | ~$12/year |
| 4 | GitHub repo (private to start) for ~/santa_fe_woof | Code, scheduled jobs, deploys | free |
| 5 | An alert channel: email or a free healthchecks.io check | A missed run pages you | free |
| 6 | Optional: Synoptic Data API token | Real-time RAWS/mesonet stations for scoring (MADIS public is the free fallback) | free tier |

## What I build

1. **One run job,** `run_cycle.sh CYCLE`, inside a Docker image with WOOF 1.2.2 (CUDA 12 build), its tables and
   geography baked in. Physics is frozen, and the WIF aerosol file is staged.
   1. Follow HRRR as it posts, and fall back to "wait for f48" if that fails.
   2. `woof go`, skipping WOOF's own map rendering.
   3. Extract hourly surface fields.
   4. `woof_to_site.py`, plus the same-cycle HRRR baseline via `fetch_hrrr_cycle.py`.
   5. Upload to the bucket. `latest.json` is switched last, so the site never sees half a run.
   6. Send a health ping.
2. **Scheduler:** a cron in GitHub Actions, or a tiny always-on VM, that fires at about T+50 min for each cycle.
   - Rent the cheapest 3090 that is verified, has 16 or more cores, high reliability, 100 GB of disk and a CUDA 12
     driver.
   - Run the job and destroy the machine when done.
   - If the run fails, retry once on another host.
   - If no GPU is free, start from the previous HRRR cycle (`--forecast-start-hour 6`) and say so on the site.
3. **Site:** the Plain page reads `latest.json` and the run's files from the bucket. Deploys happen from the repo.
   - The page shows the run time and its age.
   - It says plainly when a run is late or is a fallback.
4. **Daily scoring job** on the CPU (this workstation or the scheduler VM):
   - Station data: airports from IEM; SNOTEL from AWDB, with IEM as fallback; RAWS through MADIS or Synoptic;
     CoCoRaHS.
   - WOOF against HRRR and NBM by WOOF's scoreboard method.
   - Publishes `scores.json`, which fills the site's score line.
5. **Hindcasts and the correction:** the same run job in queue mode for last winter. Then Stage A/B (HINDCAST_PLAN.md).
   The winning correction becomes one more step in the run job.
6. **Monitoring:**
   - a heartbeat per cycle;
   - an alert on a missed or late run, a bad output check, or GPU spend above the monthly cap;
   - a status line on the site.

## Order

1. **Week 1:**
   - Accounts 1-5.
   - Build the image and run job.
   - One timed 48 h test on a 3090 (~$0.20); this also settles the speed estimates.
   - Bucket and site wiring.
   - Scheduler running privately.
2. **Weeks 1-2:** winter hindcasts (~$5) and Stage A, then scoring live.
3. **Weeks 2-5:** private live running with daily scores. Go public when the scores and the uptime hold up.

## Monthly running cost (estimate)

| Item | Cost |
|---|---|
| GPU, 4 runs a day | ~$10-17 |
| Disk while stopped | ~$0-20, set by the host; nothing if each run starts a fresh machine |
| Bucket and site | ~$0-5 |
| Domain | ~$1 |

**Total: about $15-40 a month.** Always-on with hourly refreshes would be about $130-175.

## Decisions

1. Domain name.
2. R2 or GCS.
3. Scheduler: GitHub Actions (recommended, nothing to keep alive) or a small VM.
4. OK to create the private GitHub repo and push ~/santa_fe_woof.
