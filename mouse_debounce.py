#!/usr/bin/env python3
"""Debounce mouse button chatter while keeping normal clicks and holds intact.

Reads the physical mouse through evdev, grabs it, and re-emits its events
through a virtual uinput device.  Only button events are touched:

  * A press is forwarded immediately (no added latency on press).
  * A release is deferred by a small window (default 30 ms).
    - If the button is pressed again inside that window, the pending release
      is cancelled and the new press is swallowed.  A release bounce during a
      hold therefore does not break the hold, and press chatter collapses into
      one clean click.
    - Otherwise the release is emitted when the window expires.

Usage:
    python3 mouse_debounce.py                # auto-detect Razer mouse
    python3 mouse_debounce.py --list         # show candidate devices
    python3 mouse_debounce.py --device /dev/input/event2 --window-ms 30
    python3 mouse_debounce.py --buttons left,right,middle
"""

import argparse
import ctypes
import ctypes.util
import datetime
import os
import select
import signal
import sys
import time

from collections import deque

import evdev
from evdev import InputDevice, UInput, ecodes

# Mouse button codes that can be debounced.
BUTTON_CODES = {
    "left": ecodes.BTN_LEFT,
    "right": ecodes.BTN_RIGHT,
    "middle": ecodes.BTN_MIDDLE,
    "side": ecodes.BTN_SIDE,
    "extra": ecodes.BTN_EXTRA,
    "forward": ecodes.BTN_FORWARD,
    "back": ecodes.BTN_BACK,
    "task": ecodes.BTN_TASK,
}
DEFAULT_BUTTONS = ",".join(BUTTON_CODES)


class ButtonDebouncer:
    """Per-button chatter filter.

    Timestamps are plain seconds (float) supplied by the caller, which keeps
    the state machine testable without sleeping or touching real devices.
    """

    def __init__(self, window_s, buttons):
        self.window = float(window_s)
        self.buttons = set(buttons)
        # stable state: the state the OS currently sees (1 = held, 0 = up)
        self.stable = {code: 0 for code in self.buttons}
        # code -> monotonic deadline for a deferred release
        self.pending_up = {}

    def next_deadline(self):
        return min(self.pending_up.values()) if self.pending_up else None

    def feed(self, code, value, now):
        """Handle one EV_KEY event.

        Returns a list of (code, value) pairs to emit.  Unknown codes and
        repeated presses/releases are passed through or swallowed as needed.
        """
        if code not in self.buttons:
            return [(code, value)]

        if value == 1:  # press
            self.pending_up.pop(code, None)
            if self.stable[code] == 0:
                self.stable[code] = 1
                return [(code, 1)]
            # Already held: duplicate press (chatter) -> swallow.
            return []

        if value == 0:  # release
            if self.stable[code] == 1 and code not in self.pending_up:
                self.pending_up[code] = now + self.window
            # If stable state is already up, this is a stray release -> swallow.
            return []

        # Autorepeat (value 2): only forward while the button is held.
        if self.stable[code] == 1:
            return [(code, value)]
        return []

    def tick(self, now):
        """Emit any deferred releases whose window has expired."""
        out = []
        for code in sorted(self.pending_up, key=lambda c: self.pending_up[c]):
            if self.pending_up[code] <= now:
                del self.pending_up[code]
                if self.stable[code] == 1:
                    self.stable[code] = 0
                    out.append((code, 0))
        return out


class MotionFilter:
    """Per-axis moving average for REL_X/REL_Y with exact displacement.

    Helps with sensors that jitter or lose tracking on poor surfaces
    (glass, reflective or uneven desks).  A window of 1 disables smoothing.
    Fractional remainders are accumulated so slow movement is never lost.
    """

    def __init__(self, samples):
        self.samples = max(1, int(samples))
        # Prime with zeros so the very first delta is averaged over the full
        # window too; this keeps total displacement exact.
        self.history = {
            ecodes.REL_X: deque([0] * (self.samples - 1), maxlen=self.samples),
            ecodes.REL_Y: deque([0] * (self.samples - 1), maxlen=self.samples),
        }
        self.frac = {ecodes.REL_X: 0.0, ecodes.REL_Y: 0.0}

    def feed(self, code, value):
        """Return the delta to emit for one REL_X/REL_Y event."""
        if self.samples <= 1 or code not in self.history:
            return value
        hist = self.history[code]
        hist.append(value)
        avg = sum(hist) / len(hist)
        self.frac[code] += avg
        out = int(self.frac[code])  # truncate toward zero
        self.frac[code] -= out
        return out


