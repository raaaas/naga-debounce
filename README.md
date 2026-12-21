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

## Tests

```bash
python3 -m unittest -v test_mouse_debounce
```

## Tuning tips

- **Still double-clicking?** Increase the window: `--window-ms 45`.
- **Fast double-clicks register as one click?** Decrease it: `--window-ms 20`.
- **Cursor feels jittery or teleports on your desk?** Add `--surface-fix`.
- **Gaming?** Keep `--smooth 0` (default) for zero motion processing.

## Limitations

- Linux only (uses evdev/uinput).
- This is a software workaround; it does not repair the physical switch.
- Only the mouse interface of the device is grabbed — extra keys exposed on a
  separate keyboard interface (e.g. Naga side-button keyboard emulation) are
  left untouched.

## License

MIT — see [LICENSE](LICENSE).
