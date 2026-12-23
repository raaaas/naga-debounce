#!/bin/sh
# Supervisor for naga-debounce: starts the fix, waits for the mouse at login,
# restarts it after an unplug/replug, and logs output.
#
# Override flags with NAGA_DEBOUNCE_ARGS, e.g.:
#   NAGA_DEBOUNCE_ARGS="--surface-fix --classic-wheel --capture shots"

DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ARGS=${NAGA_DEBOUNCE_ARGS:---surface-fix --classic-wheel}
LOG="${XDG_STATE_HOME:-$HOME/.local/state}/naga-debounce.log"

mkdir -p "$(dirname "$LOG")"
: > "$LOG"

child=""
stop() {
    [ -n "$child" ] && kill "$child" 2>/dev/null
    exit 0
}
trap stop INT TERM HUP

while :; do
    # Keep the log from growing forever if the mouse is missing.
    if [ -f "$LOG" ] && [ "$(wc -c < "$LOG")" -gt 1048576 ]; then
        mv -f "$LOG" "$LOG.old"
    fi

    start=$(date +%s)
    python3 "$DIR/mouse_debounce.py" $ARGS >>"$LOG" 2>&1 &
    child=$!
    wait "$child"
    child=""
    end=$(date +%s)

    # Fast retry loop would spam the log if the device is absent or busy;
    # back off when the process exits almost immediately.
    if [ $((end - start)) -lt 3 ]; then
        sleep 5 &
    else
        sleep 1 &
    fi
    wait $!
done
