"""Bounded Async Admission, Worker Pools & Telemetry for Dalila (RTX 3050 / 6 GB VRAM).

Keeps blocking chat, Ollama inference, and CPU faster-whisper ASR off FastAPI's async event loop:
  - Bounded admission semaphores + dedicated ThreadPoolExecutors (chat: 2 workers, ASR: 1 worker).
  - Queue wait time is measured and counted inside the request deadline.
  - Native worker capacity is NOT released until the worker thread actually exits (even if the
    awaiting client cancels or times out), preventing thread/VRAM oversubscription.
  - Exposes live provider/delivery/queue metrics for /health/ready and benchmarks.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import threading
import time
from collections import deque
from typing import Any, Callable, TypeVar

T = TypeVar("T")
_REQUEST_CONTEXT = threading.local()

def remaining_request_seconds(default: float) -> float:
    if getattr(_REQUEST_CONTEXT, 'cancelled', None) is not None and _REQUEST_CONTEXT.cancelled.is_set():
        return 0.0
    deadline = getattr(_REQUEST_CONTEXT, 'deadline', None)
    return max(0.0, min(default, deadline - time.perf_counter())) if deadline is not None else default


class BoundedWorkerPool:
    """Thread-safe bounded admission pool usable from async FastAPI handlers."""

    def __init__(
        self,
        name: str,
        max_workers: int = 1,
        max_queue: int = 4,
        default_timeout_s: float = 30.0,
        reject_when_busy: bool = False,
    ) -> None:
        self.name = name
        self.max_workers = max(1, int(max_workers))
        self.max_queue = max(1, int(max_queue))
        self.default_timeout_s = float(default_timeout_s)
        self.reject_when_busy = reject_when_busy
        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=self.max_workers,
            thread_name_prefix=f"dalila_{name}",
        )
        self._cap_sem = threading.BoundedSemaphore(self.max_workers)
        self._lock = threading.Lock()
        self._in_flight = 0
        self._queued = 0
        self._completed = 0
        self._rejected_queue_full = 0
        self._timed_out = 0
        self._queue_wait_ms: deque[float] = deque(maxlen=100)

    async def run(
        self,
        fn: Callable[..., T],
        *args: Any,
        timeout_s: float | None = None,
        **kwargs: Any,
    ) -> tuple[T, float]:
        """Run blocking `fn` off the event loop with bounded queue + deadline.

        Returns `(result, queue_wait_ms)`. Raises `TimeoutError` if queue full or deadline exceeded.
        """
        deadline_s = float(timeout_s if timeout_s is not None else self.default_timeout_s)
        t_enqueue = time.perf_counter()
        deadline_mono = t_enqueue + deadline_s
        cancelled = threading.Event()

        with self._lock:
            if self.reject_when_busy and self._queued + self._in_flight:
                self._rejected_queue_full += 1
                raise TimeoutError(f'{self.name} is busy; retry after the active request finishes.')
            if self._queued >= self.max_queue:
                self._rejected_queue_full += 1
                raise TimeoutError(f"{self.name} queue is full (max_queue={self.max_queue}).")
            self._queued += 1

        def _worker() -> tuple[T, float]:
            acquired = False
            counted_in_flight = False
            try:
                remaining = deadline_mono - time.perf_counter()
                if remaining <= 0 or cancelled.is_set():
                    with self._lock:
                        self._queued = max(0, self._queued - 1)
                        self._timed_out += 1
                    raise TimeoutError(f"{self.name} queued job expired before acquiring worker.")
                acquired = self._cap_sem.acquire(timeout=remaining)
                wait_ms = round((time.perf_counter() - t_enqueue) * 1000.0, 2)
                with self._lock:
                    self._queued = max(0, self._queued - 1)
                    self._queue_wait_ms.append(wait_ms)
                    if not acquired or time.perf_counter() >= deadline_mono or cancelled.is_set():
                        self._timed_out += 1
                        raise TimeoutError(f"{self.name} queue wait exceeded {deadline_s:.1f}s.")
                    self._in_flight += 1
                    counted_in_flight = True
                _REQUEST_CONTEXT.deadline = deadline_mono
                _REQUEST_CONTEXT.cancelled = cancelled
                res = fn(*args, **kwargs)
                with self._lock:
                    self._completed += 1
                return res, wait_ms
            finally:
                _REQUEST_CONTEXT.deadline = None
                _REQUEST_CONTEXT.cancelled = None
                if acquired:
                    with self._lock:
                        if counted_in_flight:
                            self._in_flight = max(0, self._in_flight - 1)
                    self._cap_sem.release()

        loop = asyncio.get_running_loop()
        fut = loop.run_in_executor(self._executor, _worker)
        rem_total = deadline_mono - time.perf_counter()
        if rem_total <= 0:
            fut.cancel()
            raise TimeoutError(f"{self.name} execution exceeded deadline ({deadline_s:.1f}s).")
        try:
            return await asyncio.wait_for(asyncio.shield(fut), timeout=rem_total)
        except asyncio.TimeoutError as exc:
            cancelled.set()
            with self._lock:
                self._timed_out += 1
            raise TimeoutError(f"{self.name} execution exceeded deadline ({deadline_s:.1f}s).") from exc
        except asyncio.CancelledError:
            cancelled.set()
            raise

    def stats(self) -> dict[str, Any]:
        with self._lock:
            waits = sorted(self._queue_wait_ms)
            p50 = waits[len(waits) // 2] if waits else 0.0
            p95 = waits[int(len(waits) * 0.95)] if waits else 0.0
            return {
                "name": self.name,
                "max_workers": self.max_workers,
                "max_queue": self.max_queue,
                "admission_policy": 'fail_fast_when_busy' if self.reject_when_busy else 'bounded_queue',
                "in_flight": self._in_flight,
                "queued": self._queued,
                "completed": self._completed,
                "rejected_queue_full": self._rejected_queue_full,
                "timed_out": self._timed_out,
                "queue_wait_p50_ms": p50,
                "queue_wait_p95_ms": p95,
            }


class DeliveryMetrics:
    """Thread-safe counters separating deterministic delivery, model calls, acceptances & rejections."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counts: dict[str, int] = {
            "model_calls": 0,
            "model_accepted": 0,
            "model_rejected": 0,
            "deterministic_direct": 0,
            "deterministic_fallback": 0,
            "guardrail_blocked": 0,
        }

    def inc(self, key: str, delta: int = 1) -> None:
        with self._lock:
            self._counts[key] = self._counts.get(key, 0) + delta

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return dict(self._counts)


CHAT_POOL = BoundedWorkerPool(name="chat", max_workers=2, max_queue=6, default_timeout_s=45.0)
ASR_POOL = BoundedWorkerPool(name="asr", max_workers=1, max_queue=2, default_timeout_s=15.0, reject_when_busy=True)
DELIVERY_METRICS = DeliveryMetrics()
