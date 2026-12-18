"""gunicorn settings for the api container (CP-25: Prometheus metrics with several processes).

Each process writes its numbers to files in PROMETHEUS_MULTIPROC_DIR, and /metrics adds them up.
"""

import os
import shutil


def on_starting(server):  # noqa: ARG001 - gunicorn passes the arbiter
    """Start from an empty folder, so numbers of a previous container run aren't counted again."""
    folder = os.environ.get("PROMETHEUS_MULTIPROC_DIR")
    if folder:
        shutil.rmtree(folder, ignore_errors=True)
        os.makedirs(folder, exist_ok=True)


def child_exit(server, worker):  # noqa: ARG001
    """A process that stopped: its gauges no longer count (its counters still do, as Prometheus expects)."""
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        from prometheus_client import multiprocess

        multiprocess.mark_process_dead(worker.pid)
