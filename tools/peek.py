"""Print messages from a Kafka topic to check data is flowing.
    python -m tools.peek ticks -n 10
    python -m tools.peek news --from-beginning
"""
import argparse
import json
import time
import uuid

from confluent_kafka import Consumer

from common.config import KAFKA_BOOTSTRAP


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("topic")
    ap.add_argument("-n", type=int, default=10)
    ap.add_argument("--from-beginning", action="store_true")
    args = ap.parse_args()

    c = Consumer({
        "bootstrap.servers": KAFKA_BOOTSTRAP,
        "group.id": f"peek-{uuid.uuid4().hex[:8]}",
        "auto.offset.reset": "earliest" if args.from_beginning else "latest",
    })
    c.subscribe([args.topic])
    seen = 0
    try:
        while seen < args.n:
            msg = c.poll(1.0)
            if msg is None:
                continue
            if msg.error():
                print(msg.error())
                continue
            value = json.loads(msg.value())
            lag = ""
            if "produced_at_ms" in value:
                lag = f"  (+{int(time.time() * 1000) - value['produced_at_ms']} ms since produced)"
            print(json.dumps(value)[:200] + lag)
            seen += 1
    finally:
        c.close()


if __name__ == "__main__":
    main()
