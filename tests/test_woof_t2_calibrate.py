#!/usr/bin/env python3
"""Comprehensive offline unit, physics, chaos, and integration test suite for
Pure-WOOF (0% NBM) Days 1-2 T2 cold-pool self-calibration (`ops/woof_t2_calibrate.py`),
`ops/woof_to_site_nested.py` integration, and `ops/verify_rolling.py` zero-downtime
regime transition.

Runs completely offline in < 3 seconds:
  /tmp/icechunk-env/bin/python tests/test_woof_t2_calibrate.py
"""
from __future__ import annotations

import datetime as dt
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ops"))

import verify_rolling as vr  # noqa: E402
import woof_t2_calibrate as t2c  # noqa: E402
import woof_to_site_nested as wts  # noqa: E402


SAMPLE_BETAS = {
    "morn": [0.23, 0.10, 0.39, 0.43, -0.07],
    "aft": [0.48, -0.53, 0.56, 0.13, 0.34],
    "night": [-1.18, 0.79, 0.94, -1.14, 0.70],
}


def _make_synthetic_domain(nt: int = 49, ny: int = 24, nx: int = 24, init_h: int = 12):
    t0 = dt.datetime(2026, 12, 24, init_h, 0, tzinfo=dt.timezone.utc)
    vts = [t0 + dt.timedelta(hours=h) for h in range(nt)]
    lhs = [float(h) for h in range(nt)]
    # Synthetic mountain ridge + deep canyon DEM (m)
    yy, xx = np.mgrid[0:ny, 0:nx].astype(np.float64)
    hgt = 2200.0 + 900.0 * np.exp(-((yy - 6) ** 2 + (xx - 18) ** 2) / 18.0) - 320.0 * np.exp(-((yy - 16) ** 2 + (xx - 8) ** 2) / 8.0)
    t2f = np.full((nt, ny, nx), 32.0, dtype=np.float32)
    wspd = np.full((nt, ny, nx), 3.0, dtype=np.float32)
    sw = np.array([t2c.clearsky_sw_wm2(vt) for vt in vts], dtype=np.float32)[:, None, None] * np.ones((1, ny, nx), dtype=np.float32)
    tcc = np.full((nt, ny, nx), 0.10, dtype=np.float32)
    return t2f, hgt.astype(np.float32), wspd, vts, lhs, sw, tcc


