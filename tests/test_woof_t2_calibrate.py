#!/usr/bin/env python3
"""Offline unit, physics, chaos, and integration test suite for the simplified
Pure-WOOF (0% NBM) Days 1-2 T2 terrain self-calibration (`ops/woof_t2_calibrate.py`),
`ops/woof_to_site_nested.py` integration, and `ops/verify_rolling.py` zero-downtime
regime transition.

Runs completely offline in < 3 seconds:
  /tmp/icechunk-env/bin/python tests/test_woof_t2_calibrate.py
"""
from __future__ import annotations

import datetime as dt
import json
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
    "morn": [0.37, 0.14, 0.37],
    "aft": [0.22, -0.49, 0.65],
    "night": [-1.99, 0.72, 1.24],
}


def _make_synthetic_domain(nt: int = 49, ny: int = 24, nx: int = 24, init_h: int = 12):
    t0 = dt.datetime(2026, 12, 24, init_h, 0, tzinfo=dt.timezone.utc)
    vts = [t0 + dt.timedelta(hours=h) for h in range(nt)]
    lhs = [float(h) for h in range(nt)]
    yy, xx = np.mgrid[0:ny, 0:nx].astype(np.float64)
    hgt = (
        2200.0
        + 900.0 * np.exp(-((yy - 6) ** 2 + (xx - 18) ** 2) / 18.0)
        - 320.0 * np.exp(-((yy - 16) ** 2 + (xx - 8) ** 2) / 8.0)
    )
    t2f = np.full((nt, ny, nx), 32.0, dtype=np.float32)
    tcc = np.full((nt, ny, nx), 0.10, dtype=np.float32)
    return t2f, hgt.astype(np.float32), vts, lhs, tcc


