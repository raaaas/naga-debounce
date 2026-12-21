#!/usr/bin/env python3
"""Generate the README diagrams (docs/how-it-works.svg, docs/motion-smoothing.svg)."""

import os

OUT = os.path.dirname(os.path.abspath(__file__))

BLUE = "#2563eb"
RED = "#dc2626"
GREEN = "#16a34a"
TEXT = "#1f2937"
MUTED = "#6b7280"


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text(x, y, s, size=13, fill=TEXT, weight="normal", anchor="start"):
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" '
        f'font-weight="{weight}" text-anchor="{anchor}">{esc(s)}</text>'
    )


def waveform(x_of, y_hi, y_lo, levels, color, width=2.6):
    """levels: list of (t_ms, 0|1) edges starting at t=0."""
    pts = []
    cur = 0
    for t, val in levels:
        pts.append((x_of(t), y_hi if cur else y_lo))
        cur = val
        pts.append((x_of(t), y_hi if cur else y_lo))
    pts.append((x_of(levels[-1][0] + 70), y_hi if cur else y_lo))
    p = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    return (
        f'<polyline points="{p}" fill="none" stroke="{color}" '
        f'stroke-width="{width}" stroke-linejoin="round" stroke-linecap="round"/>'
    )


def how_it_works():
    W, H = 980, 640
    X0, X1 = 150.0, 930.0
    TMAX = 540.0
    k = (X1 - X0) / TMAX

    def x(t):
        return X0 + t * k

    parts = []
    parts.append(
        f'<rect width="{W}" height="{H}" rx="14" fill="#ffffff" stroke="#e5e7eb"/>'
    )
    parts.append(
        text(30, 40, "naga-debounce: one click-and-hold with a worn switch",
             size=23, weight="700")
    )
    parts.append(
        text(30, 64,
             "Press goes through instantly. Release is held back 30 ms; any bounce inside that window is swallowed.",
             size=13, fill=MUTED)
    )

    # ---- 1. raw switch ----
    y_hi, y_lo = 118, 176
    parts.append(
        text(30, 100, "1. RAW SWITCH  —  chatter on press, glitch releases while held, bounce on release",
             size=13, weight="600")
    )
    # glitch highlight regions
    for a, b, label, lx in [
        (0, 24, "phantom clicks", x(26)),
        (298, 320, "hold glitches", x(260)),
        (428, 446, "release bounce", x(430)),
    ]:
        parts.append(
            f'<rect x="{x(a):.1f}" y="{y_hi - 8}" width="{(b - a) * k:.1f}" '
            f'height="{y_lo - y_hi + 16}" fill="#fee2e2" opacity="0.85" rx="3"/>'
        )
        parts.append(text(lx, y_lo + 28, label, size=11, fill=RED, weight="600"))
    raw = [(0, 1), (8, 0), (12, 1), (18, 0), (22, 1), (300, 0), (306, 1),
           (312, 0), (318, 1), (430, 0), (437, 1), (444, 0)]
    parts.append(waveform(x, y_hi, y_lo, raw, BLUE))

    # ---- 2. before ----
    by_hi, by_lo = 244, 302
    parts.append(
        text(30, 226, "2. BEFORE  —  the OS receives every edge",
             size=13, weight="600")
    )
    before = [(0, 1), (8, 0), (12, 1), (18, 0), (22, 1), (300, 0), (306, 1),
              (312, 0), (318, 1), (430, 0), (437, 1), (444, 0)]
    parts.append(waveform(x, by_hi, by_lo, before, RED))
    for a, b, label, lx in [
        (0, 22, "double-click", x(0)),
        (298, 320, "hold dropped", x(235)),
        (428, 446, "extra clicks", x(420)),
    ]:
        parts.append(
            f'<path d="M {x(a):.1f} {by_lo + 6} q {(b - a) * k / 2:.1f} 10 {(b - a) * k:.1f} 0" '
            f'fill="none" stroke="{RED}" stroke-width="1.4"/>'
        )
        parts.append(text(lx, by_lo + 32, label, size=11, fill=RED, weight="600"))

    # ---- 3. after ----
    ay_hi, ay_lo = 392, 450
    parts.append(
        text(30, 374, "3. AFTER  —  naga-debounce output",
             size=13, weight="600")
    )
    # release window shading
    parts.append(
        f'<rect x="{x(444):.1f}" y="{ay_hi - 8}" width="{(474 - 444) * k:.1f}" '
        f'height="{ay_lo - ay_hi + 16}" fill="#dcfce7" rx="3"/>'
    )
    after = [(0, 1), (474, 0)]
    parts.append(waveform(x, ay_hi, ay_lo, after, GREEN, width=3.0))
    parts.append(
        f'<line x1="{x(444):.1f}" y1="{ay_hi - 8}" x2="{x(444):.1f}" y2="{ay_lo + 8}" '
        f'stroke="{GREEN}" stroke-width="1.2" stroke-dasharray="3 3"/>'
    )
    parts.append(
        f'<line x1="{x(474):.1f}" y1="{ay_hi - 8}" x2="{x(474):.1f}" y2="{ay_lo + 8}" '
        f'stroke="{GREEN}" stroke-width="1.2" stroke-dasharray="3 3"/>'
    )
    # annotations
    parts.append(
        f'<circle cx="{x(0):.1f}" cy="{ay_hi}" r="4.5" fill="{GREEN}"/>'
    )
    parts.append(
        text(x(0), ay_lo + 28, "press forwarded immediately (0 ms delay)", size=11,
             fill=GREEN, weight="600")
    )
    parts.append(
        text(x(200), ay_hi - 16, "all chatter swallowed, hold stays held", size=11,
             fill=GREEN, weight="600")
    )
    parts.append(
        text(x(474), ay_hi - 16, "release at 474 ms", size=11,
             fill=GREEN, weight="600", anchor="end")
    )
    parts.append(
        text(x(459), ay_lo + 28, "30 ms window", size=11, fill=GREEN, weight="600",
             anchor="middle")
    )
    parts.append(
        text(x(0), ay_lo + 50,
             "Result: 1 press, 1 continuous hold, 1 release  (no phantom double-click, no dropped drag)",
             size=12, fill=TEXT, weight="600")
    )

    # ---- time axis ----
    axis_y = 524
    parts.append(
        f'<line x1="{X0}" y1="{axis_y}" x2="{X1}" y2="{axis_y}" stroke="#9ca3af" stroke-width="1.2"/>'
    )
    for t in range(0, 501, 50):
        major = t % 100 == 0
        h = 7 if major else 4
        parts.append(
            f'<line x1="{x(t):.1f}" y1="{axis_y}" x2="{x(t):.1f}" y2="{axis_y + h}" '
            f'stroke="#9ca3af" stroke-width="1.2"/>'
        )
        if major:
            parts.append(
                text(x(t), axis_y + 22, f"{t} ms", size=11, fill=MUTED, anchor="middle")
            )

    # ---- rule box ----
    parts.append(
        '<rect x="30" y="562" width="920" height="60" rx="10" fill="#f8fafc" stroke="#e2e8f0"/>'
    )
    parts.append(
        text(46, 584, "RULE   press → emit immediately      release → start 30 ms timer",
             size=12, fill=TEXT, weight="700")
    )
    parts.append(
        text(46, 606,
             "press inside timer → cancel release + swallow press (hold survives, chatter becomes one click)      timer expires → emit release",
             size=12, fill=TEXT)
    )

    with open(os.path.join(OUT, "how-it-works.svg"), "w") as f:
        f.write(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
            f'viewBox="0 0 {W} {H}" font-family="Segoe UI, Helvetica, Arial, sans-serif">\n'
            + "\n".join(parts)
            + "\n</svg>\n"
        )


