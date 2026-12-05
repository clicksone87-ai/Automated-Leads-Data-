"""Run a Compose service until the operator's UTC deadline (Linux containers)."""

import math
import os
import signal
import sys
from datetime import UTC, datetime
from subprocess import Popen, TimeoutExpired

deadline = datetime.fromisoformat(os.environ["WORKER_STOP_AT"])
remaining = (deadline - datetime.now(UTC)).total_seconds()
if remaining <= 0:
    sys.exit(0)

child = Popen(sys.argv[1:], start_new_session=True)


def stop(_signal: int, _frame: object) -> None:
    signal.alarm(0)
    if child.poll() is None:
        os.killpg(child.pid, signal.SIGTERM)
    try:
        child.wait(timeout=15)
    except TimeoutExpired:
        os.killpg(child.pid, signal.SIGKILL)
        child.wait()
    raise SystemExit(0)


signal.signal(signal.SIGTERM, stop)
signal.signal(signal.SIGINT, stop)
signal.signal(signal.SIGALRM, stop)
signal.alarm(max(1, math.ceil(remaining)))
sys.exit(child.wait())
