"""Background literature collection with atomic task state transitions."""

import logging
import threading
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime
from typing import Protocol
from uuid import uuid4

from pydantic import Field

from sis.contracts import SISModel
from sis.contracts.base import TaskStatus, utcnow
from sis.services.literature_flow import (
    AllSourcesUnavailableError,
    LiteratureFlowReport,
    Progress,
)

_LOG = logging.getLogger(__name__)
_VOLATILE = "Held in server memory only: lost if the server restarts."
_CANCELLED = "Collection cancelled. Works already added remain in the library."
_INTERRUPTED = (
    "The collection worker stopped before finishing. Works already added remain in the library."
)


class FlowTask(SISModel):
    id: str
    project_id: str
    created_by: str
    kind: str = "literature_flow"
    status: TaskStatus = TaskStatus.QUEUED
    stage: str = Field(default="queued", description="Current collection stage.")
    done: int = Field(default=0, description="Units finished within the current stage.")
    total: int = Field(default=0, description="Units in the current stage (0 = unknown).")
    created_at: datetime = Field(default_factory=utcnow)
    finished_at: datetime | None = None
    cancel_requested: bool = False
    error: str | None = None
    report: LiteratureFlowReport | None = None
    durability: str = _VOLATILE

    def finish(
        self,
        status: TaskStatus,
        *,
        error: str | None = None,
        report: LiteratureFlowReport | None = None,
    ) -> "FlowTask":
        return self.model_copy(update={
            "status": status, "stage": "finished", "finished_at": utcnow(),
            "error": error, "report": report,
        })

    def interrupt(self) -> "FlowTask":
        if self.cancel_requested:
            return self.finish(TaskStatus.CANCELLED, error=_CANCELLED)
        return self.finish(TaskStatus.FAILED, error=_INTERRUPTED)


TaskChange = Callable[[FlowTask], FlowTask]


class FlowProjectGoneError(LookupError):
    """A project was deleted before its background task could be recorded."""


class FlowTaskStore(Protocol):
    durability: str

    def add(self, task: FlowTask) -> None: ...

    def change(
        self, project_id: str, task_id: str, change: TaskChange | None = None
    ) -> FlowTask | None: ...

    def release(self, task_id: str) -> None: ...

    def close(self) -> None: ...


class MemoryFlowTaskStore:
    durability = _VOLATILE

    def __init__(self, max_kept: int) -> None:
        self._tasks: OrderedDict[str, FlowTask] = OrderedDict()
        self._lock = threading.Lock()
        self._max_kept = max_kept

    def add(self, task: FlowTask) -> None:
        with self._lock:
            self._tasks[task.id] = task
            finished = [t.id for t in self._tasks.values() if t.finished_at is not None]
            for old in finished[: max(0, len(self._tasks) - self._max_kept)]:
                del self._tasks[old]

    def change(
        self, project_id: str, task_id: str, change: TaskChange | None = None
    ) -> FlowTask | None:
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None or task.project_id != project_id:
                return None
            if change is not None:
                task = self._tasks[task_id] = change(task)
            return task

    def close(self) -> None:
        pass

    def release(self, task_id: str) -> None:
        pass


class _StopCollection(Exception):
    """Raised at a progress checkpoint to return control to the worker."""


class FlowTaskRunner:
    def __init__(self, max_kept: int = 50, *, store: FlowTaskStore | None = None) -> None:
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="sis-flow")
        self._store = store if store is not None else MemoryFlowTaskStore(max_kept)
        self._closing = threading.Event()

    def submit(
        self,
        project_id: str,
        user_id: str,
        work: Callable[[Progress], LiteratureFlowReport],
        on_finish: Callable[[FlowTask], None] | None = None,
    ) -> FlowTask:
        task = FlowTask(
            id=uuid4().hex, project_id=project_id, created_by=user_id,
            durability=self._store.durability,
        )
        self._store.add(task)

        def update(change: TaskChange) -> FlowTask | None:
            return self._store.change(project_id, task.id, change)

        def progress(stage: str, done: int, total: int) -> None:
            def move(current: FlowTask) -> FlowTask:
                if current.finished_at is not None or current.cancel_requested:
                    return current
                return current.model_copy(update={"stage": stage, "done": done, "total": total})

            if self._closing.is_set():
                raise _StopCollection
            current = update(move)
            if current is None or current.finished_at is not None or current.cancel_requested:
                raise _StopCollection

        def run() -> None:
            def start(current: FlowTask) -> FlowTask:
                if current.status is TaskStatus.QUEUED and not self._closing.is_set():
                    return current.model_copy(update={
                        "status": TaskStatus.RUNNING, "stage": "searching",
                    })
                return current

            started = update(start)
            if started is None or started.finished_at is not None:
                return

            report = None
            error = None
            try:
                if self._closing.is_set():
                    raise _StopCollection
                report = work(progress)
            except _StopCollection:
                pass
            except AllSourcesUnavailableError as exc:
                error = f"AllSourcesUnavailableError: {exc}"
            except Exception:
                _LOG.exception("Literature collection %s failed", task.id)
                error = "An internal error stopped the collection."

            def finish(current: FlowTask) -> FlowTask:
                if current.finished_at is not None:
                    return current
                if current.cancel_requested or self._closing.is_set():
                    return current.interrupt()
                if error is not None or report is None:
                    return current.finish(TaskStatus.FAILED, error=error or _INTERRUPTED)
                return current.finish(TaskStatus.SUCCEEDED, report=report)

            final = update(finish)
            if final is not None and on_finish is not None:
                on_finish(final)

        def release(future: Future[None]) -> None:
            self._store.release(task.id)
            if not future.cancelled() and (error := future.exception()) is not None:
                _LOG.error("Task runner could not finalize %s", task.id, exc_info=error)

        try:
            future = self._executor.submit(run)
        except BaseException:
            self._store.release(task.id)
            raise
        future.add_done_callback(release)
        return task

    def get(self, project_id: str, task_id: str) -> FlowTask | None:
        return self._store.change(project_id, task_id)

    def cancel(self, project_id: str, task_id: str) -> FlowTask | None:
        def request(current: FlowTask) -> FlowTask:
            if current.finished_at is not None or current.cancel_requested:
                return current
            requested = current.model_copy(update={"cancel_requested": True})
            if requested.status is TaskStatus.QUEUED:
                return requested.finish(TaskStatus.CANCELLED, error=_CANCELLED)
            return requested

        return self._store.change(project_id, task_id, request)

    def close(self) -> None:
        self._closing.set()
        self._executor.shutdown(wait=True, cancel_futures=True)
        self._store.close()