def find_candidate_devices(name_filter):
    """Return input devices that look like the physical mouse."""
    candidates = []
    for path in sorted(evdev.list_devices()):
        try:
            dev = InputDevice(path)
        except OSError:
            continue
        try:
            keys = dev.capabilities().get(ecodes.EV_KEY, [])
            rels = dev.capabilities().get(ecodes.EV_REL, [])
            if ecodes.BTN_LEFT not in keys or ecodes.REL_X not in rels:
                continue
            # Ignore virtual devices created by this tool (or any uinput one).
            phys = dev.phys or ""
            if "py-evdev-uinput" in phys or "uinput" in dev.name.lower():
                continue
            if name_filter and name_filter.lower() not in dev.name.lower():
                continue
            candidates.append(dev)
        except OSError:
            continue
    return candidates


def pick_device(args):
    if args.device:
        dev = InputDevice(args.device)
        print(f"Using device {args.device}: {dev.name}", file=sys.stderr)
        return dev

    candidates = find_candidate_devices(args.name)
    if not candidates:
        names = []
        for path in sorted(evdev.list_devices()):
            try:
                d = InputDevice(path)
                names.append(f"  {path}: {d.name}")
            except OSError:
                pass
        sys.exit(
            "No matching mouse found"
            + (f" (filter: {args.name!r})" if args.name else "")
            + ".\nAvailable devices:\n"
            + "\n".join(names)
            + "\nUse --device /dev/input/eventN to choose one."
        )
    if len(candidates) > 1:
        listing = "\n".join(f"  {d.path}: {d.name}" for d in candidates)
        sys.exit(
            "Multiple matching mice found:\n"
            + listing
            + "\nPick one with --device /dev/input/eventN."
        )
    dev = candidates[0]
    print(f"Using device {dev.path}: {dev.name}", file=sys.stderr)
    return dev


def capabilities_for_uinput(dev, classic_wheel=False):
    """Copy the physical device capabilities, minus ones uinput ignores."""
    caps = {}
    skip = {ecodes.EV_SYN, ecodes.EV_FF}
    hi_res_rels = {ecodes.REL_WHEEL_HI_RES, ecodes.REL_HWHEEL_HI_RES}
    for etype, codes in dev.capabilities().items():
        if etype in skip:
            continue
        codes = list(codes)
        if classic_wheel and etype == ecodes.EV_REL:
            codes = [c for c in codes if c not in hi_res_rels]
        if codes:
            caps[etype] = codes
    return caps


def parse_buttons(spec):
    codes = []
    for part in spec.split(","):
        name = part.strip().lower()
        if not name:
            continue
        if name not in BUTTON_CODES:
            choices = ", ".join(BUTTON_CODES)
            raise SystemExit(f"Unknown button {name!r}. Choose from: {choices}")
        codes.append(BUTTON_CODES[name])
    if not codes:
        raise SystemExit("No buttons selected.")
    return codes


def button_name_for(code):
    for name, btn_code in BUTTON_CODES.items():
        if btn_code == code:
            return name
    return str(code)


def parse_capture_buttons(spec):
    """Parse --capture-button; 'any' selects all known mouse buttons."""
    if spec.strip().lower() == "any":
        return set(BUTTON_CODES.values())
    return set(parse_buttons(spec))


def region_around(cx, cy, width, height, bounds):
    """Return (left, top, width, height) of a box centered on (cx, cy).

    bounds is (origin_x, origin_y, screen_w, screen_h); the box is clamped so
    it never leaves the screen.
    """
    ox, oy, sw, sh = bounds
    w = max(1, min(int(width), int(sw)))
    h = max(1, min(int(height), int(sh)))
    left = int(cx) - w // 2
    top = int(cy) - h // 2
    left = max(ox, min(left, ox + sw - w))
    top = max(oy, min(top, oy + sh - h))
    return left, top, w, h


def snapshot_filename(directory, when, button, seq=0):
    stamp = when.strftime("%Y%m%d-%H%M%S") + f"-{when.microsecond // 1000:03d}"
    return os.path.join(directory, f"{stamp}_{seq:03d}_{button}.png")


