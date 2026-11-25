#!/usr/bin/env bash
# Keep a streaming job alive across the laptop's sleeps.
#
# The jobs themselves are correct; what ends them is the machine suspending. The JVM's
# clock freezes with it, so on wake the executor's heartbeat is stale by more running
# time than any timeout allows, Spark marks the in-process executor lost, and the job
# limps until the executor gives up and exits. Nothing in userspace prevents this: the
# machine sleeps on a closed lid whatever assertions are held, and `caffeinate -s` only
# covers AC power anyway.
#
# Restarting is safe and lossless, which is the part that makes a supervisor the right
# answer rather than a bodge. Kafka retains the ticks, the checkpoint remembers the
# offsets, and the upsert makes reprocessing idempotent — every restart so far has caught
# up from the checkpoint with no gap in price_bars. So rather than fight the sleep, notice
# the exit and start again.
#
#     tools/run_live.sh --window-minutes 1 --no-forecasts
#
# Stops cleanly on Ctrl-C. Each restart is stamped into the log it supervises.
set -u

cd "$(dirname "$0")/.."

log="logs/stream_$(date +%s).log"
[ $# -gt 0 ] || { echo "usage: $0 <stream_bars args...>" >&2; exit 2; }

# A job that dies immediately would otherwise spin. Back off, but never so far that a
# market session is lost waiting.
delay=5
max_delay=60

# Kill only this supervisor's own child. `kill 0` signals the whole process group,
# which on a machine where several supervisors were launched from one shell meant
# stopping any one of them stopped them all — it silently took the producer down with
# the news fetcher, and the pipeline then sat idle through a market open.
child=""
trap 'if [ -n "$child" ]; then kill "$child" 2>/dev/null; fi; echo "supervisor: stopping"; exit 0' INT TERM

attempt=0
while true; do
    attempt=$((attempt + 1))
    echo "supervisor: start #$attempt at $(date '+%F %T')" | tee -a "$log"
    started=$SECONDS

    # caffeinate still earns its place: it stops the idle sleep, which is the common case
    # while the lid is open. It is not a guarantee, which is why this loop exists.
    caffeinate -i .venv/bin/python -u -m spark.stream_bars "$@" >> "$log" 2>&1 &
    child=$!
    wait "$child"
    child=""

    ran=$((SECONDS - started))
    echo "supervisor: exited after ${ran}s at $(date '+%F %T')" | tee -a "$log"

    # A run that lasted a while was healthy before it died, so retry at once; only a job
    # failing on startup needs backing off.
    if [ "$ran" -gt 120 ]; then
        delay=5
    else
        delay=$(( delay * 2 > max_delay ? max_delay : delay * 2 ))
    fi
    echo "supervisor: restarting in ${delay}s" | tee -a "$log"
    sleep "$delay"
done
