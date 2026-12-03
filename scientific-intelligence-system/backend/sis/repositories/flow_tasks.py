"""PostgreSQL task snapshots and worker liveness."""

import logging
import re
from secrets import randbits
from threading import Lock

from psycopg.errors import ForeignKeyViolation
from sqlalchemy import Connection, Engine, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import sessionmaker

from sis.repositories.orm import FlowTaskRow
from sis.services.tasks import FlowProjectGoneError, FlowTask, TaskChange

_LOG = logging.getLogger(__name__)
_TASK_ID = re.compile(r"[a-f0-9]{32}")


class SqlFlowTaskStore:
    durability = "Collection status and results survive server restarts in PostgreSQL."

    def __init__(self, engine: Engine) -> None:
        self._engine = engine
        self._sessions = sessionmaker(engine)
        self._lock = Lock()
        self._connection: Connection | None = None
        self._leases: dict[str, int] = {}

    def _acquire(self, task_id: str) -> int:
        # Each outstanding task owns a lock. All of this runner's locks share a
        # single session, and PostgreSQL releases them if that session is lost.
        with self._lock:
            try:
                return self._acquire_locked(task_id)
            except DBAPIError as exc:
                if not exc.connection_invalidated:
                    raise
                self._disconnect_locked()
                return self._acquire_locked(task_id)

    def _acquire_locked(self, task_id: str) -> int:
        if self._connection is None:
            self._connection = self._engine.connect().execution_options(
                isolation_level="AUTOCOMMIT"
            )
        while True:
            lock_id = randbits(63)
            if lock_id not in self._leases.values() and self._connection.scalar(
                text("SELECT pg_try_advisory_lock(:lock_id)"), {"lock_id": lock_id},
            ):
                self._leases[task_id] = lock_id
                return lock_id

    def add(self, task: FlowTask) -> None:
        lock_id = self._acquire(task.id)
        try:
            with self._sessions.begin() as session:
                session.add(FlowTaskRow(
                    id=task.id, project_id=task.project_id, lock_id=lock_id,
                    snapshot=task.model_dump(mode="json"),
                ))
        except IntegrityError as exc:
            self.release(task.id)
            if isinstance(exc.orig, ForeignKeyViolation):
                raise FlowProjectGoneError(task.project_id) from exc
            raise
        except BaseException:
            self.release(task.id)
            raise

    def change(
        self, project_id: str, task_id: str, change: TaskChange | None = None
    ) -> FlowTask | None:
        if _TASK_ID.fullmatch(task_id) is None:
            return None
        with self._sessions.begin() as session:
            row = session.scalar(select(FlowTaskRow).where(
                FlowTaskRow.id == task_id, FlowTaskRow.project_id == project_id,
            ).with_for_update())
            if row is None:
                return None
            current = FlowTask.model_validate(row.snapshot)
            if current.finished_at is None and session.scalar(
                text("SELECT pg_try_advisory_xact_lock(:lock_id)"), {"lock_id": row.lock_id},
            ):
                # If the snapshot is active and the lease is gone, the work stopped.
                updated = current.interrupt()
            else:
                updated = change(current) if change is not None else current
            if updated is not current:
                row.snapshot = updated.model_dump(mode="json")
            return updated

    def release(self, task_id: str) -> None:
        with self._lock:
            lock_id = self._leases.pop(task_id, None)
            if lock_id is None or self._connection is None:
                return
            try:
                self._connection.execute(
                    text("SELECT pg_advisory_unlock(:lock_id)"), {"lock_id": lock_id}
                )
            except DBAPIError:
                _LOG.exception("Lost the task lease connection")
                self._disconnect_locked()

    def _disconnect_locked(self) -> None:
        if self._connection is not None:
            self._connection.invalidate()
            self._connection.close()
            self._connection = None
        self._leases.clear()

    def close(self) -> None:
        with self._lock:
            self._disconnect_locked()
