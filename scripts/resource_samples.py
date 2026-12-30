"""Sample native working sets and CPU usage during local benchmarks."""

from __future__ import annotations

import os
import threading
from statistics import mean

import psutil

MIB = 1024 * 1024


class ResourceSamples:
    def __init__(self, model_pid: int | None = None) -> None:
        self.app = psutil.Process(os.getpid())
        self.model = psutil.Process(model_pid) if model_pid is not None else None
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._sample_until_stopped, daemon=True)
        self.samples: list[dict[str, float]] = []
        self.processes: dict[tuple[int, float], psutil.Process] = {}

    def _tree(self, root: psutil.Process) -> set[psutil.Process]:
        try:
            return {root, *root.children(recursive=True)}
        except psutil.Error:
            return set()

    def _sample(self) -> None:
        model = self._tree(self.model) if self.model else set()
        app = self._tree(self.app)
        usage = {}
        for proc in app | model:
            try:
                tracked = self.processes.setdefault((proc.pid, proc.create_time()), proc)
                usage[proc] = (proc.memory_info().rss / MIB, tracked.cpu_percent())
            except psutil.Error:
                continue
        memory = psutil.virtual_memory()
        self.samples.append({
            "app_rss_mib": sum(usage[p][0] for p in app & usage.keys()),
            "model_rss_mib": sum(usage[p][0] for p in model & usage.keys()),
            "app_and_model_rss_mib": sum(value[0] for value in usage.values()),
            "system_used_mib": (memory.total - memory.available) / MIB,
            "app_and_model_cpu_pct_one_core": sum(value[1] for value in usage.values()),
            "system_cpu_pct": psutil.cpu_percent(),
        })

    def _sample_until_stopped(self) -> None:
        while not self.stop.wait(0.1):
            self._sample()

    def __enter__(self) -> ResourceSamples:
        self._sample()
        self.thread.start()
        return self

    def __exit__(self, *_exc) -> None:
        self.stop.set()
        self.thread.join()
        self._sample()

    def summarize(self) -> dict:
        return {
            "samples": len(self.samples),
            "interval_ms": 100,
            "initial": {key: round(value, 1) for key, value in self.samples[0].items()},
            "peak": {
                key: round(max(row[key] for row in self.samples), 1)
                for key in self.samples[0]
            },
            "mean": {
                key: round(mean(row[key] for row in self.samples), 1)
                for key in self.samples[0] if "cpu_pct" in key
            },
        }
