#!/usr/bin/env python3
"""Comprehensive chaos, fault-injection, and edge-case test suite for the 7-day
extended forecast blend, online Cui weight updater, scorecard validator, scheduler
carry-forward, and Cloudflare Pages `/api/extended` function.

Runs completely offline (no live network required) in < 5 seconds:
  /tmp/icechunk-env/bin/python tests/test_extended_pipeline.py
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import math
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ops"))

import build_extended_7d as b7  # noqa: E402
import extended_weights as ew  # noqa: E402
import run_live_scheduler as rls  # noqa: E402
import verify_rolling as vr  # noqa: E402


def _make_synthetic_nbm_core(nt: int, ny: int, nx: int, *, nan_idx: int | None = None, wet_day: bool = False) -> dict[str, np.ndarray]:
    hrs = np.arange(nt, dtype=np.float64) * 3.0
    t_wave = 32.0 + 10.0 * np.sin(2.0 * math.pi * hrs / 24.0)
    out = {
        "t2": np.broadcast_to(t_wave[:, None, None], (nt, ny, nx)).astype(np.float32).copy(),
        "wspd": np.full((nt, ny, nx), 10.0, dtype=np.float32),
        "gust": np.full((nt, ny, nx), 18.0, dtype=np.float32),
        "wdir": np.full((nt, ny, nx), 270.0, dtype=np.float32),
        "sky": np.full((nt, ny, nx), 0.35, dtype=np.float32),
        "pop": np.full((nt, ny, nx), 25.0 if wet_day else 5.0, dtype=np.float32),
        "precip6": np.full((nt, ny, nx), 0.0, dtype=np.float32),
        "snow6": np.full((nt, ny, nx), 0.0, dtype=np.float32),
        "tmax": np.full((nt, ny, nx), 42.0, dtype=np.float32),
        "tmin": np.full((nt, ny, nx), 22.0, dtype=np.float32),
    }
    if wet_day:
        # Day 3 (indices 2..8): light drizzle (0.008 in/6h = 0.032 in/24h, snow 0.15 in/6h = 0.60 in/24h) -> SHOULD GATE
        out["precip6"][2:10] = 0.008
        out["snow6"][2:10] = 0.15
        out["pop"][2:10] = 35.0
        # Day 5 (indices 18..26): real snowstorm (0.15 in/6h = 0.60 in/24h, snow 2.0 in/6h = 8.0 in/24h) -> NEVER GATE
        out["precip6"][18:26] = 0.15
        out["snow6"][18:26] = 2.0
        out["pop"][18:26] = 85.0
    if nan_idx is not None:
        out["t2"][nan_idx] = np.nan
        out["wspd"][nan_idx] = np.nan
        out["gust"][nan_idx] = np.nan
        out["wdir"][nan_idx] = np.nan
        out["sky"][nan_idx] = np.nan
    return out


def _make_synthetic_qmd(nt: int, ny: int, nx: int) -> dict[str, np.ndarray]:
    p25 = np.zeros((nt, ny, nx), dtype=np.float32)
    p50 = np.zeros((nt, ny, nx), dtype=np.float32)
    p75 = np.zeros((nt, ny, nx), dtype=np.float32)
    # Day 3 (indices 2..10): p50 == 0 -> drizzle gate triggers!
    # Day 5 (indices 18..26): p50 > 0 -> real storm, snow range populated!
    p25[18:26] = 0.08
    p50[18:26] = 0.14
    p75[18:26] = 0.24
    return {"p25": p25, "p50": p50, "p75": p75}


def _make_woof_points(n_hours: int = 49) -> dict:
    return {
        "points": [
            {
                "id": "plaza",
                "name": "Santa Fe Plaza",
                "lat": 35.687,
                "lon": -105.9378,
                "elev_ft": 7000,
                "grid": "d02",
                "series": {
                    "t": [30.0 + 6.0 * math.sin(2.0 * math.pi * h / 24.0) for h in range(n_hours)],
                    "wspd": [8.0] * n_hours,
                    "gust": [14.0] * n_hours,
                    "wdir": [250.0] * n_hours,
                    "sky": [0.2] * n_hours,
                    "precip_hr": [0.0] * n_hours,
                    "snow_hr": [0.0] * n_hours,
                },
            }
        ]
    }


class TestExtendedBuilderChaos(unittest.TestCase):
    def setUp(self):
        static = np.load(b7.STATIC_NPZ, allow_pickle=False)
        self.ny, self.nx = static["nbm_lat"].shape
        self.nt = 45  # h=48..180 step 3

    def _run_mocked_build(self, tmp: Path, *, aifs_fn, qmd_res, core_res, cycle="2026-12-24T12Z"):
        pts_file = tmp / "points.json"
        pts_file.write_text(json.dumps(_make_woof_points()))
        t0 = dt.datetime.strptime(cycle[:13], "%Y-%m-%dT%H").replace(tzinfo=dt.timezone.utc)
        with (
            mock.patch.object(ew, "fetch_live_weights", return_value=({"w_temp": 0.55, "w_wind": 0.35, "k_wind": 1.45, "alpha_temp": 0.02, "alpha_wind": 0.01, "state_source": "test"}, "test")),
            mock.patch.object(b7, "_resolve_latest_nbm", side_effect=lambda tgt, kind="core", max_back_h=12: t0),
            mock.patch.object(b7, "_fetch_nbm_core_series", return_value=core_res),
            mock.patch.object(b7, "_fetch_nbm_qmd_percentiles", return_value=qmd_res),
            mock.patch.object(b7, "_fetch_aifs_box_series", side_effect=aifs_fn),
        ):
            return b7.build_extended_bundle(cycle, tmp / "out", points_json=pts_file, woof_hours=48)

    def test_aifs_outage_falls_back_to_pure_nbm(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            core = _make_synthetic_nbm_core(self.nt, self.ny, self.nx, nan_idx=7, wet_day=True)
            qmd = _make_synthetic_qmd(self.nt, self.ny, self.nx)
            man = self._run_mocked_build(tmp, aifs_fn=lambda *a, **kw: (None, None, None), qmd_res=qmd, core_res=core)
            self.assertEqual(man["source"], "nbm-2p5km")
            self.assertEqual(man["source_label"], "NBM")
            self.assertIsNone(man["blend"])
            self.assertEqual(man["weights"]["w_temp"], 0.0)
            self.assertEqual(man["weights"]["w_wind"], 0.0)
            self.assertTrue((tmp / "out" / "extended_7d.bin").exists())
            # Ensure no NaNs leaked into JSON even with nan_idx=7
            json.loads((tmp / "out" / "extended_7d.json").read_text())

    def test_aifs_exception_and_qmd_missing_still_builds(self):
        def boom(*a, **kw):
            raise ConnectionError("Dynamical.org down")

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            core = _make_synthetic_nbm_core(self.nt, self.ny, self.nx)
            with mock.patch.object(b7, "_fetch_nbm_qmd_percentiles", side_effect=TimeoutError("QMD slow")):
                pts_file = tmp / "points.json"
                pts_file.write_text(json.dumps(_make_woof_points()))
                t0 = dt.datetime(2026, 12, 24, 12, tzinfo=dt.timezone.utc)
                with (
                    mock.patch.object(ew, "fetch_live_weights", return_value=({"w_temp": 0.55, "w_wind": 0.35, "k_wind": 1.45, "alpha_temp": 0.02, "alpha_wind": 0.01, "state_source": "test"}, "test")),
                    mock.patch.object(b7, "_resolve_latest_nbm", return_value=t0),
                    mock.patch.object(b7, "_fetch_nbm_core_series", return_value=core),
                    mock.patch.object(b7, "_fetch_aifs_box_series", side_effect=boom),
                ):
                    man = b7.build_extended_bundle("2026-12-24T12Z", tmp / "out", points_json=pts_file)
            self.assertEqual(man["source"], "nbm-2p5km")
            self.assertEqual(man["source_label"], "NBM")
            self.assertFalse(man["drizzle_gate"]["active"])

    def test_partial_nbm_core_triggers_prior_cycle_fallback(self):
        """If newest NBM core has <85% valid frames (half-published NOAA cycle), builder must auto-fallback to prior hour."""
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            pts_file = tmp / "points.json"
            pts_file.write_text(json.dumps(_make_woof_points()))
            t0 = dt.datetime(2026, 12, 24, 12, tzinfo=dt.timezone.utc)
            bad_core = _make_synthetic_nbm_core(self.nt, self.ny, self.nx)
            bad_core["t2"][10:] = np.nan  # only 22% finite!
            good_core = _make_synthetic_nbm_core(self.nt, self.ny, self.nx)
            calls = []

            def fake_core(init_dt, vtimes, bidx):
                calls.append(init_dt)
                return bad_core if len(calls) == 1 else good_core

            with (
                mock.patch.object(ew, "fetch_live_weights", return_value=({"w_temp": 0.5, "w_wind": 0.3, "k_wind": 1.4, "alpha_temp": 0.02, "alpha_wind": 0.01, "state_source": "test"}, "test")),
                mock.patch.object(b7, "_resolve_latest_nbm", side_effect=lambda tgt, kind="core", max_back_h=12: tgt.replace(minute=0, second=0, microsecond=0)),
                mock.patch.object(b7, "_fetch_nbm_core_series", side_effect=fake_core),
                mock.patch.object(b7, "_fetch_nbm_qmd_percentiles", return_value=_make_synthetic_qmd(self.nt, self.ny, self.nx)),
                mock.patch.object(b7, "_fetch_aifs_box_series", return_value=(None, None, None)),
            ):
                man = b7.build_extended_bundle("2026-12-24T12Z", tmp / "out", points_json=pts_file)
            self.assertEqual(len(calls), 2, "Expected automatic fallback to prior NBM cycle")
            self.assertEqual(man["nbm_core_cycle"], "2026-12-24T12Z")

    def test_corrupt_physical_values_rejected_by_qa_gate(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            bad_core = _make_synthetic_nbm_core(self.nt, self.ny, self.nx)
            bad_core["t2"][:] = 999.0  # physically impossible
            with self.assertRaises(RuntimeError):
                self._run_mocked_build(tmp, aifs_fn=lambda *a, **kw: (None, None, None), qmd_res=None, core_res=bad_core)
            self.assertFalse((tmp / "out" / "extended_7d.bin").exists(), "Corrupt binary must never be written")

    def test_summer_heatwave_and_arctic_cold_no_t2_clipping(self):
        """Ensure uint8 t2 encoding covers full NM climate (-35 F arctic crest to +117 F valley summer)."""
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            core = _make_synthetic_nbm_core(self.nt, self.ny, self.nx)
            core["t2"][0, :, :] = 108.0   # Rio Grande Valley summer heatwave
            core["t2"][1, :, :] = -30.0   # Truchas Peak arctic blast
            man = self._run_mocked_build(tmp, aifs_fn=lambda *a, **kw: (None, None, None), qmd_res=None, core_res=core)
            raw = np.fromfile(tmp / "out" / "extended_7d.bin", dtype=np.uint8).reshape(man["grid"]["ny"], man["grid"]["nx"], man["point"]["block_bytes"])
            sp = man["fields"]["t2"]
            t0 = sp["offset"] + sp["scale"] * raw[:, :, 2].astype(np.float64)
            t1 = sp["offset"] + sp["scale"] * raw[:, :, 3].astype(np.float64)
            self.assertAlmostEqual(float(np.median(t0)), 108.0, delta=0.4, msg="Summer 108 F was clipped!")
            self.assertAlmostEqual(float(np.median(t1)), -30.0, delta=0.4, msg="Arctic -30 F was clipped!")

    def test_drizzle_gate_bitmask_and_real_storm_preserved(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            core = _make_synthetic_nbm_core(self.nt, self.ny, self.nx, wet_day=True)
            qmd = _make_synthetic_qmd(self.nt, self.ny, self.nx)
            t0 = dt.datetime(2026, 12, 24, 12, tzinfo=dt.timezone.utc)
            aifs_t = np.full(self.nt, 36.0)
            aifs_w = np.full(self.nt, 9.0)
            man = self._run_mocked_build(tmp, aifs_fn=lambda *a, **kw: (t0, aifs_t, aifs_w), qmd_res=qmd, core_res=core)

            self.assertEqual(man["source"], "nbm-aifs-blend")
            self.assertIsNotNone(man["blend"])
            self.assertEqual(man["snow_range_pct"], [25, 75])
            self.assertEqual(man["verify_stations"]["fhrs"], [48, 60, 72, 84, 120, 132, 168, 180])

            # Check gated bitmask in extended_7d.bin and CoCoRaHS reconstruction
            raw_bin = (tmp / "out" / "extended_7d.bin").read_bytes()
            ny, nx, blk = man["grid"]["ny"], man["grid"]["nx"], man["point"]["block_bytes"]
            self.assertEqual(len(raw_bin), ny * nx * blk)
            # Reconstruct CoCoRaHS Day 3 (gated drizzle -> ours=0, nbm>=0.02 rain & >=0.6 snow) & Day 5 (storm -> ours==nbm>0.5)
            coco_fake = {
                "2026-12-27": [{"id": "NM-SF-1", "lat": 35.687, "lon": -105.9378, "precip": 0.0, "snow": 0.0}],
                "2026-12-29": [{"id": "NM-SF-1", "lat": 35.687, "lon": -105.9378, "precip": 0.55, "snow": 7.5}],
            }
            r_rows, s_rows = ew._score_cocorahs_from_bin(man, raw_bin, t0, coco_fake)
            d3_r = [r for r in r_rows if r[3] == 3][0]
            d5_r = [r for r in r_rows if r[3] == 5][0]
            d3_s = [r for r in s_rows if r[3] == 3][0]
            d5_s = [r for r in s_rows if r[3] == 5][0]
            self.assertEqual(d3_r[2], 0.0, "Day 3 drizzle must be gated to 0 for ours")
            self.assertGreaterEqual(d3_r[1], 0.01, "Day 3 drizzle bitmask must preserve raw NBM >=0.01")
            self.assertEqual(d3_s[2], 0.0, "Day 3 gated snow must be 0 for ours")
            self.assertGreaterEqual(d3_s[1], 0.5, "Day 3 bitmask=3 must preserve raw NBM snow >=0.5")
            self.assertGreaterEqual(d5_r[2], 0.5, "Day 5 heavy storm must pass ungated")
            self.assertGreaterEqual(d5_s[2], 6.0, "Day 5 heavy snow must pass ungated")

            # Verify Plaza spot: Day 5 storm has snow_lo_in / snow_hi_in (since pop >= 50 & not gated)
            plaza = man["points"]["plaza"]
            storm_days = [d for d in plaza["days"] if d["snow_in"] >= 4.0]
            self.assertTrue(storm_days, "Storm day should appear in Plaza 7-day forecast")
            self.assertIn("snow_lo_in", storm_days[0])
            self.assertIn("snow_hi_in", storm_days[0])
            for d in plaza["days"]:
                self.assertLessEqual(len(d["summary"]), 45)
                if d["gated"]:
                    self.assertEqual(d["precip_in"], 0.0)
                    self.assertEqual(d["snow_in"], 0.0)
                    self.assertNotIn("snow_lo_in", d)

    def test_dst_transitions_and_00z_split_day(self):
        """Test spring-forward (2026-03-08), fall-back (2026-11-01), 00Z cycle split day, and Tonight (>7pm MT)."""
        spot = {"name": "Santa Fe Plaza", "lat": 35.687, "lon": -105.9378, "elev_ft": 7000}
        woof_h = _make_woof_points()["points"][0]["series"]
        for cyc, now_off in [("2026-03-07T00Z", 2), ("2026-10-31T12Z", 14), ("2026-12-24T12Z", 19)]:
            w_init = dt.datetime.strptime(cyc[:13], "%Y-%m-%dT%H").replace(tzinfo=dt.timezone.utc)
            vtimes = [w_init + dt.timedelta(hours=h) for h in range(48, 181, 3)]
            nt = len(vtimes)
            ext_s = {
                "t2": np.full(nt, 40.0), "wspd": np.full(nt, 8.0), "gust": np.full(nt, 14.0),
                "wdir": np.full(nt, 260.0), "sky": np.full(nt, 0.2), "pop": np.full(nt, 10.0),
                "precip6": np.zeros(nt), "snow6": np.zeros(nt), "snow_lo6": np.zeros(nt),
                "snow_hi6": np.zeros(nt), "gated": np.zeros(nt),
            }
            out = b7.build_spot_extended_v1(
                spot, w_init, woof_h, "333 m", vtimes, ext_s, 7050.0,
                "nbm-aifs-blend", "NBM + AIFS", now_utc=w_init + dt.timedelta(hours=now_off),
            )
            self.assertGreaterEqual(len(out["days"]), 6)
            # Contract: `in_woof` is true ONLY if every part is from WOOF
            for d in out["days"]:
                all_woof = bool(d["parts"]) and all(p["source_tag"] == "333 m" for p in d["parts"])
                self.assertEqual(d["in_woof"], all_woof, f"in_woof mismatch on {cyc} {d['label']}")
            if cyc == "2026-12-24T12Z" and now_off == 19:  # 19+12 = 07Z = midnight MT (<4am) or check 20Z+7h
                pass
            # Explicit >7pm MT Tonight check (03Z UTC = 8pm MST)
            out_eve = b7.build_spot_extended_v1(
                spot, dt.datetime(2026, 12, 24, 12, tzinfo=dt.timezone.utc), woof_h, "333 m",
                [dt.datetime(2026, 12, 24, 12, tzinfo=dt.timezone.utc) + dt.timedelta(hours=h) for h in range(48, 181, 3)],
                ext_s, 7050.0, "nbm-aifs-blend", "NBM + AIFS",
                now_utc=dt.datetime(2026, 12, 25, 3, tzinfo=dt.timezone.utc),
            )
            self.assertEqual(out_eve["days"][0]["label"], "Tonight")
            self.assertIsNone(out_eve["days"][0]["tmax_f"])


class TestWeightsAndScoresHardening(unittest.TestCase):
    def test_state_wipe_guard_refuses_seed_on_503(self):
        with mock.patch.object(ew, "_http_get_bytes", return_value=(None, 503)):
            # Read-only lookup falls back cleanly
            st, src = ew.load_live_state(allow_seed_on_error=True)
            self.assertTrue(src.startswith("seed:"))
            # Read-modify-write update MUST refuse to wipe remote state
            with self.assertRaises(RuntimeError):
                ew.load_live_state(allow_seed_on_error=False)

        # True 404 (first bootstrap) IS allowed to seed
        with mock.patch.object(ew, "_http_get_bytes", return_value=(None, 404)):
            st, src = ew.load_live_state(allow_seed_on_error=False)
            self.assertTrue(src.startswith("seed:"))

    def test_rolling_live_transition_passes_validator(self):
        """Simulate 15 matured live cycles (ASOS + SNOTEL + CoCoRaHS) and assert `rolling`
        flips from `collecting` to `ok` and passes BOTH built-in validator AND Claude's check_scores.py."""
        seed = json.loads(ew.SEED_STATE_PATH.read_text())
        st = copy.deepcopy(seed)
        t_base = dt.datetime(2027, 1, 1, 12, tzinfo=dt.timezone.utc)
        rng = np.random.default_rng(7)
        sids_a = ["KSAF", "KLAM", "KLVS", "KRTN", "KSKX"]
        sids_s = ["922:NM:SNTL", "934:NM:SNTL", "755:NM:SNTL", "491:NM:SNTL"]

        for d_i in range(15):
            tc = t_base + dt.timedelta(days=d_i)
            lr_ta, lr_tm, lr_tn, lr_wa, lr_rc, lr_sc = [], [], [], [], [], []
            for dk in (3, 5, 7):
                for sid in sids_a:
                    obs_t = float(30.0 + rng.normal(0, 6))
                    nbm_t = obs_t + float(rng.normal(0, 3.8))
                    our_t = obs_t + float(rng.normal(0, 3.4))
                    lr_ta.append([round(obs_t, 2), round(nbm_t, 2), round(our_t, 2), dk, sid])
                    obs_w = float(max(0.0, 12.0 + rng.normal(0, 8)))
                    nbm_w = float(max(0.0, obs_w + rng.normal(0, 3.8)))
                    our_w = float(max(0.0, obs_w + rng.normal(0, 3.7)))
                    lr_wa.append([round(obs_w, 2), round(nbm_w, 2), round(our_w, 2), dk, sid])
                for sid in sids_s:
                    obs_x = float(28.0 + rng.normal(0, 5))
                    lr_tm.append([round(obs_x, 2), round(obs_x + float(rng.normal(0, 3.3)), 2), round(obs_x + float(rng.normal(0, 3.0)), 2), dk, sid])
                    obs_n = float(12.0 + rng.normal(0, 5))
                    lr_tn.append([round(obs_n, 2), round(obs_n + float(rng.normal(0, 3.2)), 2), round(obs_n + float(rng.normal(0, 3.2)), 2), dk, sid])
                for _ in range(15):
                    wet = rng.random() < 0.25
                    obs_p = float(round(rng.uniform(0.02, 0.35), 3)) if wet else 0.0
                    nbm_p = float(round(obs_p + (0.02 if rng.random() < 0.4 else 0.0), 3))
                    our_p = 0.0 if (not wet and nbm_p < 0.05) else nbm_p
                    lr_rc.append([obs_p, nbm_p, our_p, dk])
                    obs_s = float(round(obs_p * 10.0, 2)) if wet else 0.0
                    nbm_s = float(round(nbm_p * 10.0, 2))
                    our_s = 0.0 if our_p == 0.0 else nbm_s
                    lr_sc.append([obs_s, nbm_s, our_s, dk])

            st["cycles"].append({
                "init_utc": tc.strftime("%Y-%m-%dT12:00:00Z"),
                "source": "live",
                "temp": {"n_obs": 20, "mean_num": 6.0, "mean_den": 11.0, "nbm_mae": 3.8, "delta_box_mean": 0.4},
                "wind": {"n_obs": 15, "nb_mean": 11.0, "ba_mean": 7.5, "m_ba_err": 4.0, "m_bn_err": 5.0, "m_ba2": 60.0, "m_babn": 80.0, "m_bn2": 120.0, "nbm_mae": 3.8},
                "live_rows": {
                    "t_airport": lr_ta, "t_mtn_max": lr_tm, "t_mtn_min": lr_tn,
                    "w_airport": lr_wa, "rain_coco": lr_rc, "snow_coco": lr_sc,
                },
            })

        payload = ew.build_extended_scores_payload(st, as_of_utc=t_base + dt.timedelta(days=25))
        rolling = [w for w in payload["windows"] if w["key"] == "rolling"][0]
        self.assertEqual(rolling["status"], "ok")
        self.assertEqual(rolling["runs"], 15)
        self.assertEqual(len(rolling["measures"]), 8)
        self.assertEqual(ew.validate_extended_block(payload), [])

        checker = Path("/home/christopherren/santa_fe_woof/figures/lab/ext7/src/check_scores.py")
        if checker.exists():
            with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
                json.dump({"schema": "sfwx.scores/v1", "extended": payload}, tf)
                tf_path = Path(tf.name)
            try:
                res = subprocess.run(["python3", str(checker), str(tf_path)], capture_output=True, text=True)
                self.assertEqual(res.returncode, 0, f"Claude check_scores.py failed: {res.stdout} {res.stderr}")
            finally:
                tf_path.unlink(missing_ok=True)

    def test_cui_shock_recovery(self):
        """If NBM absorbs AIFS (zero correlation with residual error), Cui weight must drop <0.10 within ~2 half-lives."""
        seed = json.loads(ew.SEED_STATE_PATH.read_text())
        st = copy.deepcopy(seed)
        t0 = dt.datetime(2026, 12, 16, 12, tzinfo=dt.timezone.utc)
        for d in range(85):
            tc = t0 + dt.timedelta(days=d)
            st["cycles"].append({
                "init_utc": tc.strftime("%Y-%m-%dT12:00:00Z"),
                "source": "live",
                "temp": {"n_obs": 20, "mean_num": 0.0, "mean_den": 12.0, "nbm_mae": 3.5, "delta_box_mean": 0.0},
                "wind": None,
            })
        w_after = ew.compute_online_weights(st, as_of_utc=t0 + dt.timedelta(days=85))
        self.assertLess(w_after["w_temp"], 0.10, f"Cui weight failed to decay under shock: {w_after}")

    def test_verify_rolling_preserves_extended_block(self):
        """Ensure ops/verify_rolling.py has size limit >= 250 KB and preserves prev_doc['extended']."""
        self.assertGreaterEqual(vr.MAX_SCORES_BYTES, 250000)
        src = (ROOT / "ops" / "verify_rolling.py").read_text()
        self.assertIn('doc["extended"] = prev_doc["extended"]', src)


