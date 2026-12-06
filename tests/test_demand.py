"""Tests for the pure demand and discovery logic (no Home Assistant needed).

Run from the repo root:  python3 -m unittest discover -s tests
"""

import importlib.util
import pathlib
import sys
import unittest

PKG = pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "faikout_ac"


def _load(name):
    spec = importlib.util.spec_from_file_location(f"faikout_{name}", PKG / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


demand = _load("demand")
discovery = _load("discovery")


class InterpolateTest(unittest.TestCase):
    curve = [(-5, 80), (0, 75), (5, 65), (10, 55), (15, 30)]

    def test_clamps_and_interpolates(self):
        f = demand.interpolate_curve
        self.assertEqual(f(self.curve, -10), 80)
        self.assertEqual(f(self.curve, 20), 30)
        self.assertEqual(f(self.curve, 2.5), 70)
        self.assertEqual(f(list(reversed(self.curve)), 12.5), 42.5)


class CalculateTest(unittest.TestCase):
    def setUp(self):
        self.cfg = demand.DemandConfig()

    def test_base_only_when_room_at_setpoint(self):
        r = demand.calculate_demand(self.cfg, 5, 21.0, 21.0, 0.3)
        self.assertEqual((r.base, r.boost, r.taper, r.demand), (65, 0, 0, 65))

    def test_boost_takes_highest_matching_stage(self):
        r = demand.calculate_demand(self.cfg, 5, 20.3, 21.0, 0.3)
        self.assertEqual((r.boost, r.boost_stage, r.demand), (10, 0.6, 75))
        r = demand.calculate_demand(self.cfg, 5, 20.6, 21.0, 0.3)
        self.assertEqual((r.boost, r.demand), (5, 70))

    def test_boost_capped_at_max(self):
        r = demand.calculate_demand(self.cfg, -10, 19, 21, 0.3)
        self.assertEqual(r.demand, 90)
        self.cfg.max_demand = 85
        self.assertEqual(demand.calculate_demand(self.cfg, -10, 19, 21, 0.3).demand, 85)

    def test_taper_linear_up_to_guard_threshold(self):
        # threshold = 21 + 0.3 + 0.1 = 21.4; room 21.2 → half of 15
        r = demand.calculate_demand(self.cfg, 5, 21.2, 21.0, 0.3)
        self.assertAlmostEqual(r.taper, 7.5)
        self.assertEqual(r.demand, 60)  # 57.5 rounded to the 5 % step

    def test_taper_uses_default_autor(self):
        r = demand.calculate_demand(self.cfg, 5, 21.2, 21.0, None)
        self.assertAlmostEqual(r.taper, 7.5)

    def test_min_clamp_and_group_floor(self):
        r = demand.calculate_demand(self.cfg, 20, 21, 21, 0.3)
        self.assertEqual(r.demand, 30)
        r = demand.calculate_demand(self.cfg, 20, 21, 21, 0.3, [45, 40])
        self.assertEqual((r.group_floor, r.demand), (45, 45))

    def test_no_setpoint_skips_boost_and_taper(self):
        r = demand.calculate_demand(self.cfg, 5, 18, None, None)
        self.assertEqual(r.demand, 65)

    def test_short_curve_raises(self):
        self.cfg.curve = [(0, 50)]
        with self.assertRaises(ValueError):
            demand.calculate_demand(self.cfg, 5, 21, 21, 0.3)


class DemandStepTest(unittest.TestCase):
    def test_nearest_step_half_up(self):
        f = demand.to_demand_step
        self.assertEqual([f(v) for v in (72.4, 72.5, 74, 69, 57.5, 30, 100)], [70, 75, 75, 70, 60, 30, 100])

    def test_stays_within_limits(self):
        f = demand.to_demand_step
        self.assertEqual(f(10), 30)
        self.assertEqual(f(120), 100)
        self.assertEqual(f(31, 32, 95), 35)  # min 32 → lowest allowed step is 35
        self.assertEqual(f(96, 30, 97), 95)  # max 97 → highest allowed step is 95

    def test_user_case(self):
        cfg = demand.DemandConfig()
        # 5.5 °C outside, 1.0 K / 0.5 K below 22 °C: 64 % + 10 % / + 5 %
        self.assertEqual(demand.calculate_demand(cfg, 5.5, 21.0, 22.0, 0.3).demand, 75)
        self.assertEqual(demand.calculate_demand(cfg, 5.5, 21.5, 22.0, 0.3).demand, 70)

    def test_group_floor_on_step(self):
        cfg = demand.DemandConfig()
        r = demand.calculate_demand(cfg, 20, 21, 21, 0.3, [42])
        self.assertEqual(r.demand, 45)


class GuardTest(unittest.TestCase):
    def test_on_off_hysteresis(self):
        g = demand.guard_transition
        self.assertIsNone(g(False, 21.39, 21, 0.3))
        self.assertTrue(g(False, 21.4, 21, 0.3))
        self.assertIsNone(g(True, 21.1, 21, 0.3))
        self.assertFalse(g(True, 21.0, 21, 0.3))
        self.assertIsNone(g(False, 30, None, None))


class RateLimiterTest(unittest.TestCase):
    def test_delays(self):
        cfg = demand.DemandConfig(delay_increase=300, delay_reduce=0)
        lim = demand.DemandRateLimiter()
        self.assertEqual(lim.remaining(cfg, 60, 1000), 0)  # first send immediately
        lim.mark_sent(60, 1000)
        self.assertEqual(lim.remaining(cfg, 60, 1001), -1)  # unchanged
        self.assertEqual(lim.remaining(cfg, 70, 1100), 200)  # increase held
        self.assertEqual(lim.remaining(cfg, 70, 1300), 0)
        self.assertEqual(lim.remaining(cfg, 50, 1001), 0)  # reduce immediately


class PairsTest(unittest.TestCase):
    def test_roundtrip(self):
        pairs = demand.parse_pairs(" -5:80, 0:75;\n2.5 : 70 ,")
        self.assertEqual(pairs, [(-5, 80), (0, 75), (2.5, 70)])
        self.assertEqual(demand.format_pairs(pairs), "-5:80, 0:75, 2.5:70")

    def test_invalid(self):
        for bad in ("5-80", "a:1"):
            with self.assertRaises(ValueError):
                demand.parse_pairs(bad)


class TopicsTest(unittest.TestCase):
    def test_default_layout(self):
        t = discovery.Topics("ABC123", "Faikout", discovery.TopicConfig())
        self.assertEqual(t.status, "state/ABC123/status")
        self.assertEqual(t.command("demand"), "command/ABC123/demand")
        self.assertEqual(t.setting("heatback"), "setting/ABC123/heatback")

    def test_prefix_host_and_app(self):
        cfg = discovery.TopicConfig(prefixapp=True, prefixhost=True)
        t = discovery.Topics("ABC123", "Faikout", cfg)
        self.assertEqual(t.status, "Faikout/ABC123/state/status")
        cfg = discovery.TopicConfig(prefixapp=True)
        self.assertEqual(discovery.Topics("ABC123", "Faikout", cfg).status, "state/Faikout/ABC123/status")

    def test_parse_pages(self):
        page0 = '<a href="/">Home</a> Faikout<small>v1</small><h1>ABC123 something</h1>'
        self.assertEqual(discovery.parse_device_id(page0), ("ABC123", "Faikout"))
        with self.assertRaises(ValueError):
            discovery.parse_device_id("<html></html>")
        page3 = ('<input id="topicstate" value=""><input value="cmd" id="topiccommand">'
                 '<input type="checkbox" id="prefixhost" checked>')
        cfg = discovery.parse_topic_config(page3)
        self.assertEqual(cfg, discovery.TopicConfig("cmd", "setting", "", False, True))
        self.assertEqual(discovery.Topics("X", "", cfg).status, "X/status")


if __name__ == "__main__":
    unittest.main()


def test_raw_demand_is_unrounded_and_taper_linear() -> None:
    cfg = demand.DemandConfig(boost_enabled=False)
    # 5 °C outdoor: base 65; room 0.2 K above setpoint (threshold +0.4) → taper 7.5
    res = demand.calculate_demand(cfg, 5, 21.2, 21.0, 0.3)
    assert abs(res.raw - 57.5) < 1e-9
    assert res.demand == 60
