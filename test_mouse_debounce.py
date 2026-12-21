#!/usr/bin/env python3
"""Unit tests for ButtonDebouncer (no hardware needed)."""

import unittest

from mouse_debounce import (
    ButtonDebouncer,
    MotionFilter,
    capabilities_for_uinput,
    ecodes,
    parse_capture_buttons,
    parse_capture_size,
    region_around,
    snapshot_filename,
)

L = ecodes.BTN_LEFT
R = ecodes.BTN_RIGHT
M = ecodes.BTN_MIDDLE
W = 0.030


def feed_all(deb, events):
    """events: list of (code, value, time); returns list of (time, out_events)."""
    out = []
    for code, value, now in events:
        due = deb.tick(now)
        emitted = due + deb.feed(code, value, now)
        if emitted:
            out.append((now, emitted))
    return out


class TestButtonDebouncer(unittest.TestCase):
    def test_clean_click(self):
        d = ButtonDebouncer(W, [L])
        self.assertEqual(d.feed(L, 1, 0.000), [(L, 1)])
        self.assertEqual(d.feed(L, 0, 0.100), [])
        self.assertEqual(d.tick(0.129), [])
        self.assertEqual(d.tick(0.130), [(L, 0)])
        self.assertEqual(d.stable[L], 0)

    def test_press_chatter_becomes_one_click(self):
        d = ButtonDebouncer(W, [L])
        self.assertEqual(d.feed(L, 1, 0.000), [(L, 1)])
        # release bounce + re-press chatter
        self.assertEqual(d.feed(L, 0, 0.005), [])
        self.assertEqual(d.tick(0.010), [])
        self.assertEqual(d.feed(L, 1, 0.010), [])
        self.assertEqual(d.feed(L, 0, 0.012), [])
        self.assertEqual(d.feed(L, 0, 0.014), [])
        # window measured from the last release
        self.assertEqual(d.tick(0.041), [])
        self.assertEqual(d.tick(0.042), [(L, 0)])

    def test_hold_is_not_broken_by_release_chatter(self):
        d = ButtonDebouncer(W, [L])
        self.assertEqual(d.feed(L, 1, 0.000), [(L, 1)])
        # while holding, switch chatters: up/down glitches
        self.assertEqual(d.feed(L, 0, 1.000), [])
        self.assertEqual(d.feed(L, 1, 1.005), [])
        self.assertEqual(d.feed(L, 0, 1.007), [])
        self.assertEqual(d.feed(L, 1, 1.050), [])
        self.assertEqual(d.feed(L, 0, 1.055), [])
        # still held: no release emitted at any point
        self.assertEqual(d.tick(1.084), [])
        self.assertEqual(d.tick(1.085), [(L, 0)])

    def test_hold_release_chatter_after_real_release(self):
        d = ButtonDebouncer(W, [L])
        self.assertEqual(d.feed(L, 1, 0.000), [(L, 1)])
        # real release at 1.000, then stray presses/releases (switch chatter)
        self.assertEqual(d.feed(L, 0, 1.000), [])
        self.assertEqual(d.feed(L, 1, 1.008), [])  # swallowed
        self.assertEqual(d.feed(L, 0, 1.010), [])
        self.assertEqual(d.feed(L, 1, 1.015), [])  # swallowed
        self.assertEqual(d.feed(L, 0, 1.018), [])
        self.assertEqual(d.tick(1.047), [])
        self.assertEqual(d.tick(1.048), [(L, 0)])

    def test_normal_double_click_survives(self):
        d = ButtonDebouncer(W, [L])
        evs = [
            (L, 1, 0.000), (L, 0, 0.080),
            (L, 1, 0.160), (L, 0, 0.220),
        ]
        # tick between events so the first release is emitted before 2nd press
        out = []
        for code, value, now in evs:
            out.extend(d.tick(now))
            out.extend(d.feed(code, value, now))
        out.extend(d.tick(0.300))
        downs = [e for e in out if e == (L, 1)]
        ups = [e for e in out if e == (L, 0)]
        self.assertEqual(len(downs), 2)
        self.assertEqual(len(ups), 2)

    def test_two_buttons_independent(self):
        d = ButtonDebouncer(W, [L, R])
        self.assertEqual(d.feed(L, 1, 0.0), [(L, 1)])
        self.assertEqual(d.feed(R, 1, 0.005), [(R, 1)])
        self.assertEqual(d.feed(L, 0, 0.010), [])
        self.assertEqual(d.feed(R, 0, 0.012), [])
        self.assertEqual(d.tick(0.040), [(L, 0)])
        self.assertEqual(d.tick(0.042), [(R, 0)])

    def test_non_debounced_passthrough(self):
        d = ButtonDebouncer(W, [L])
        self.assertEqual(d.feed(M, 1, 0.0), [(M, 1)])
        self.assertEqual(d.feed(M, 0, 0.001), [(M, 0)])

    def test_stray_events_swallowed(self):
        d = ButtonDebouncer(W, [L])
        self.assertEqual(d.feed(L, 0, 0.0), [])  # stray release
        self.assertEqual(d.feed(L, 2, 0.0), [])  # autorepeat while up
        self.assertEqual(d.feed(L, 1, 0.1), [(L, 1)])
        self.assertEqual(d.feed(L, 1, 0.2), [])  # duplicate press
        self.assertEqual(d.feed(L, 0, 0.3), [])
        self.assertEqual(d.feed(L, 0, 0.301), [])  # duplicate release
        self.assertEqual(d.tick(0.330), [(L, 0)])

    def test_quick_press_release_press_within_window_merges(self):
        # Documented trade-off: a double click whose release->press gap is
        # shorter than the window is treated as chatter (one long click).
        d = ButtonDebouncer(W, [L])
        self.assertEqual(d.feed(L, 1, 0.0), [(L, 1)])
        self.assertEqual(d.feed(L, 0, 0.010), [])
        self.assertEqual(d.feed(L, 1, 0.020), [])
        self.assertEqual(d.feed(L, 0, 0.030), [])
        self.assertEqual(d.tick(0.060), [(L, 0)])