def _get_cursor_pos_x11():
    """Query the X server for the pointer position; returns (x, y) or None."""
    try:
        lib_name = ctypes.util.find_library("X11") or "libX11.so.6"
        x11 = ctypes.CDLL(lib_name)
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x11.XDefaultRootWindow.restype = ctypes.c_ulong
        x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        x11.XQueryPointer.restype = ctypes.c_int
        x11.XQueryPointer.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_uint),
        ]
        x11.XCloseDisplay.argtypes = [ctypes.c_void_p]

        display = x11.XOpenDisplay(None)
        if not display:
            return None
        try:
            root = x11.XDefaultRootWindow(display)
            root_ret = ctypes.c_ulong()
            child_ret = ctypes.c_ulong()
            root_x = ctypes.c_int()
            root_y = ctypes.c_int()
            win_x = ctypes.c_int()
            win_y = ctypes.c_int()
            mask = ctypes.c_uint()
            ok = x11.XQueryPointer(
                display,
                root,
                ctypes.byref(root_ret),
                ctypes.byref(child_ret),
                ctypes.byref(root_x),
                ctypes.byref(root_y),
                ctypes.byref(win_x),
                ctypes.byref(win_y),
                ctypes.byref(mask),
            )
            if not ok:
                return None
            return int(root_x.value), int(root_y.value)
        finally:
            x11.XCloseDisplay(display)
    except Exception:
        return None


def get_cursor_pos():
    pos = _get_cursor_pos_x11()
    if pos is not None:
        return pos
    # Fallback for Wayland/XWayland setups where xdotool can ask the compositor.
    try:
        import subprocess

        out = subprocess.check_output(
            ["xdotool", "getmouselocation", "--shell"], stderr=subprocess.DEVNULL
        ).decode()
        vals = dict(
            line.split("=", 1) for line in out.strip().splitlines() if "=" in line
        )
        return int(vals["X"]), int(vals["Y"])
    except Exception:
        return None


class ScreenCapturer:
    """Capture a screenshot around the mouse pointer into a directory."""

    def __init__(self, directory, width=240, height=160):
        self.directory = directory
        self.width = int(width)
        self.height = int(height)
        self.seq = 0
        os.makedirs(self.directory, exist_ok=True)

    def capture(self, button="mouse"):
        pos = get_cursor_pos()
        if pos is None:
            raise RuntimeError(
                "Cannot determine pointer position (X11/XWayland required)"
            )
        cx, cy = pos

        try:
            import mss
            import mss.tools
        except ImportError:
            mss = None

        when = datetime.datetime.now()
        path = snapshot_filename(self.directory, when, button, self.seq)
        self.seq += 1

        if mss is not None:
            with mss.mss() as sct:
                monitors = sct.monitors
                mon = monitors[0]
                for candidate in monitors[1:]:
                    if (
                        candidate["left"] <= cx < candidate["left"] + candidate["width"]
                        and candidate["top"] <= cy < candidate["top"] + candidate["height"]
                    ):
                        mon = candidate
                        break
                left, top, w, h = region_around(
                    cx - mon["left"],
                    cy - mon["top"],
                    self.width,
                    self.height,
                    (0, 0, mon["width"], mon["height"]),
                )
                left += mon["left"]
                top += mon["top"]
                raw = sct.grab({"left": left, "top": top, "width": w, "height": h})
                try:
                    from PIL import Image
                except ImportError:
                    mss.tools.to_png(raw.rgb, raw.size, output=path)
                else:
                    Image.frombytes("RGB", raw.size, raw.rgb).save(path)
        else:
            try:
                from PIL import ImageGrab
            except ImportError:
                raise RuntimeError(
                    "Screenshot capture needs either the 'mss' or 'Pillow' package"
                )
            screen_w, screen_h = 1 << 16, 1 << 16
            # ImageGrab can only clip to all_screens bounds if we know them;
            # ask for the full virtual screen size first.
            try:
                full = ImageGrab.grab()
                screen_w, screen_h = full.size
            except Exception:
                full = None
            left, top, w, h = region_around(
                cx, cy, self.width, self.height, (0, 0, screen_w, screen_h)
            )
            if full is not None:
                img = full.crop((left, top, left + w, top + h))
            else:
                img = ImageGrab.grab(bbox=(left, top, left + w, top + h))
            img.save(path)

        return path


def parse_capture_size(spec):
    try:
        w_s, h_s = spec.lower().split("x")
        w, h = int(w_s), int(h_s)
        if w <= 0 or h <= 0:
            raise ValueError
        return w, h
    except Exception:
        raise SystemExit(f"Invalid --capture-size {spec!r}; expected WxH like 240x160")


