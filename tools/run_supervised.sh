#!/usr/bin/env bash
# Keep any one of the pipeline's long-running jobs alive across the laptop's sleeps.
#
# Generalises tools/run_live.sh, which supervised only the Spark jobs. The producer needs
# this at least as badly: it is the single point of failure for the whole pipeline, and a
# dead producer is silent — Kafka simply receives nothing, both Spark jobs sit idle with
# no error, and the first sign of trouble is an empty session hours later.
#
#     tools/run_supervised.sh ingestion.producer --mode live --poll-seconds 60
#     tools/run_supervised.sh spark.stream_bars --window-minutes 5 --no-alerts
#     tools/run_supervised.sh ingestion.news_fetcher --every-minutes 15
#
# Restarting is safe for every one of them: Kafka retains the ticks, Spark checkpoints its
# offsets, and the writes upsert, so reprocessing rewrites identical rows.
set -u

cd "$(dirname "$0")/.."

[ $# -ge 1 ] || { echo "usage: $0 <python.module> [args...]" >&2; exit 2; }
module="$1"; shift

log="logs/$(echo "$module" | tr '.' '_')_$(date +%s).log"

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
    echo "supervisor: $module start #$attempt at $(date '+%F %T')" | tee -a "$log"
    started=$SECONDS

    caffeinate -i .venv/bin/python -u -m "$module" "$@" >> "$log" 2>&1 &
    child=$!
    wait "$child"
    child=""

    ran=$((SECONDS - started))
    echo "supervisor: $module exited after ${ran}s at $(date '+%F %T')" | tee -a "$log"

    # A run that lasted a while was healthy before it died, so retry at once; only a job
    # failing on startup needs backing off.
    if [ "$ran" -gt 120 ]; then delay=5; else
        delay=$(( delay * 2 > max_delay ? max_delay : delay * 2 ))
    fi
    echo "supervisor: restarting in ${delay}s" | tee -a "$log"
    sleep "$delay"
done