class TestWoofT2Calibration(unittest.TestCase):
    def test_grid_vs_scalar_parity(self):
        t2f, hgt, wspd, vts, lhs, sw, tcc = _make_synthetic_domain(nt=49, ny=20, nx=20)
        # Add realistic spatial variation to wind and verify exact parity with sky-view smoothed SW/TCC
        wspd[:, :10, :] = 14.0
        tcc[20:30, :, :10] = 0.95
        tpi = t2c.compute_tpi3_grid(hgt, dx_km=1.0)
        sw_eff_raw = t2c.causal_sw_eff_cube(sw)
        sw_eff = np.stack([t2c.gauss_blur_2d(sw_eff_raw[t], t2c.SW_SMOOTH_SIGMA_KM / 1.0) for t in range(49)], axis=0)
        tcc_sm = np.clip(np.stack([t2c.gauss_blur_2d(tcc[t], t2c.TCC_SKYVIEW_SIGMA_KM / 1.0) for t in range(49)], axis=0), 0.0, 1.0)

        t2_orig = t2f.copy()
        t2_cal, delta, stats = t2c.calibrate_t2_grid(
            t2f, hgt, 1.0, wspd, vts, lhs, SAMPLE_BETAS, swdown=sw, tcc=tcc
        )
        # Must never mutate inputs
        np.testing.assert_array_equal(t2f, t2_orig)
        self.assertTrue(stats["applied"])

        for h in (0, 1, 2, 6, 12, 18, 24, 36, 48):
            for iy, ix in ((6, 18), (16, 8), (12, 12), (0, 0), (19, 19)):
                d_scalar = t2c.calibrate_station_delta(
                    SAMPLE_BETAS,
                    elev_ft=float(hgt[iy, ix]) * t2c.FT_PER_M,
                    tpi3_m=float(tpi[iy, ix]),
                    wspd_mph=float(wspd[h, iy, ix]),
                    valid_utc=vts[h],
                    lead_h=lhs[h],
                    sw_eff_wm2=float(sw_eff[h, iy, ix]),
                    tcc=float(tcc_sm[h, iy, ix]),
                )
                self.assertAlmostEqual(float(delta[h, iy, ix]), d_scalar, places=5)
                self.assertAlmostEqual(float(t2_cal[h, iy, ix] - t2f[h, iy, ix]), d_scalar, places=4)

    def test_sharp_cloud_edge_produces_no_333m_map_seam(self):
        # Razor-sharp binary cloud wall (0.0 -> 1.0 in 1 pixel) on a 333 m grid must NOT create a T2 seam!
        t2f, hgt, wspd, vts, lhs, sw, tcc = _make_synthetic_domain(nt=25, ny=36, nx=36)
        hgt[:] = 2100.0  # flat valley so only cloud edge varies
        tcc[:] = 0.0
        tcc[24, :, :18] = 1.0  # razor-sharp cloud wall across column 18 at 5 am MST
        _t2c, delta, _ = t2c.calibrate_t2_grid(
            t2f, hgt, 1.0 / 3.0, wspd, vts, lhs, SAMPLE_BETAS, swdown=sw, tcc=tcc
        )
        max_px_jump = float(np.max(np.abs(np.diff(delta[24], axis=1))))
        # Smooth sky-view cloud transition across ~12 pixels (4 km) keeps pixel-to-pixel jump tiny (< 0.15 F/px!)
        self.assertLess(max_px_jump, 0.15)

    def test_smooth_c_infinity_continuity(self):
        vt_5am = dt.datetime(2026, 12, 24, 12, 0, tzinfo=dt.timezone.utc)
        # No elevation step at 9,500 ft
        d_lo = t2c.calibrate_station_delta(SAMPLE_BETAS, elev_ft=9499.0, tpi3_m=-20.0, wspd_mph=3.0, valid_utc=vt_5am, lead_h=24.0, sw_eff_wm2=0.0, tcc=0.0)
        d_hi = t2c.calibrate_station_delta(SAMPLE_BETAS, elev_ft=9501.0, tpi3_m=-20.0, wspd_mph=3.0, valid_utc=vt_5am, lead_h=24.0, sw_eff_wm2=0.0, tcc=0.0)
        self.assertLess(abs(d_hi - d_lo), 0.01)

        # No TPI kink at 0 m
        t_neg = t2c.calibrate_station_delta(SAMPLE_BETAS, elev_ft=7200.0, tpi3_m=-0.5, wspd_mph=2.0, valid_utc=vt_5am, lead_h=24.0, sw_eff_wm2=0.0, tcc=0.0)
        t_pos = t2c.calibrate_station_delta(SAMPLE_BETAS, elev_ft=7200.0, tpi3_m=+0.5, wspd_mph=2.0, valid_utc=vt_5am, lead_h=24.0, sw_eff_wm2=0.0, tcc=0.0)
        self.assertLess(abs(t_pos - t_neg), 0.03)

    def test_physical_invariants_cold_pool_clouds_wind_alpine_and_00z(self):
        vt_5am = dt.datetime(2026, 12, 24, 12, 0, tzinfo=dt.timezone.utc)
        vt_1pm = dt.datetime(2026, 12, 24, 20, 0, tzinfo=dt.timezone.utc)

        # 1. Calm clear canyon at 5 AM MST -> strong negative cooling
        d_canyon_clr = t2c.calibrate_station_delta(SAMPLE_BETAS, elev_ft=7750.0, tpi3_m=-150.0, wspd_mph=2.0, valid_utc=vt_5am, lead_h=24.0, sw_eff_wm2=0.0, tcc=0.0)
        self.assertLess(d_canyon_clr, -3.0)

        # 2. Overcast storm night (TCC=1.0) suppresses canyon cooling by ~80%
        d_canyon_ovc = t2c.calibrate_station_delta(SAMPLE_BETAS, elev_ft=7750.0, tpi3_m=-150.0, wspd_mph=2.0, valid_utc=vt_5am, lead_h=24.0, sw_eff_wm2=0.0, tcc=1.0)
        self.assertGreater(d_canyon_ovc, d_canyon_clr * 0.30)
        self.assertLess(abs(d_canyon_ovc), 1.5)

        # 3. Windy night (20 mph) greatly reduces calm cold-pool cooling
        d_canyon_wnd = t2c.calibrate_station_delta(SAMPLE_BETAS, elev_ft=7750.0, tpi3_m=-150.0, wspd_mph=20.0, valid_utc=vt_5am, lead_h=24.0, sw_eff_wm2=0.0, tcc=0.0)
        self.assertGreater(d_canyon_wnd, d_canyon_clr + 1.2)

        # 4. High alpine peak at 5 AM MST -> gently warmed (fixes alpine cold bias)
        d_alpine = t2c.calibrate_station_delta(SAMPLE_BETAS, elev_ft=11500.0, tpi3_m=+200.0, wspd_mph=12.0, valid_utc=vt_5am, lead_h=24.0, sw_eff_wm2=0.0, tcc=0.0)
        self.assertGreater(d_alpine, 1.5)

        # 5. Midday afternoon high is NOT over-cooled
        d_day = t2c.calibrate_station_delta(SAMPLE_BETAS, elev_ft=7000.0, tpi3_m=-10.0, wspd_mph=8.0, valid_utc=vt_1pm, lead_h=8.0, sw_eff_wm2=550.0, tcc=0.1)
        self.assertGreater(d_day, -0.5)

        # 6. 00Z run at fh=12 (valid 12Z = 5 AM) matches 12Z run at fh=24 (valid 12Z = 5 AM) to <0.01 F!
        d_00z = t2c.calibrate_station_delta(SAMPLE_BETAS, elev_ft=7750.0, tpi3_m=-150.0, wspd_mph=2.0, valid_utc=vt_5am, lead_h=12.0, sw_eff_wm2=0.0, tcc=0.0)
        self.assertAlmostEqual(d_00z, d_canyon_clr, places=2)

    def test_clamp_nan_and_missing_sw_tcc_fallbacks(self):
        t2f, hgt, wspd, vts, lhs, _sw, _tcc = _make_synthetic_domain(nt=12, ny=10, nx=10)
        t2f[3, 4, 5] = np.nan
        wspd[2, 2, 2] = np.nan
        wild_betas = {r: [100.0, 50.0, -50.0, 50.0, -50.0] for r in t2c.REGIMES}
        t2_cal, delta, stats = t2c.calibrate_t2_grid(
            t2f, hgt, 1.0, wspd, vts, lhs, wild_betas, swdown=None, tcc=None
        )
        self.assertTrue(stats["applied"])
        self.assertLessEqual(float(np.max(np.abs(delta))), t2c.CLAMP_CORR_F + 1e-5)
        self.assertTrue(np.isnan(t2_cal[3, 4, 5]))
        self.assertEqual(float(delta[3, 4, 5]), 0.0)
        self.assertTrue(np.isfinite(delta[2, 2, 2]))

    def test_strict_causality_and_zero_feedback_raw_training(self):
        st_tpi = {
            "S1": {"elev_ft": 6500.0, "tpi3_m": -120.0},
            "S2": {"elev_ft": 7200.0, "tpi3_m": -10.0},
            "S3": {"elev_ft": 11000.0, "tpi3_m": +180.0},
        }
        # Create a calibrated cycle where `woof` (calibrated) has 0 error,
        # while `woof_raw` (raw physics) has +5 F warm bias in canyon S1!
        cdoc = {
            "cycle": "2026-12-20T12Z",
            "init_hour_utc": 12,
            "physics_tag": "ysu-noahmp-snodas-v1-t2cal",
            "pairs": [
                {"var": "t2_adj", "lead_h": 24, "sid": "S1", "obs": 20.0, "woof": 20.0, "woof_raw": 25.0},
                {"var": "t2_adj", "lead_h": 24, "sid": "S2", "obs": 22.0, "woof": 22.0, "woof_raw": 24.0},
                {"var": "t2_adj", "lead_h": 24, "sid": "S3", "obs": 15.0, "woof": 15.0, "woof_raw": 13.0},
                {"var": "wspd", "lead_h": 24, "sid": "S1", "obs": 2.0, "woof": 2.0},
                {"var": "wspd", "lead_h": 24, "sid": "S2", "obs": 5.0, "woof": 5.0},
                {"var": "wspd", "lead_h": 24, "sid": "S3", "obs": 14.0, "woof": 14.0},
            ],
        }
        s = t2c.summarize_cycle_record(cdoc, st_tpi)
        self.assertIsNotNone(s)
        self.assertEqual(s["raw_physics_tag"], "ysu-noahmp-snodas-v1")
        # Must have learned from woof_raw (non-zero b vector), NOT calibrated woof (which would give b == 0)!
        self.assertGreater(max(abs(v) for v in s["regimes"]["night"]["b"]), 0.5)

        # Build 10 daily copies Dec 11..20 and verify causality + physics-tag isolation + shock decay
        cycles = []
        for day in range(11, 21):
            c_copy = json.loads(json.dumps(s))
            c_copy["cycle"] = f"2026-12-{day:02d}T12Z"
            cycles.append(c_copy)
        state = {"cycles": cycles}

        # Causal check: as_of = Dec 12T12Z -> only Dec 11 has age >= 1d (<2d), so 0 eligible -> zero beta!
        b_early, meta_early = t2c.solve_causal_betas(state, as_of_utc=dt.datetime(2026, 12, 12, 12, tzinfo=dt.timezone.utc))
        self.assertEqual(meta_early["n_cycles"]["night"], 0)
        self.assertEqual(b_early["night"], [0.0] * 5)

        # As_of = Dec 22T12Z -> all 10 cycles eligible (Dec 20 has age = 2.0 d) -> active negative canyon cooling!
        b_ok, meta_ok = t2c.solve_causal_betas(state, as_of_utc=dt.datetime(2026, 12, 22, 12, tzinfo=dt.timezone.utc))
        self.assertEqual(meta_ok["n_cycles"]["night"], 10)
        self.assertLess(b_ok["night"][0], -0.5)

        # Future physics upgrade isolation: requesting different raw_physics_tag returns exact zeros!
        b_new, _ = t2c.solve_causal_betas(state, as_of_utc=dt.datetime(2026, 12, 22, 12, tzinfo=dt.timezone.utc), raw_physics_tag="myj-noahmp-v2")
        self.assertEqual(b_new["night"], [0.0] * 5)

        # Shock decay: append 60 zero-bias days (simulating a silent upstream WRF bugfix) -> |beta| decays >85%!
        b_before = float(np.linalg.norm(b_ok["night"]))
        zero_rec = json.loads(json.dumps(s))
        zero_rec["regimes"]["night"]["b"] = [0.0] * 5
        t_base = dt.datetime(2026, 12, 21, 12, tzinfo=dt.timezone.utc)
        for k in range(60):
            z_copy = json.loads(json.dumps(zero_rec))
            z_copy["cycle"] = (t_base + dt.timedelta(days=k)).strftime("%Y-%m-%dT%HZ")
            cycles.append(z_copy)
        b_after, _ = t2c.solve_causal_betas({"cycles": cycles}, as_of_utc=t_base + dt.timedelta(days=62))
        self.assertLess(float(np.linalg.norm(b_after["night"])), 0.15 * b_before)

    def test_state_wipe_guard_on_non_404(self):
        with mock.patch.object(t2c, "_http_get_bytes", return_value=(None, 503)):
            with self.assertRaises(RuntimeError):
                t2c.load_live_state(allow_seed_on_error=False)
            # Read-only publish path (allow_seed_on_error=True) MUST degrade gracefully to seed!
            st, src = t2c.load_live_state(allow_seed_on_error=True)
            self.assertEqual(src, "seed")
            self.assertGreater(len(st.get("cycles", [])), 200)

        with mock.patch.object(t2c, "_http_get_bytes", return_value=(None, 404)):
            st, src = t2c.load_live_state(allow_seed_on_error=False)
            self.assertEqual(src, "seed")

    def test_seed_state_is_valid_and_warm(self):
        self.assertTrue(t2c.SEED_STATE_PATH.exists(), "config/woof_t2_cal_seed.json missing")
        betas, meta = t2c.fetch_causal_betas(
            as_of_utc=dt.datetime(2026, 12, 25, 12, tzinfo=dt.timezone.utc),
            state_path=t2c.SEED_STATE_PATH,
        )
        self.assertEqual(meta["tag"], t2c.CALIBRATION_TAG)
        self.assertGreaterEqual(meta["n_cycles"]["night"], 250)
        self.assertGreater(meta["eff_cycles"]["night"], 30.0)
        # Sanity check nocturnal canyon cooling sign
        self.assertLess(betas["night"][0], -0.5)
        self.assertGreater(betas["night"][2], 0.4)

    def test_verify_rolling_zero_downtime_regime_transition(self):
        # Verify derive_physics_tag distinguishes calibrated vs raw
        t_raw, _ = vr.derive_physics_tag({"profile": "wsm6-mynn-noahmp-v1", "physics_choices": '{"microphysics":"thompson-mp8","pbl":"ysu"}'})
        t_cal, l_cal = vr.derive_physics_tag({"profile": "wsm6-mynn-noahmp-v1", "physics_choices": '{"microphysics":"thompson-mp8","pbl":"ysu"}', "t2_calibration": "pure-woof-tpi3-sw-tcc-v1"})
        self.assertEqual(t_raw, "ysu-noahmp-snodas-v1")
        self.assertEqual(t_cal, "ysu-noahmp-snodas-v1-t2cal")
        self.assertIn("local T2 calibration", l_cal)

        # Simulate 10 mature raw cycles + only 2 new calibrated cycles while latest.json already has t2_calibration!
        def _fake_cyc(day_i: int, ptag: str) -> dict:
            cyc = f"2026-12-{day_i:02d}T12Z"
            return {
                "cycle": cyc, "init_hour_utc": 12, "physics_tag": ptag,
                "physics_label": "test", "final": True,
                "stations_meta": {"KSAF": {"name": "Santa Fe airport", "network": "ASOS", "elev_ft": 6345, "grid": "333 m", "in_d02": True}},
                "pairs": [
                    {"tier": "tier1", "var": "t2_adj", "cycle": cyc, "lead_h": 24, "sid": "KSAF", "obs": 25.0, "woof": 27.0, "hrrr": 28.0},
                ],
            }

        all_cycles = {f"2026-12-{d:02d}T12Z": _fake_cyc(d, t_raw) for d in range(1, 11)}
        all_cycles["2026-12-11T12Z"] = _fake_cyc(11, t_cal)
        all_cycles["2026-12-12T12Z"] = _fake_cyc(12, t_cal)

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            (td_p / "live").mkdir(parents=True)
            (td_p / "live" / "latest.json").write_text(json.dumps({
                "physics_profile": "wsm6-mynn-noahmp-v1",
                "physics_choices": '{"microphysics":"thompson-mp8","pbl":"ysu"}',
                "t2_calibration": "pure-woof-tpi3-sw-tcc-v1",
            }))
            store = vr.VerifyStore(local_root=td_p, upload=False)
            out_s = td_p / "scores.json"
            vr._rebuild_and_publish(
                store=store, all_cycles=all_cycles, window_days=30, init_hours=[12],
                leads=[24], physics_tag="auto", benchmark_keys=[], out_local=out_s,
                allow_partial=False, force_rebuild=True,
            )
            doc = json.loads(out_s.read_text())
            # Must stay on mature raw tag while calibrated tag has only 2 < MIN_DAYS (8) runs!
            self.assertEqual(doc["seasons"][0]["physics_tag"], t_raw)
            self.assertEqual(doc["seasons"][0]["runs"], 10)

            # Once 8 calibrated runs accumulate, MUST automatically switch to calibrated tag!
            for d in range(13, 19):
                all_cycles[f"2026-12-{d:02d}T12Z"] = _fake_cyc(d, t_cal)
            vr._rebuild_and_publish(
                store=store, all_cycles=all_cycles, window_days=30, init_hours=[12],
                leads=[24], physics_tag="auto", benchmark_keys=[], out_local=out_s,
                allow_partial=False, force_rebuild=True,
            )
            doc2 = json.loads(out_s.read_text())
            self.assertEqual(doc2["seasons"][0]["physics_tag"], t_cal)
            self.assertEqual(doc2["seasons"][0]["runs"], 8)

    def test_woof_to_site_nested_in_place_consistency(self):
        t2f, hgt, wspd, vts, lhs, sw, tcc = _make_synthetic_domain(nt=6, ny=12, nx=12)
        e = np.full_like(t2f, 400.0)
        dom = {
            "t2f": t2f.copy(), "hgt": hgt, "ue": (wspd / wts.MPH), "ve": np.zeros_like(wspd),
            "e": e, "rh": np.full_like(t2f, 50.0), "snow_in": np.full_like(t2f, 2.5),
            "valid_times": vts, "lead_hours": lhs, "swdown": sw, "sky": tcc,
        }
        rec = wts._apply_pure_woof_t2_cal(
            dom, dx_km=1.0, betas=SAMPLE_BETAS,
            meta={"tag": t2c.CALIBRATION_TAG, "source": "seed", "raw_physics_tag": "ysu-noahmp-snodas-v1", "last_train_cycle": "2026-12-23T12Z", "eff_cycles": {"night": 47.0}},
        )
        self.assertIsNotNone(rec)
        # Snow is 100% untouched
        np.testing.assert_array_equal(dom["snow_in"], np.full_like(t2f, 2.5))
        # Temperature changed and RH updated cleanly in [0, 100]
        self.assertGreater(float(np.max(np.abs(dom["t2f"] - t2f))), 0.1)
        self.assertTrue(np.all((dom["rh"] >= 0.0) & (dom["rh"] <= 100.0)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
