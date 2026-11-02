import tempfile
import threading
from pathlib import Path

from outer_loop import jobstore


def test_concurrent_heartbeats_do_not_collide():
    errors = []
    with tempfile.TemporaryDirectory() as d:
        def beat():
            try:
                for _ in range(300):
                    jobstore.write_worker_heartbeat(Path(d), "w", state="idle")
            except Exception as e:  # noqa: BLE001
                errors.append(e)
        ts = [threading.Thread(target=beat) for _ in range(4)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert not errors
        assert jobstore.worker_alive(Path(d), max_age_s=60)