def emit_frame(ui, events):
    if not events:
        return
    for etype, code, value in events:
        ui.write(etype, code, value)
    ui.write(ecodes.EV_SYN, ecodes.SYN_REPORT, 0)


def run(args):
    dev = pick_device(args)
    buttons = parse_buttons(args.buttons)
    debouncer = ButtonDebouncer(args.window_ms / 1000.0, buttons)
    motion = MotionFilter(args.smooth)

    # Only debounce buttons the device actually reports.
    present = set(dev.capabilities().get(ecodes.EV_KEY, []))
    buttons = [b for b in buttons if b in present]

    caps = capabilities_for_uinput(dev, classic_wheel=args.classic_wheel)
    ui = None
    grabbed = False
    try:
        dev.grab()
        grabbed = True
        ui = UInput(
            caps,
            name=f"{dev.name} (debounced)",
            vendor=dev.info.vendor,
            product=dev.info.product,
            version=dev.info.version,
            bustype=dev.info.bustype,
            phys="py-evdev-uinput-debounce",
        )
        # Give userspace a moment to see the new device node.
        time.sleep(0.2)

        window_ms = args.window_ms
        print(
            f"Debouncing {len(buttons)} button(s), window {window_ms} ms"
            + (f", motion smoothing {args.smooth}-sample" if args.smooth > 1 else "")
            + (", classic (low-res) wheel" if args.classic_wheel else "")
            + ". Press Ctrl+C to stop.",
            file=sys.stderr,
        )

        capture_enabled = bool(args.capture_dir)
        pending_captures = []
        capture_codes = set()
        capture_value = 1
        if capture_enabled:
            cap_w, cap_h = parse_capture_size(args.capture_size)
            capturer = ScreenCapturer(args.capture_dir, cap_w, cap_h)
            capture_codes = parse_capture_buttons(args.capture_button)
            capture_value = 1 if args.capture_on == "press" else 0
            print(
                f"Capturing {cap_w}x{cap_h} area around the pointer on "
                f"{args.capture_on} of {args.capture_button} -> {args.capture_dir}",
                file=sys.stderr,
            )

        def note_emitted(pairs, now):
            if not capture_enabled:
                return
            for code, value in pairs:
                if code in capture_codes and value == capture_value:
                    pending_captures.append(
                        (now + args.capture_delay_ms / 1000.0, button_name_for(code))
                    )

        def process_captures(now):
            if not capture_enabled or not pending_captures:
                return
            pending_captures.sort(key=lambda item: item[0])
            while pending_captures and pending_captures[0][0] <= now:
                _, bname = pending_captures.pop(0)
                try:
                    path = capturer.capture(bname)
                    print(f"Captured {path}", file=sys.stderr)
                except Exception as exc:
                    print(f"Capture failed: {exc}", file=sys.stderr)

        def next_capture_due():
            if not capture_enabled or not pending_captures:
                return None
            return min(item[0] for item in pending_captures)

        frame = []
        while True:
            now = time.monotonic()
            process_captures(now)
            deadline = debouncer.next_deadline()
            cap_due = next_capture_due()
            if cap_due is not None and (deadline is None or cap_due < deadline):
                deadline = cap_due
            timeout = None
            if deadline is not None:
                if deadline <= now:
                    due = debouncer.tick(now)
                    note_emitted(due, now)
                    emit_frame(ui, [(ecodes.EV_KEY, c, v) for c, v in due])
                    process_captures(now)
                    continue
                timeout = deadline - now

            try:
                readable, _, _ = select.select([dev.fd], [], [], timeout)
            except InterruptedError:
                continue

            if not readable:
                continue

            now = time.monotonic()
            for ev in dev.read():
                if ev.type == ecodes.EV_SYN:
                    if ev.code == ecodes.SYN_REPORT:
                        due = debouncer.tick(now)
                        note_emitted(due, now)
                        frame.extend((ecodes.EV_KEY, c, v) for c, v in due)
                        emit_frame(ui, frame)
                        frame = []
                    elif ev.code == ecodes.SYN_DROPPED:
                        # Kernel lost events; drop partial frame, next SYN
                        #_REPORT starts a fresh one.
                        frame = []
                    else:
                        frame.append((ev.type, ev.code, ev.value))
                elif ev.type == ecodes.EV_KEY:
                    due = debouncer.tick(now)
                    note_emitted(due, now)
                    frame.extend((ecodes.EV_KEY, c, v) for c, v in due)
                    emitted = debouncer.feed(ev.code, ev.value, now)
                    note_emitted(emitted, now)
                    for c, v in emitted:
                        frame.append((ecodes.EV_KEY, c, v))
                elif (
                    args.classic_wheel
                    and ev.type == ecodes.EV_REL
                    and ev.code
                    in (ecodes.REL_WHEEL_HI_RES, ecodes.REL_HWHEEL_HI_RES)
                ):
                    # Low-resolution REL_WHEEL/REL_HWHEEL stays; this drops
                    # only the high-resolution companion event.
                    pass
                elif ev.type == ecodes.EV_REL and ev.code in (
                    ecodes.REL_X,
                    ecodes.REL_Y,
                ):
                    out = motion.feed(ev.code, ev.value)
                    if out:
                        frame.append((ev.type, ev.code, out))
                else:
                    frame.append((ev.type, ev.code, ev.value))
            if frame and frame[-1][0] != ecodes.EV_SYN:
                # Safety: flush a frame that somehow had no SYN_REPORT.
                emit_frame(ui, frame)
                frame = []
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        # Device unplugged or similar.
        print(f"Input error: {exc}", file=sys.stderr)
    finally:
        if ui is not None:
            try:
                ui.close()
            except Exception:
                pass
        if grabbed:
            try:
                dev.ungrab()
            except Exception:
                pass
        try:
            dev.close()
        except Exception:
            pass


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Fix mouse chatter (phantom double-clicks / hold drops) "
        "without breaking normal clicks or holds."
    )
    parser.add_argument("--device", help="input device path, e.g. /dev/input/event2")
    parser.add_argument(
        "--name",
        default="naga",
        help="substring to match device name (default: naga; "
        "use --name '' to match any mouse)",
    )
    parser.add_argument(
        "--window-ms",
        type=float,
        default=30.0,
        help="debounce window in milliseconds (default: 30)",
    )
    parser.add_argument(
        "--buttons",
        default=DEFAULT_BUTTONS,
        help=f"comma-separated buttons to debounce (default: {DEFAULT_BUTTONS})",
    )
    parser.add_argument(
        "--smooth",
        type=int,
        default=0,
        metavar="N",
        help="moving-average window for X/Y motion, 0 = off (try 3 on poor surfaces)",
    )
    parser.add_argument(
        "--surface-fix",
        action="store_true",
        help="shortcut for --smooth 3: smooths jittery tracking on bad surfaces",
    )
    parser.add_argument(
        "--classic-wheel",
        action="store_true",
        help="advertise/forward only low-res wheel events (drops "
        "REL_WHEEL_HI_RES); try this if scroll is ignored in some apps",
    )
    parser.add_argument(
        "--capture",
        "--snapshot",
        dest="capture_dir",
        metavar="DIR",
        help="capture a screenshot around the pointer into DIR when a "
        "capture button is triggered",
    )
    parser.add_argument(
        "--capture-button",
        default="left",
        metavar="BTN",
        help="button(s) that trigger the capture, comma-separated or 'any' "
        "(default: left)",
    )
    parser.add_argument(
        "--capture-size",
        default="240x160",
        metavar="WxH",
        help="size of the captured area around the pointer (default: 240x160)",
    )
    parser.add_argument(
        "--capture-on",
        choices=["press", "release"],
        default="press",
        help="trigger the capture on debounced press or release (default: press)",
    )
    parser.add_argument(
        "--capture-delay-ms",
        type=float,
        default=0.0,
        metavar="MS",
        help="delay the screenshot after the trigger (default: 0)",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="list matching mouse devices and exit",
    )
    args = parser.parse_args(argv)
    if args.window_ms <= 0:
        parser.error("--window-ms must be positive")
    if args.surface_fix:
        args.smooth = 3
    if args.smooth < 0:
        parser.error("--smooth must be 0 or greater")
    if args.capture_delay_ms < 0:
        parser.error("--capture-delay-ms must be 0 or greater")
    if args.capture_dir:
        parse_capture_size(args.capture_size)
        parse_capture_buttons(args.capture_button)

    if args.list:
        found = find_candidate_devices(args.name)
        if not found:
            print("No matching mice found.")
            return 1
        for dev in found:
            print(f"{dev.path}\t{dev.name}\t{dev.phys}")
        return 0

    # Turn SIGTERM into KeyboardInterrupt so cleanup always runs.
    def handle_term(signum, frame_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, handle_term)
    signal.signal(signal.SIGHUP, handle_term)

    run(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
