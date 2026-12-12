"""Background jobs for the UI: agents run in a thread and stream progress lines through a queue.

Streamlit reruns the page script on every click, so a job object lives in
``st.session_state`` and keeps running between reruns.
"""
from __future__ import annotations

import queue
import threading
import time
import traceback
from dataclasses import dataclass, field
from typing import Any, Callable

from core.logging_setup import get_logger

log = get_logger(__name__)


@dataclass
class Job:
    label: str
    fn: Callable[[Callable[[str], None]], Any]
    events: "queue.Queue[str]" = field(default_factory=queue.Queue)
    lines: list[str] = field(default_factory=list)
    result: Any = None
    error: str | None = None
    started: float = field(default_factory=time.time)
    finished: float | None = None
    _thread: threading.Thread | None = None

    def start(self) -> "Job":
        self._thread = threading.Thread(target=self._run, name=f"job:{self.label}", daemon=True)
        self._thread.start()
        return self

    def _run(self) -> None:
        try:
            self.result = self.fn(self.events.put)
        except Exception as exc:  # noqa: BLE001 - shown in the feed in plain English
            log.error("UI job %s failed: %s", self.label, traceback.format_exc(limit=3))
            msg = str(exc).strip().splitlines()[0][:300] if str(exc).strip() else type(exc).__name__
            self.error = msg
            self.events.put(f"❌ {msg}")
        finally:
            self.finished = time.time()

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def drain(self) -> list[str]:
        new = []
        while True:
            try:
                new.append(self.events.get_nowait())
            except queue.Empty:
                break
        self.lines.extend(new)
        return new

    @property
    def elapsed(self) -> float:
        return (self.finished or time.time()) - self.started