class TestWoofT2Calibration(unittest.TestCase):
    def test_grid_vs_scalar_parity(self):
        t2f, hgt, vts, _lhs, tcc = _make_synthetic_domain(nt=49, ny=20, nx=20)
        tcc[20:30, :, :10] = 0.95
        tpi = t2c.compute_tpi3_grid(hgt, dx_km=1.0)
        tcc_sm = np.clip(
            np.stack([t2c.gauss_blur_2d(tcc[t], t2c.TCC_SKYVIEW_SIGMA_KM / 1.0) for t in range(49)], axis=0),
            0.0,
            1.0,
        )

        t2_orig = t2f.copy()
        t2_cal, delta, stats = t2c.calibrate_t2_grid(t2f, hgt, 1.0, vts, SAMPLE_BETAS, tcc=tcc)
        np.testing.assert_array_equal(t2f, t2_orig)
        self.assertTrue(stats["applied"])

        for h in (0, 1, 2, 6, 12, 18, 24, 36, 48):
            for iy, ix in ((6, 18), (16, 8), (12, 12), (0, 0), (19, 19)):
                d_scalar = t2c.calibrate_station_delta(
                    SAMPLE_BETAS,
                    elev_ft=float(hgt[iy, ix]) * t2c.FT_PER_M,
                    tpi3_m=float(tpi[iy, ix]),
                    valid_utc=vts[h],
                    tcc=float(tcc_sm[h, iy, ix]),
                )
                self.assertAlmostEqual(float(delta[h, iy, ix]), d_scalar, places=5)
                self.assertAlmostEqual(float(t2_cal[h, iy, ix] - t2f[h, iy, ix]), d_scalar, places=4)

    def test_sharp_cloud_edge_produces_no_333m_map_seam(self):
        t2f, hgt, vts, _lhs, tcc = _make_synthetic_domain(nt=25, ny=36, nx=36)
        hgt[:] = 2100.0
        tcc[:] = 0.0
        tcc[24, :, :18] = 1.0  # razor-sharp cloud wall across column 18 at 5 AM MST
        _t2c, delta, _ = t2c.calibrate_t2_grid(t2f, hgt, 1.0 / 3.0, vts, SAMPLE_BETAS, tcc=tcc)
        max_px_jump = float(np.max(np.abs(np.diff(delta[24], axis=1))))
        self.assertLess(max_px_jump, 0.15)

    def test_smooth_continuity_and_exact_clock_anchors(self):
        # Clock weights must sum to 1 everywhere and hit exact 1.0 at 5 AM, 11 AM, 5 PM MST
        for hr in range(24):
            vt = dt.datetime(2026, 12, 24, hr, 0, tzinfo=dt.timezone.utc)
            wm, wa, wn = t2c.clock_anchor_weights(vt)
            self.assertAlmostEqual(wm + wa + wn, 1.0, places=9)
            self.assertGreaterEqual(min(wm, wa, wn), 0.0)
        self.assertEqual(t2c.clock_anchor_weights(dt.datetime(2026, 12, 24, 12, 0, tzinfo=dt.timezone.utc)), (0.0, 0.0, 1.0))
        self.assertEqual(t2c.clock_anchor_weights(dt.datetime(2026, 12, 24, 18, 0, tzinfo=dt.timezone.utc)), (1.0, 0.0, 0.0))
        self.assertEqual(t2c.clock_anchor_weights(dt.datetime(2026, 12, 25, 0, 0, tzinfo=dt.timezone.utc)), (0.0, 1.0, 0.0))

        # No elevation step at 9,500 ft or TPI kink at 0 m
        vt_5am = dt.datetime(2026, 12, 24, 12, 0, tzinfo=dt.timezone.utc)
        d_lo = t2c.calibrate_station_delta(SAMPLE_BETAS, elev_ft=9499.0, tpi3_m=-20.0, valid_utc=vt_5am, tcc=0.0)
        d_hi = t2c.calibrate_station_delta(SAMPLE_BETAS, elev_ft=9501.0, tpi3_m=-20.0, valid_utc=vt_5am, tcc=0.0)
        self.assertLess(abs(d_hi - d_lo), 0.01)

    def test_physical_invariants_cold_pool_clouds_alpine_and_00z(self):
        vt_5am = dt.datetime(2026, 12, 24, 12, 0, tzinfo=dt.timezone.utc)
        vt_1pm = dt.datetime(2026, 12, 24, 20, 0, tzinfo=dt.timezone.utc)

        # 1. Clear canyon at 5 AM MST -> strong negative cooling
        d_canyon_clr = t2c.calibrate_station_delta(SAMPLE_BETAS, elev_ft=7750.0, tpi3_m=-150.0, valid_utc=vt_5am, tcc=0.0)
        self.assertLess(d_canyon_clr, -3.0)

        # 2. Overcast storm night (TCC=1.0) suppresses nocturnal cold-pool correction completely (0.0 F)
        d_canyon_ovc = t2c.calibrate_station_delta(SAMPLE_BETAS, elev_ft=7750.0, tpi3_m=-150.0, valid_utc=vt_5am, tcc=1.0)
        self.assertAlmostEqual(d_canyon_ovc, 0.0, places=6)

        # 3. High alpine peak at 5 AM MST -> gently warmed (fixes alpine cold bias)
        d_alpine = t2c.calibrate_station_delta(SAMPLE_BETAS, elev_ft=11500.0, tpi3_m=+200.0, valid_utc=vt_5am, tcc=0.0)
        self.assertGreater(d_alpine, 1.5)

        # 4. Midday afternoon high is NOT over-cooled
        d_day = t2c.calibrate_station_delta(SAMPLE_BETAS, elev_ft=7000.0, tpi3_m=-10.0, valid_utc=vt_1pm, tcc=0.1)
        self.assertGreater(d_day, -0.5)

        # 5. Afternoon clouds do NOT trigger nighttime cooling (clock-based anchoring!)
        d_day_ovc = t2c.calibrate_station_delta(SAMPLE_BETAS, elev_ft=7000.0, tpi3_m=-100.0, valid_utc=vt_1pm, tcc=1.0)
        d_day_clr = t2c.calibrate_station_delta(SAMPLE_BETAS, elev_ft=7000.0, tpi3_m=-100.0, valid_utc=vt_1pm, tcc=0.0)
        self.assertAlmostEqual(d_day_ovc, d_day_clr, places=6)

    def test_clamp_nan_and_missing_tcc_fallback(self):
        t2f, hgt, vts, _lhs, _tcc = _make_synthetic_domain(nt=12, ny=10, nx=10)
        t2f[3, 4, 5] = np.nan
        wild_betas = {r: [100.0, 50.0, -50.0] for r in t2c.REGIMES}
        t2_cal, delta, stats = t2c.calibrate_t2_grid(t2f, hgt, 1.0, vts, wild_betas, tcc=None)
        self.assertTrue(stats["applied"])
        self.assertLessEqual(float(np.max(np.abs(delta))), t2c.CLAMP_CORR_F + 1e-5)
        self.assertTrue(np.isnan(t2_cal[3, 4, 5]))
        self.assertEqual(float(delta[3, 4, 5]), 0.0)

    def test_strict_causality_zero_feedback_and_30d_self_healing(self):
        st_tpi = {
            "S1": {"elev_ft": 6500.0, "tpi3_m": -120.0},
            "S2": {"elev_ft": 7200.0, "tpi3_m": -10.0},
            "S3": {"elev_ft": 11000.0, "tpi3_m": +180.0},
        }
        # Calibrated `woof` has 0 error, while `woof_raw` has +5 F warm bias in canyon S1
        cdoc = {
            "cycle": "2026-12-20T12Z",
            "init_hour_utc": 12,
            "physics_tag": "ysu-noahmp-snodas-v1-t2cal",
            "pairs": [
                {"var": "t2_adj", "lead_h": 24, "sid": "S1", "obs": 20.0, "woof": 20.0, "woof_raw": 25.0},
                {"var": "t2_adj", "lead_h": 24, "sid": "S2", "obs": 22.0, "woof": 22.0, "woof_raw": 24.0},
                {"var": "t2_adj", "lead_h": 24, "sid": "S3", "obs": 15.0, "woof": 15.0, "woof_raw": 13.0},
            ],
        }
        s = t2c.summarize_cycle_record(cdoc, st_tpi)
        self.assertIsNotNone(s)
        self.assertEqual(s["raw_physics_tag"], "ysu-noahmp-snodas-v1")
        self.assertEqual(len(s["regimes"]["night"]["b"]), 3)
        self.assertGreater(max(abs(v) for v in s["regimes"]["night"]["b"]), 0.5)

        cycles = []
        for day in range(11, 21):
            c_copy = json.loads(json.dumps(s))
            c_copy["cycle"] = f"2026-12-{day:02d}T12Z"
            cycles.append(c_copy)
        state = {"cycles": cycles}

        # Causal check: age < 2.0 d excluded -> 0 cycles -> zeros
        b_early, meta_early = t2c.solve_causal_betas(state, as_of_utc=dt.datetime(2026, 12, 12, 12, tzinfo=dt.timezone.utc))
        self.assertEqual(meta_early["n_cycles"]["night"], 0)
        self.assertEqual(b_early["night"], [0.0, 0.0, 0.0])

        # Active window: all 10 cycles inside [2, 32] days
        b_ok, meta_ok = t2c.solve_causal_betas(state, as_of_utc=dt.datetime(2026, 12, 22, 12, tzinfo=dt.timezone.utc))
        self.assertEqual(meta_ok["n_cycles"]["night"], 10)
        self.assertLess(b_ok["night"][0], -0.5)

        # Future physics upgrade isolation
        b_new, _ = t2c.solve_causal_betas(state, as_of_utc=dt.datetime(2026, 12, 22, 12, tzinfo=dt.timezone.utc), raw_physics_tag="myj-noahmp-v2")
        self.assertEqual(b_new["night"], [0.0, 0.0, 0.0])

        # Exact 30-day self-healing: append 31 zero-bias days -> old bias falls completely outside window -> exact 0.0!
        zero_rec = json.loads(json.dumps(s))
        zero_rec["regimes"]["night"]["b"] = [0.0, 0.0, 0.0]
        t_base = dt.datetime(2026, 12, 21, 12, tzinfo=dt.timezone.utc)
        for k in range(31):
            z_copy = json.loads(json.dumps(zero_rec))
            z_copy["cycle"] = (t_base + dt.timedelta(days=k)).strftime("%Y-%m-%dT%HZ")
            cycles.append(z_copy)
        b_after, _ = t2c.solve_causal_betas({"cycles": cycles}, as_of_utc=t_base + dt.timedelta(days=33))
        self.assertEqual(b_after["night"], [0.0, 0.0, 0.0])

    def test_state_wipe_guard_and_schema_upgrade_fallback(self):
        with mock.patch.object(t2c, "_http_get_bytes", return_value=(None, 503)):
            with self.assertRaises(RuntimeError):
                t2c.load_live_state(allow_seed_on_error=False)
            st, src = t2c.load_live_state(allow_seed_on_error=True)
            self.assertEqual(src, "seed")
            self.assertGreater(len(st.get("cycles", [])), 200)

        # Stale v1 schema on S3 cleanly upgrades from v2 repo seed
        stale_v1 = json.dumps({"schema": "sfwx.woof_t2_cal_state/v1", "cycles": []}).encode("utf-8")
        with mock.patch.object(t2c, "_http_get_bytes", return_value=(stale_v1, 200)):
            st, src = t2c.load_live_state(allow_seed_on_error=False)
            self.assertEqual(src, "seed")
            self.assertEqual(st.get("schema"), t2c.SCHEMA_VERSION)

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
        self.assertGreaterEqual(meta["n_cycles"]["night"], 25)
        self.assertLessEqual(meta["n_cycles"]["night"], 31)
        self.assertLess(betas["night"][0], -1.0)
        self.assertGreater(betas["night"][2], 0.5)

    def test_verify_rolling_zero_downtime_regime_transition(self):
        t_raw, _ = vr.derive_physics_tag({"profile": "wsm6-mynn-noahmp-v1", "physics_choices": '{"microphysics":"thompson-mp8","pbl":"ysu"}'})
        t_cal, l_cal = vr.derive_physics_tag({"profile": "wsm6-mynn-noahmp-v1", "physics_choices": '{"microphysics":"thompson-mp8","pbl":"ysu"}', "t2_calibration": t2c.CALIBRATION_TAG})
        self.assertEqual(t_raw, "ysu-noahmp-snodas-v1")
        self.assertEqual(t_cal, "ysu-noahmp-snodas-v1-t2cal")
        self.assertIn("local T2 calibration", l_cal)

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
                "t2_calibration": t2c.CALIBRATION_TAG,
            }))
            store = vr.VerifyStore(local_root=td_p, upload=False)
            out_s = td_p / "scores.json"
            vr._rebuild_and_publish(
                store=store, all_cycles=all_cycles, window_days=30, init_hours=[12],
                leads=[24], physics_tag="auto", benchmark_keys=[], out_local=out_s,
                allow_partial=False, force_rebuild=True,
            )
            doc = json.loads(out_s.read_text())
            self.assertEqual(doc["seasons"][0]["physics_tag"], t_raw)
            self.assertEqual(doc["seasons"][0]["runs"], 10)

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
        t2f, hgt, vts, lhs, tcc = _make_synthetic_domain(nt=6, ny=12, nx=12)
        e = np.full_like(t2f, 400.0)
        dom = {
            "t2f": t2f.copy(), "hgt": hgt,
            "e": e, "rh": np.full_like(t2f, 50.0), "snow_in": np.full_like(t2f, 2.5),
            "valid_times": vts, "lead_hours": lhs, "sky": tcc,
        }
        rec = wts._apply_pure_woof_t2_cal(
            dom, dx_km=1.0, betas=SAMPLE_BETAS,
            meta={"tag": t2c.CALIBRATION_TAG, "source": "seed", "raw_physics_tag": "ysu-noahmp-snodas-v1", "last_train_cycle": "2026-12-23T12Z", "eff_cycles": {"night": 30.0}},
        )
        self.assertIsNotNone(rec)
        np.testing.assert_array_equal(dom["snow_in"], np.full_like(t2f, 2.5))
        self.assertGreater(float(np.max(np.abs(dom["t2f"] - t2f))), 0.1)
        self.assertTrue(np.all((dom["rh"] >= 0.0) & (dom["rh"] <= 100.0)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