class TestMotionFilter(unittest.TestCase):
    X = ecodes.REL_X
    Y = ecodes.REL_Y

    def test_disabled_passthrough(self):
        f = MotionFilter(0)
        self.assertEqual(f.feed(self.X, 7), 7)
        self.assertEqual(f.feed(self.X, -3), -3)

    def test_constant_motion_unchanged(self):
        f = MotionFilter(3)
        outs = [f.feed(self.X, 10) for _ in range(12)]
        tail = [f.feed(self.X, 0) for _ in range(3)]
        self.assertEqual(sum(outs) + sum(tail), 120)
        # after the short ramp-up every sample is exactly 10
        self.assertEqual(outs[-5:], [10] * 5)

    def test_displacement_is_conserved(self):
        f = MotionFilter(3)
        deltas = [3, -1, 12, -7, 2, 0, 5, -4, 9, -2]
        outs = [f.feed(self.X, d) for d in deltas]
        # flush the filter; every count must come out
        outs += [f.feed(self.X, 0) for _ in range(4)]
        total_out = sum(outs) + f.frac[self.X]
        self.assertAlmostEqual(total_out, sum(deltas))

    def test_spike_is_spread(self):
        f = MotionFilter(3)
        deltas = [0, 0, 0, 90, 0, 0, 0, 0]
        outs = [f.feed(self.X, d) for d in deltas]
        # the 90-count spike is spread over ~3 samples instead of one jump
        self.assertLess(max(outs), 90)
        self.assertEqual(sum(outs) + int(f.frac[self.X]), 90)

    def test_alternating_jitter_is_damped(self):
        f = MotionFilter(3)
        raw = [1, -1] * 20
        outs = [f.feed(self.X, d) for d in raw]
        # net raw displacement is 0; output must not drift
        self.assertLessEqual(abs(sum(outs)), 1)
        self.assertLess(sum(abs(o) for o in outs), sum(abs(d) for d in raw))

    def test_axes_are_independent(self):
        f = MotionFilter(3)
        # first sample is spread over the window, not dropped
        self.assertEqual(f.feed(self.X, 9), 3)
        self.assertEqual(f.feed(self.Y, -6), -2)
        self.assertEqual(f.feed(self.X, 9), 6)
        self.assertEqual(f.feed(self.Y, -6), -4)

    def test_other_rel_codes_untouched(self):
        f = MotionFilter(3)
        self.assertEqual(f.feed(ecodes.REL_WHEEL, 1), 1)


