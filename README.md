# naga-debounce

**Fix a worn mouse switch on Linux** — no more phantom double-clicks, no more
dropped drags or holds, with normal clicks still working. Built for the Razer
Naga (tested with Naga Trinity) but works with any evdev mouse.

![How naga-debounce works](docs/how-it-works.svg)

## The problem

Worn mouse switches "chatter": the contact bounces on press and briefly breaks
contact while you are holding the button. To the computer that looks like:

- one click becomes a **double-click** (press chatter)
- a **hold or drag suddenly stops** (release glitch mid-hold)
- releasing the button fires **extra clicks** (release bounce)

## How it works

`mouse_debounce.py` grabs the physical mouse and relays its events through a
virtual uinput mouse, filtering only button edges:

- **Press** → forwarded **immediately** (0 ms added latency).
- **Release** → held back for a debounce window (default **30 ms**).
  - Press again inside the window → the pending release is **cancelled** and
    the bounce press is swallowed. Chattering during a hold never breaks the
    hold; press chatter becomes one clean click.
  - Nothing follows → the release is emitted when the window expires.
- Motion, wheel and non-selected buttons pass through untouched.
- A normal double-click with a gap larger than the window still registers as
  two clicks. Only clicks faster than the window merge.

```mermaid
stateDiagram-v2
    [*] --> Released
    Released --> Pressed: raw press\n(emit press now)
    Pressed --> Pressed: raw release\n(start 30 ms timer)
    Pressed --> Pressed: raw press inside timer\n(cancel timer, swallow press)
    Pressed --> Released: timer expires\n(emit release)
    Pressed --> Pressed: duplicate raw press\n(swallow)
```

## Requirements

- Linux with evdev and uinput
- Python 3
- [`python3-evdev`](https://python-evdev.readthedocs.io/)
- Read/write access to your mouse event node (`/dev/input/eventN`) and
  `/dev/uinput`

```bash
sudo apt install python3-evdev
```

If `/dev/uinput` is root-only on your system, grant your user access (for
example with a udev rule or by adding yourself to the `input` group).

## Usage

```bash
# See which mouse will be picked
python3 mouse_debounce.py --list

# Run it (auto-detects a mouse whose name contains "naga")
python3 mouse_debounce.py

# Razer Naga Trinity example, with bad-surface motion smoothing
python3 mouse_debounce.py --device /dev/input/event2 --surface-fix

# Save a screenshot of the area around the cursor on every (debounced) left click
python3 mouse_debounce.py --capture shots

# Capture on middle click, 320x200 area, 100 ms after release
python3 mouse_debounce.py --capture shots --capture-button middle \
    --capture-size 320x200 --capture-on release --capture-delay-ms 100
```

Stop with `Ctrl+C`; the physical mouse is restored automatically.
If you replug the mouse, its `/dev/input/eventN` number may change — just rerun
`--list` or let auto-detection find it by name.

### Options

| Option | Default | What it does |
|---|---|---|
| `--device PATH` | auto | Use a specific input device, e.g. `/dev/input/event2` |
| `--name SUBSTR` | `naga` | Name filter for auto-detection (`''` matches any mouse) |
| `--window-ms MS` | `30` | Debounce window for releases. Raise if chatter persists, lower if very fast double-clicks feel merged |
| `--buttons LIST` | `left,right,middle,side,extra,forward,back,task` | Buttons to debounce |
| `--smooth N` | `0` (off) | Moving-average window for X/Y motion |
| `--surface-fix` | off | Shortcut for `--smooth 3` |
| `--classic-wheel` | off | Forward only low-res wheel events (drop `REL_WHEEL_HI_RES`) — for apps that ignore high-resolution scrolling |
| `--capture DIR` (alias `--snapshot DIR`) | off | Capture a screenshot around the cursor into `DIR` |
| `--capture-button BTN` | `left` | Button(s) that trigger a capture: `left`, `right`, `middle`, `side`, `extra`, `forward`, `back`, comma-separated, or `any` |
| `--capture-size WxH` | `240x160` | Size of the captured area around the cursor |
| `--capture-on press\|release` | `press` | Capture on the debounced press or release edge |
| `--capture-delay-ms MS` | `0` | Wait MS before taking the screenshot (non-blocking) |
| `--list` | — | List matching mouse devices and exit |

## Bonus: bad-surface motion fix

Optical sensors on glass, glossy or uneven surfaces can produce single-event
jumps and jitter. `--surface-fix` applies a 3-sample moving average per axis.
A spike is spread over three reports instead of one jump, and fractional
remainders are accumulated so **total displacement stays exact** — slow
precision movement is not lost.

![Motion smoothing](docs/motion-smoothing.svg)

Use `--smooth N` to pick another window. It is off by default and works
together with button debounce in the same run.

## Cursor-area screenshots (`--capture`)

Add `--capture FOLDER` to save a PNG of the screen area around the mouse
pointer whenever a chosen button is clicked. The directory is created if it
does not exist, and each file is named with timestamp, sequence number, and
button:

```
shots/20261221-165058-959_000_left.png
```

- `--capture-button left` (default) — trigger on left click; use
  `right`, `middle`, `side`, `extra`, or `any` for others.
- `--capture-size 240x160` — area centered on the pointer, clamped to the
  monitor edges.
- `--capture-on press|release` — capture on the debounced press or the clean
  release edge.
- `--capture-delay-ms 100` — optional non-blocking delay so the UI has time to
  react to your click before the screenshot is taken.

Uses X11 (or XWayland) to read the pointer position and `mss` or Pillow to grab
the image.

## Autostart at login

```bash
# Install a per-user XDG autostart entry and start it right now
./install-autostart.sh

# Remove it again and stop the supervisor
./install-autostart.sh --remove
```

This installs `~/.config/autostart/naga-debounce.desktop`, which runs
`naga-debounce-autostart.sh` at login. The supervisor:

- waits for the mouse if it is not ready yet at login,
- restarts the fix automatically if the mouse is unplugged/replugged,
- writes output to `${XDG_STATE_HOME:-~/.local/state}/naga-debounce.log`,
- runs with `--surface-fix --classic-wheel` by default.

Change the flags with `NAGA_DEBOUNCE_ARGS`, e.g.:

```bash
NAGA_DEBOUNCE_ARGS="--surface-fix --classic-wheel --capture shots" \
    ./naga-debounce-autostart.sh
```

(When changing the autostart flags, edit the `Exec` line in
`~/.config/autostart/naga-debounce.desktop` to set `NAGA_DEBOUNCE_ARGS=...`
before the script path.)

## Tests

```bash
python3 -m unittest -v test_mouse_debounce
```

## Tuning tips

- **Still double-clicking?** Increase the window: `--window-ms 45`.
- **Fast double-clicks register as one click?** Decrease it: `--window-ms 20`.
- **Cursor feels jittery or teleports on your desk?** Add `--surface-fix`.
- **Scroll ignored in some apps?** Try `--classic-wheel` (some apps choke
  on high-resolution wheel events; this sends only discrete `REL_WHEEL`).
- **Gaming?** Keep `--smooth 0` (default) for zero motion processing.

## Limitations

- Linux only (uses evdev/uinput).
- This is a software workaround; it does not repair the physical switch.
- Only the mouse interface of the device is grabbed — extra keys exposed on a
  separate keyboard interface (e.g. Naga side-button keyboard emulation) are
  left untouched.

## License

MIT — see [LICENSE](LICENSE).