def motion_smoothing():
    W, H = 980, 330
    parts = []
    parts.append(
        f'<rect width="{W}" height="{H}" rx="14" fill="#ffffff" stroke="#e5e7eb"/>'
    )
    parts.append(
        text(30, 38, "Optional bad-surface fix: 3-sample motion smoothing (--surface-fix)",
             size=19, weight="700")
    )
    parts.append(
        text(30, 60,
             "A single 90-count sensor spike on a poor surface is spread across 3 samples; total displacement stays exact.",
             size=12, fill=MUTED)
    )

    # Left chart: raw deltas as bars
    def bars(ox, title, values, color):
        parts.append(text(ox, 96, title, size=13, weight="600"))
        base = 250
        maxv = 90.0
        bw = 34
        gap = 14
        for i, v in enumerate(values):
            h = v / maxv * 120
            bx = ox + i * (bw + gap)
            parts.append(
                f'<rect x="{bx}" y="{base - h:.1f}" width="{bw}" height="{h:.1f}" '
                f'fill="{color}" rx="4"/>'
            )
            parts.append(
                text(bx + bw / 2, base - h - 6, str(v), size=11, fill=TEXT, anchor="middle")
            )
        parts.append(
            f'<line x1="{ox - 8}" y1="{base}" x2="{ox + len(values) * (bw + gap) - gap + 8}" '
            f'y2="{base}" stroke="#9ca3af" stroke-width="1.2"/>'
        )
        parts.append(text(ox, base + 20, "per-event X delta", size=11, fill=MUTED))

    bars(70, "RAW sensor events (one 90-count spike)", [0, 0, 90, 0, 0, 0, 0], RED)
    parts.append(text(440, 190, "→", size=34, fill=MUTED, weight="700"))
    bars(540, "AFTER --surface-fix (3-sample average)", [0, 0, 30, 30, 30, 0, 0], GREEN)

    parts.append(
        text(30, 308,
             "Use --smooth N for a different window. Off by default; combine with button debounce in the same run.",
             size=12, fill=MUTED)
    )

    with open(os.path.join(OUT, "motion-smoothing.svg"), "w") as f:
        f.write(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
            f'viewBox="0 0 {W} {H}" font-family="Segoe UI, Helvetica, Arial, sans-serif">\n'
            + "\n".join(parts)
            + "\n</svg>\n"
        )


if __name__ == "__main__":
    how_it_works()
    motion_smoothing()
    print("wrote docs/how-it-works.svg and docs/motion-smoothing.svg")