class TestCaptureHelpers(unittest.TestCase):
    def test_region_centered(self):
        self.assertEqual(region_around(500, 400, 240, 160, (0, 0, 1920, 1080)),
                         (380, 320, 240, 160))

    def test_region_clamped_to_screen_edges(self):
        # top-left corner
        self.assertEqual(region_around(10, 5, 240, 160, (0, 0, 1920, 1080)),
                         (0, 0, 240, 160))
        # bottom-right corner
        self.assertEqual(region_around(1910, 1070, 240, 160, (0, 0, 1920, 1080)),
                         (1680, 920, 240, 160))

    def test_region_clamped_on_secondary_monitor(self):
        self.assertEqual(
            region_around(50, 50, 240, 160, (1920, 0, 1920, 1080)),
            (1920, 0, 240, 160),
        )

    def test_region_shrinks_to_tiny_screen(self):
        self.assertEqual(region_around(10, 10, 240, 160, (0, 0, 100, 80)),
                         (0, 0, 100, 80))

    def test_snapshot_filename(self):
        import datetime
        when = datetime.datetime(2026, 12, 21, 16, 5, 9, 123000)
        self.assertEqual(
            snapshot_filename("/tmp/shots", when, "left", 7),
            "/tmp/shots/20261221-160509-123_007_left.png",
        )

    def test_parse_capture_size(self):
        self.assertEqual(parse_capture_size("240x160"), (240, 160))
        self.assertEqual(parse_capture_size("300X200"), (300, 200))
        with self.assertRaises(SystemExit):
            parse_capture_size("big")
        with self.assertRaises(SystemExit):
            parse_capture_size("0x10")

    def test_parse_capture_buttons(self):
        self.assertEqual(parse_capture_buttons("left"),
                         {ecodes.BTN_LEFT})
        self.assertEqual(parse_capture_buttons("left,middle"),
                         {ecodes.BTN_LEFT, ecodes.BTN_MIDDLE})
        self.assertIn(ecodes.BTN_EXTRA, parse_capture_buttons("any"))
        with self.assertRaises(SystemExit):
            parse_capture_buttons("nope")


class FakeDevice:
    def __init__(self):
        self.caps = {
            ecodes.EV_KEY: [ecodes.BTN_LEFT],
            ecodes.EV_REL: [
                ecodes.REL_X,
                ecodes.REL_Y,
                ecodes.REL_WHEEL,
                ecodes.REL_WHEEL_HI_RES,
                ecodes.REL_HWHEEL,
                ecodes.REL_HWHEEL_HI_RES,
            ],
        }

    def capabilities(self):
        return {k: list(v) for k, v in self.caps.items()}


class TestWheelCapabilities(unittest.TestCase):
    def test_default_keeps_hi_res(self):
        caps = capabilities_for_uinput(FakeDevice())
        self.assertIn(ecodes.REL_WHEEL_HI_RES, caps[ecodes.EV_REL])
        self.assertIn(ecodes.REL_HWHEEL_HI_RES, caps[ecodes.EV_REL])
        self.assertIn(ecodes.REL_WHEEL, caps[ecodes.EV_REL])

    def test_classic_strips_only_hi_res(self):
        caps = capabilities_for_uinput(FakeDevice(), classic_wheel=True)
        rels = set(caps[ecodes.EV_REL])
        self.assertEqual(
            rels,
            {ecodes.REL_X, ecodes.REL_Y, ecodes.REL_WHEEL, ecodes.REL_HWHEEL},
        )


if __name__ == "__main__":
    unittest.main()