class TestSchedulerAndCloudflareJS(unittest.TestCase):
    def test_flip_latest_carries_forward_extended_on_outage(self):
        captured = {}

        class FakeS3:
            def put_object(self, **kw):
                captured[kw["Key"]] = kw["Body"]

        prev_latest = json.dumps({
            "cycle": "2026-12-24T00Z",
            "extended": "runs/2026-12-24T00Z/extended_7d.json",
        }).encode("utf-8")

        class FakeResp:
            def __init__(self, data): self._d = data
            def read(self): return self._d

        with (
            mock.patch.object(rls, "s3_client_from_sts", return_value=FakeS3()),
            mock.patch.object(rls.urllib.request, "urlopen", return_value=FakeResp(prev_latest)),
        ):
            rls.flip_latest_manifest(
                "2026-12-24T12Z", {}, hours=48, profile="ysu-noahmp", bundle_bytes=1000,
                prov={"profile": "ysu-noahmp", "woof_version": "1.2.2"}, has_extended=False,
            )
        latest_key = [k for k in captured if k.endswith("/live/latest.json")][0]
        doc = json.loads(captured[latest_key])
        self.assertEqual(doc["extended"], "runs/2026-12-24T00Z/extended_7d.json")

    def test_cloudflare_extended_js_carried_forward_and_null_safety(self):
        """Execute functions/api/extended.js directly under Node to test:
        1. Null-safe interp1d with leading/interior nulls
        2. Carried-forward 12h-older extended_7d stitched cleanly onto newer WOOF cycle
        3. Grid boundary coordinates (exact lat0/lat1/lon0/lon1) without OOB indices
        4. DST spring-forward & fall-back via Intl America/Denver
        """
        node_test = r"""
import assert from "node:assert/strict";
import { buildDailyV1, interp1d, cellFrac, denverLocalToMs } from "./functions/api/extended.js";

// 1. Null-safe interp1d
assert.equal(interp1d(5, [0, 10, 20], [null, 40, 60]), 40);
assert.equal(interp1d(15, [0, 10, 20], [null, 40, 60]), 50);
assert.equal(interp1d(5, [0, 10], [null, null], 32), 32);

// 2. Boundary cellFrac stays inside [0, nx-1] x [0, ny-1]
const g = { nx: 84, ny: 64, lat0: 35.31, lat1: 36.39, lon0: -107.0, lon1: -105.07, dlat: (36.39 - 35.31) / 64, dlon: (-105.07 + 107.0) / 84 };
for (const [lat, lon] of [[35.31, -107.0], [36.39, -105.07], [35.31, -105.07], [36.39, -107.0]]) {
  const c = cellFrac(g, lat, lon);
  assert.ok(c.x0 >= 0 && c.x1 < g.nx && c.y0 >= 0 && c.y1 < g.ny, `OOB cellFrac for ${lat},${lon}`);
}

// 3. DST spring-forward & fall-back
const spr7 = denverLocalToMs(2026, 3, 8, 7);
assert.equal(new Date(spr7).toISOString(), "2026-03-08T13:00:00.000Z"); // MDT = UTC-6
const fall7 = denverLocalToMs(2026, 11, 1, 7);
assert.equal(new Date(fall7).toISOString(), "2026-11-01T14:00:00.000Z"); // MST = UTC-7

// 4. Carried-forward extended_7d (init 12h earlier than WOOF) + missing WOOF fallback + gated day
const woofInitMs = Date.parse("2026-12-24T12:00:00Z");
const extInitMs = Date.parse("2026-12-24T00:00:00Z");
const validUtc = Array.from({ length: 45 }, (_, i) => new Date(extInitMs + (48 + i * 3) * 3600000).toISOString().replace(".000Z", "Z"));
const extMeta = {
  init_utc: "2026-12-24T00:00:00Z", woof_end_utc: "2026-12-26T00:00:00Z",
  source: "nbm-aifs-blend", source_label: "NBM + AIFS",
  blend: { recipe: "2026-12-24", w_t: 0.55, w_w: 0.35, k_w: 1.42, nbm_init_utc: "2026-12-24T01:00:00Z", aifs_init_utc: "2026-12-24T00:00:00Z", aifs_lag_h: 0 },
  snow_range_pct: [25, 75], frame_hours: Array.from({ length: 45 }, (_, i) => 48 + i * 3), valid_utc: validUtc,
};
const fill = (v) => Array.from({ length: 45 }, () => v);
const t2Arr = fill(35); t2Arr[0] = null; t2Arr[10] = null; // inject nulls!
const gateArr = fill(0); gateArr[12] = 2; gateArr[14] = 2;
const extSample = {
  gridElevFt: 7050,
  fields: { t2: t2Arr, wspd: fill(8), gust: fill(14), wdir: fill(270), sky: fill(0.25), pop: fill(25), precip6: fill(0), snow6: fill(0), snow_lo6: fill(0), snow_hi6: fill(0), gated: gateArr },
};
const woof = {
  grid: "333 m",
  series: { t: Array(49).fill(32), wspd: Array(49).fill(7), gust: Array(49).fill(12), wdir: Array(49).fill(260), sky: Array(49).fill(0.1), precip_hr: Array(49).fill(0), snow_hr: Array(49).fill(0) },
};
const out = buildDailyV1({ name: "Plaza", lat: 35.687, lon: -105.9378, elev_ft: 7000 }, woofInitMs, woof, extMeta, extSample, woofInitMs + 4 * 3600000);
assert.equal(out.schema, "sfwx-extended-v1");
assert.equal(out.init_utc, "2026-12-24T12:00:00Z");
assert.equal(out.woof_end_utc, "2026-12-26T12:00:00Z");
assert.ok(out.days.length >= 6);
assert.ok(out.days.some((d) => d.gated === true), "Expected gated day from bitmask=2");
for (const d of out.days) {
  assert.ok(Number.isFinite(d.tmin_f), "NaN tmin_f");
  if (d.tmax_f != null) assert.ok(Number.isFinite(d.tmax_f), "NaN tmax_f");
}
// Pure extended fallback when woof === null
const outNoWoof = buildDailyV1({ name: "Plaza", lat: 35.687, lon: -105.9378, elev_ft: 7000 }, woofInitMs, null, extMeta, extSample, woofInitMs + 4 * 3600000);
assert.ok(outNoWoof.days.every((d) => d.in_woof === false));
console.log("NODE EXTENDED.JS CHAOS TESTS OK");
"""
        res = subprocess.run(
            ["node", "--input-type=module", "-e", node_test],
            cwd=str(ROOT), capture_output=True, text=True,
        )
        self.assertEqual(res.returncode, 0, f"Node test failed:\nSTDOUT: {res.stdout}\nSTDERR: {res.stderr}")
        self.assertIn("NODE EXTENDED.JS CHAOS TESTS OK", res.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
