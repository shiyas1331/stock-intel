import json


class JsonProducer:
    """Thin wrapper around confluent_kafka.Producer. dry_run prints instead of sending."""

    def __init__(self, bootstrap: str, dry_run: bool = False):
        self.dry_run = dry_run
        self.sent = 0
        self.failed = 0
        self._p = None
        if not dry_run:
            from confluent_kafka import Producer
            self._p = Producer({"bootstrap.servers": bootstrap, "linger.ms": 5, "acks": "1"})

    def send(self, topic: str, key: str, value: dict):
        payload = json.dumps(value, default=str)
        if self.dry_run:
            print(f"[{topic}] {key} {payload}")
        else:
            self._p.produce(topic, key=key, value=payload, on_delivery=self._on_delivery)
            self._p.poll(0)
        self.sent += 1

    def _on_delivery(self, err, msg):
        if err is not None:
            self.failed += 1
            print(f"Delivery failed for {msg.key()}: {err}")

    def flush(self):
        if self._p is not None:
            self._p.flush(10)
