"""Datasets, frozen predictions and observed results: in-memory and PostgreSQL stores
behind the ``ExperimentRepository`` port. Entities are kept as validated JSON snapshots
and re-validated on the way out; stored predictions are never updated. A model update
changes exactly once, from candidate to decided; activations are append-only."""

import re
import threading
from collections.abc import Sequence

from psycopg.errors import ForeignKeyViolation, UniqueViolation
from sqlalchemy import Engine, delete, exists, func, select
from sqlalchemy import update as update_rows
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from sis.contracts import (
    ExperimentalDataset,
    ExperimentalResult,
    IntervalCalibration,
    ModelActivation,
    ModelEvaluation,
    ModelUpdate,
    ModelUpdateStatus,
    Prediction,
)
from sis.interfaces import CandidateExistsError, DatasetInUseError, ExperimentRepository
from sis.repositories.orm import (
    DatasetRow,
    ExperimentalResultRow,
    IntervalCalibrationRow,
    ModelActivationRow,
    ModelUpdateRow,
    PredictionRow,
)

_ID = re.compile(r"[a-f0-9]{32}")
Columns = dict[str, list[float]]


def _dataset_id(prediction: Prediction) -> str:
    if len(prediction.dataset_ids) != 1:
        raise ValueError("a stored prediction must name exactly one dataset")
    return prediction.dataset_ids[0]


def _page[T](items: list[T], offset: int, limit: int | None) -> list[T]:
    return items[offset:] if limit is None else items[offset:offset + limit]


class InMemoryExperimentStore(ExperimentRepository):
    """Volatile; same rules as the PostgreSQL store. Lost at restart."""

    def __init__(self) -> None:
        self._datasets: dict[str, tuple[ExperimentalDataset, Columns]] = {}
        self._predictions: dict[str, tuple[Prediction, ModelEvaluation]] = {}
        self._results: dict[str, ExperimentalResult] = {}
        self._updates: dict[str, ModelUpdate] = {}
        self._activations: list[ModelActivation] = []
        self._calibrations: list[IntervalCalibration] = []
        self._lock = threading.Lock()

    def add_dataset(
        self, dataset: ExperimentalDataset, columns: Columns
    ) -> tuple[ExperimentalDataset, bool]:
        with self._lock:
            for existing, _ in self._datasets.values():
                if (existing.project_id, existing.content_sha256) == (
                    dataset.project_id, dataset.content_sha256
                ):
                    return existing, False
            self._datasets[dataset.id] = (dataset, {k: list(v) for k, v in columns.items()})
            return dataset, True

    def list_datasets(
        self, project_id: str, *,
        limit: int | None = None, offset: int = 0, newest_first: bool = False,
    ) -> list[ExperimentalDataset]:
        with self._lock:
            found = [d for d, _ in self._datasets.values() if d.project_id == project_id]
        found.sort(key=lambda d: (d.created_at, d.id), reverse=newest_first)
        return _page(found, offset, limit)

    def get_dataset_metadata(
        self, project_id: str, dataset_id: str,
    ) -> ExperimentalDataset | None:
        with self._lock:
            entry = self._datasets.get(dataset_id)
            return entry[0] if entry is not None and entry[0].project_id == project_id else None

    def get_dataset(
        self, project_id: str, dataset_id: str
    ) -> tuple[ExperimentalDataset, Columns] | None:
        with self._lock:
            entry = self._datasets.get(dataset_id)
            if entry is None or entry[0].project_id != project_id:
                return None
            return entry[0], {k: list(v) for k, v in entry[1].items()}

    def delete_dataset(self, project_id: str, dataset_id: str) -> bool:
        with self._lock:
            entry = self._datasets.get(dataset_id)
            if entry is None or entry[0].project_id != project_id:
                return False
            if any(dataset_id in p.dataset_ids for p, _ in self._predictions.values()):
                raise DatasetInUseError(dataset_id)
            del self._datasets[dataset_id]
            return True

    def add_predictions(
        self, predictions: Sequence[Prediction], evaluation: ModelEvaluation
    ) -> None:
        with self._lock:
            for prediction in predictions:
                dataset = self._datasets.get(_dataset_id(prediction))
                if dataset is None or dataset[0].project_id != prediction.project_id:
                    raise ValueError("the dataset of this prediction does not exist")
            for prediction in predictions:
                self._predictions[prediction.id] = (prediction, evaluation)

    def list_predictions(
        self, project_id: str, dataset_id: str | None = None, *,
        limit: int | None = None, offset: int = 0, newest_first: bool = False,
    ) -> list[Prediction]:
        with self._lock:
            found = [
                p for p, _ in self._predictions.values()
                if p.project_id == project_id
                and (dataset_id is None or dataset_id in p.dataset_ids)
            ]
        found.sort(key=lambda p: (p.generated_at, p.id), reverse=newest_first)
        return _page(found, offset, limit)

    def count_predictions(self, project_id: str, dataset_id: str | None = None) -> int:
        return len(self.list_predictions(project_id, dataset_id))

    def get_prediction(
        self, project_id: str, prediction_id: str
    ) -> tuple[Prediction, ModelEvaluation] | None:
        with self._lock:
            entry = self._predictions.get(prediction_id)
            return entry if entry is not None and entry[0].project_id == project_id else None

    def add_result(self, result: ExperimentalResult) -> None:
        with self._lock:
            entry = self._predictions.get(result.prediction_id or "")
            if entry is None or entry[0].project_id != result.project_id:
                raise ValueError("the prediction of this result does not exist")
            self._results[result.id] = result

    def list_results(
        self, project_id: str, prediction_id: str | None = None
    ) -> list[ExperimentalResult]:
        with self._lock:
            found = [
                r for r in self._results.values()
                if r.project_id == project_id
                and (prediction_id is None or r.prediction_id == prediction_id)
            ]
        return sorted(found, key=lambda r: (r.created_at, r.id))

    def add_model_update(self, update: ModelUpdate) -> None:
        with self._lock:
            dataset = self._datasets.get(update.dataset_id)
            if dataset is None or dataset[0].project_id != update.project_id:
                raise ValueError("the dataset of this update does not exist")
            if any(u.dataset_id == update.dataset_id
                   and u.status is ModelUpdateStatus.CANDIDATE
                   for u in self._updates.values()):
                raise CandidateExistsError(update.dataset_id)
            self._updates[update.id] = update

    def get_model_update(self, project_id: str, update_id: str) -> ModelUpdate | None:
        with self._lock:
            found = self._updates.get(update_id)
            return found if found is not None and found.project_id == project_id else None

    def list_model_updates(
        self, project_id: str, dataset_id: str, *,
        limit: int | None = None, offset: int = 0,
        update_status: ModelUpdateStatus | None = None,
    ) -> list[ModelUpdate]:
        with self._lock:
            found = [
                u for u in self._updates.values()
                if (u.project_id, u.dataset_id) == (project_id, dataset_id)
                and (update_status is None or u.status is update_status)
            ]
        found.sort(key=lambda u: (u.created_at, u.id))
        return _page(found, offset, limit)

    def next_model_version(self, project_id: str, dataset_id: str) -> int:
        with self._lock:
            versions = (
                u.model_version for u in self._updates.values()
                if (u.project_id, u.dataset_id) == (project_id, dataset_id)
                and u.model_version is not None
            )
            return max(versions, default=1) + 1

    def get_model_update_by_version(
        self, project_id: str, dataset_id: str, version: int,
    ) -> ModelUpdate | None:
        with self._lock:
            return next((
                u for u in self._updates.values()
                if (u.project_id, u.dataset_id, u.model_version)
                == (project_id, dataset_id, version)
            ), None)

    def decide_model_update(
        self, update: ModelUpdate, activation: ModelActivation | None
    ) -> bool:
        with self._lock:
            stored = self._updates.get(update.id)
            if stored is None or stored.status is not ModelUpdateStatus.CANDIDATE:
                return False
            self._updates[update.id] = update
            if activation is not None:
                self._activations.append(activation)
            return True

    def add_activation(self, activation: ModelActivation) -> None:
        with self._lock:
            dataset = self._datasets.get(activation.dataset_id)
            if dataset is None or dataset[0].project_id != activation.project_id:
                raise ValueError("the dataset of this activation does not exist")
            self._activations.append(activation)

    def list_activations(
        self, project_id: str, dataset_id: str, *,
        limit: int | None = None, offset: int = 0, newest_first: bool = False,
    ) -> list[ModelActivation]:
        with self._lock:
            found = [a for a in self._activations
                     if (a.project_id, a.dataset_id) == (project_id, dataset_id)]
        found.sort(key=lambda a: (a.created_at, a.id), reverse=newest_first)
        return _page(found, offset, limit)

    def add_interval_calibration(self, calibration: IntervalCalibration) -> None:
        with self._lock:
            dataset = self._datasets.get(calibration.dataset_id)
            if dataset is None or dataset[0].project_id != calibration.project_id:
                raise ValueError("the dataset of this calibration does not exist")
            self._calibrations.append(calibration)

    def list_interval_calibrations(
        self, project_id: str, dataset_id: str, *,
        limit: int | None = None, offset: int = 0, newest_first: bool = False,
        version: int | None = None,
    ) -> list[IntervalCalibration]:
        with self._lock:
            found = [
                c for c in self._calibrations
                if (c.project_id, c.dataset_id) == (project_id, dataset_id)
                and (version is None or c.model_version == version)
            ]
        found.sort(key=lambda c: (c.created_at, c.id), reverse=newest_first)
        return _page(found, offset, limit)

    def forget_project(self, project_id: str) -> None:
        with self._lock:
            self._calibrations = [c for c in self._calibrations if c.project_id != project_id]
            self._activations = [a for a in self._activations if a.project_id != project_id]
            self._updates = {
                k: u for k, u in self._updates.items() if u.project_id != project_id
            }
            self._results = {
                k: r for k, r in self._results.items() if r.project_id != project_id
            }
            self._predictions = {
                k: v for k, v in self._predictions.items() if v[0].project_id != project_id
            }
            self._datasets = {
                k: v for k, v in self._datasets.items() if v[0].project_id != project_id
            }


class SqlExperimentStore(ExperimentRepository):
    def __init__(self, engine: Engine) -> None:
        self._sessions: sessionmaker[Session] = sessionmaker(engine, expire_on_commit=False)

    def add_dataset(
        self, dataset: ExperimentalDataset, columns: Columns
    ) -> tuple[ExperimentalDataset, bool]:
        same_content = select(DatasetRow).where(
            DatasetRow.project_id == dataset.project_id,
            DatasetRow.content_sha256 == dataset.content_sha256,
        )
        with self._sessions() as session:
            row = session.scalar(same_content)
            if row is not None:
                return ExperimentalDataset.model_validate(row.snapshot), False
        try:
            with self._sessions.begin() as session:
                session.add(DatasetRow(
                    id=dataset.id, project_id=dataset.project_id,
                    content_sha256=dataset.content_sha256, created_at=dataset.created_at,
                    snapshot=dataset.model_dump(mode="json"), data=columns,
                ))
        except IntegrityError as exc:
            if isinstance(exc.orig, ForeignKeyViolation):
                raise ValueError(f"project {dataset.project_id} does not exist") from exc
            with self._sessions() as session:  # lost a race with the same table
                row = session.scalar(same_content)
                if row is None:
                    raise
                return ExperimentalDataset.model_validate(row.snapshot), False
        return dataset, True

    def list_datasets(
        self, project_id: str, *,
        limit: int | None = None, offset: int = 0, newest_first: bool = False,
    ) -> list[ExperimentalDataset]:
        order = (DatasetRow.created_at, DatasetRow.id)
        statement = (
            select(DatasetRow.snapshot).where(DatasetRow.project_id == project_id)
            .order_by(*(c.desc() for c in order) if newest_first else order)
            .offset(offset).limit(limit)
        )
        with self._sessions() as session:
            return [
                ExperimentalDataset.model_validate(snapshot)
                for snapshot in session.scalars(statement)
            ]

    def get_dataset_metadata(
        self, project_id: str, dataset_id: str,
    ) -> ExperimentalDataset | None:
        if _ID.fullmatch(dataset_id) is None:
            return None
        statement = select(DatasetRow.snapshot).where(
            DatasetRow.id == dataset_id, DatasetRow.project_id == project_id,
        )
        with self._sessions() as session:
            snapshot = session.scalar(statement)
            return None if snapshot is None else ExperimentalDataset.model_validate(snapshot)

    def _dataset_row(self, session: Session, project_id: str, dataset_id: str) -> DatasetRow | None:
        if _ID.fullmatch(dataset_id) is None:
            return None
        return session.scalar(select(DatasetRow).where(
            DatasetRow.id == dataset_id, DatasetRow.project_id == project_id
        ))

    def get_dataset(
        self, project_id: str, dataset_id: str
    ) -> tuple[ExperimentalDataset, Columns] | None:
        with self._sessions() as session:
            row = self._dataset_row(session, project_id, dataset_id)
            if row is None:
                return None
            return ExperimentalDataset.model_validate(row.snapshot), dict(row.data)

    def delete_dataset(self, project_id: str, dataset_id: str) -> bool:
        with self._sessions.begin() as session:
            row = self._dataset_row(session, project_id, dataset_id)
            if row is None:
                return False
            if session.scalar(select(exists().where(PredictionRow.dataset_id == dataset_id))):
                raise DatasetInUseError(dataset_id)
            try:
                session.execute(delete(DatasetRow).where(DatasetRow.id == dataset_id))
                session.flush()
            except IntegrityError as exc:  # a prediction arrived in between
                raise DatasetInUseError(dataset_id) from exc
            return True

    def add_predictions(
        self, predictions: Sequence[Prediction], evaluation: ModelEvaluation
    ) -> None:
        try:
            with self._sessions.begin() as session:
                for prediction in predictions:
                    if self._dataset_row(
                        session, prediction.project_id, _dataset_id(prediction)
                    ) is None:
                        raise ValueError("the dataset of this prediction does not exist")
                    session.add(PredictionRow(
                        id=prediction.id, project_id=prediction.project_id,
                        dataset_id=_dataset_id(prediction), created_at=prediction.generated_at,
                        snapshot=prediction.model_dump(mode="json"),
                        evaluation=evaluation.model_dump(mode="json"),
                    ))
        except IntegrityError as exc:
            raise ValueError("the project or dataset of this prediction is gone") from exc

    def list_predictions(
        self, project_id: str, dataset_id: str | None = None, *,
        limit: int | None = None, offset: int = 0, newest_first: bool = False,
    ) -> list[Prediction]:
        statement = select(PredictionRow).where(PredictionRow.project_id == project_id)
        if dataset_id is not None:
            statement = statement.where(PredictionRow.dataset_id == dataset_id)
        order = (PredictionRow.created_at, PredictionRow.id)
        statement = statement.order_by(*(c.desc() for c in order) if newest_first else order)
        statement = statement.offset(offset)
        if limit is not None:
            statement = statement.limit(limit)
        with self._sessions() as session:
            return [Prediction.model_validate(row.snapshot) for row in session.scalars(statement)]

    def count_predictions(self, project_id: str, dataset_id: str | None = None) -> int:
        statement = select(func.count()).select_from(PredictionRow).where(
            PredictionRow.project_id == project_id
        )
        if dataset_id is not None:
            statement = statement.where(PredictionRow.dataset_id == dataset_id)
        with self._sessions() as session:
            return int(session.scalar(statement) or 0)

    def get_prediction(
        self, project_id: str, prediction_id: str
    ) -> tuple[Prediction, ModelEvaluation] | None:
        if _ID.fullmatch(prediction_id) is None:
            return None
        with self._sessions() as session:
            row = session.scalar(select(PredictionRow).where(
                PredictionRow.id == prediction_id, PredictionRow.project_id == project_id
            ))
            if row is None:
                return None
            return (Prediction.model_validate(row.snapshot),
                    ModelEvaluation.model_validate(row.evaluation))

    def add_result(self, result: ExperimentalResult) -> None:
        if self.get_prediction(result.project_id, result.prediction_id or "") is None:
            raise ValueError("the prediction of this result does not exist")
        try:
            with self._sessions.begin() as session:
                session.add(ExperimentalResultRow(
                    id=result.id, project_id=result.project_id,
                    prediction_id=result.prediction_id, created_at=result.created_at,
                    snapshot=result.model_dump(mode="json"),
                ))
        except IntegrityError as exc:
            raise ValueError("the prediction of this result is gone") from exc

    def list_results(
        self, project_id: str, prediction_id: str | None = None
    ) -> list[ExperimentalResult]:
        statement = select(ExperimentalResultRow).where(
            ExperimentalResultRow.project_id == project_id
        )
        if prediction_id is not None:
            statement = statement.where(ExperimentalResultRow.prediction_id == prediction_id)
        statement = statement.order_by(ExperimentalResultRow.created_at, ExperimentalResultRow.id)
        with self._sessions() as session:
            return [
                ExperimentalResult.model_validate(row.snapshot)
                for row in session.scalars(statement)
            ]

    def add_model_update(self, update: ModelUpdate) -> None:
        try:
            with self._sessions.begin() as session:
                if self._dataset_row(session, update.project_id, update.dataset_id) is None:
                    raise ValueError("the dataset of this update does not exist")
                session.add(ModelUpdateRow(
                    id=update.id, project_id=update.project_id, dataset_id=update.dataset_id,
                    status=update.status.value, created_at=update.created_at,
                    snapshot=update.model_dump(mode="json"),
                ))
        except IntegrityError as exc:
            if isinstance(exc.orig, UniqueViolation):
                raise CandidateExistsError(update.dataset_id) from exc
            raise ValueError("the project or dataset of this update is gone") from exc

    def get_model_update(self, project_id: str, update_id: str) -> ModelUpdate | None:
        if _ID.fullmatch(update_id) is None:
            return None
        with self._sessions() as session:
            row = session.scalar(select(ModelUpdateRow).where(
                ModelUpdateRow.id == update_id, ModelUpdateRow.project_id == project_id
            ))
            return None if row is None else ModelUpdate.model_validate(row.snapshot)

    def list_model_updates(
        self, project_id: str, dataset_id: str, *,
        limit: int | None = None, offset: int = 0,
        update_status: ModelUpdateStatus | None = None,
    ) -> list[ModelUpdate]:
        statement = select(ModelUpdateRow.snapshot).where(
            ModelUpdateRow.project_id == project_id, ModelUpdateRow.dataset_id == dataset_id,
        )
        if update_status is not None:
            statement = statement.where(ModelUpdateRow.status == update_status.value)
        statement = statement.order_by(
            ModelUpdateRow.created_at, ModelUpdateRow.id,
        ).offset(offset).limit(limit)
        with self._sessions() as session:
            return [ModelUpdate.model_validate(snapshot) for snapshot in session.scalars(statement)]

    def next_model_version(self, project_id: str, dataset_id: str) -> int:
        statement = select(func.max(ModelUpdateRow.snapshot["model_version"].as_integer())).where(
            ModelUpdateRow.project_id == project_id, ModelUpdateRow.dataset_id == dataset_id,
            ModelUpdateRow.status == ModelUpdateStatus.APPROVED.value,
        )
        with self._sessions() as session:
            highest = session.scalar(statement)
            return (int(highest) if highest is not None else 1) + 1

    def get_model_update_by_version(
        self, project_id: str, dataset_id: str, version: int,
    ) -> ModelUpdate | None:
        statement = (
            select(ModelUpdateRow.snapshot)
            .where(
                ModelUpdateRow.project_id == project_id, ModelUpdateRow.dataset_id == dataset_id,
                ModelUpdateRow.status == ModelUpdateStatus.APPROVED.value,
                ModelUpdateRow.snapshot["model_version"].as_integer() == version,
            )
            .order_by(ModelUpdateRow.created_at, ModelUpdateRow.id).limit(1)
        )
        with self._sessions() as session:
            snapshot = session.scalar(statement)
            return None if snapshot is None else ModelUpdate.model_validate(snapshot)

    @staticmethod
    def _activation_row(activation: ModelActivation) -> ModelActivationRow:
        return ModelActivationRow(
            id=activation.id, project_id=activation.project_id,
            dataset_id=activation.dataset_id, created_at=activation.created_at,
            snapshot=activation.model_dump(mode="json"),
        )

    def decide_model_update(
        self, update: ModelUpdate, activation: ModelActivation | None
    ) -> bool:
        with self._sessions.begin() as session:
            changed = session.execute(
                update_rows(ModelUpdateRow)
                .where(ModelUpdateRow.id == update.id,
                       ModelUpdateRow.status == ModelUpdateStatus.CANDIDATE.value)
                .values(status=update.status.value, snapshot=update.model_dump(mode="json"))
                .returning(ModelUpdateRow.id)
            ).first()
            if changed is None:
                return False
            if activation is not None:
                session.add(self._activation_row(activation))
            return True

    def add_activation(self, activation: ModelActivation) -> None:
        try:
            with self._sessions.begin() as session:
                if self._dataset_row(
                    session, activation.project_id, activation.dataset_id
                ) is None:
                    raise ValueError("the dataset of this activation does not exist")
                session.add(self._activation_row(activation))
        except IntegrityError as exc:
            raise ValueError("the project or dataset of this activation is gone") from exc

    def list_activations(
        self, project_id: str, dataset_id: str, *,
        limit: int | None = None, offset: int = 0, newest_first: bool = False,
    ) -> list[ModelActivation]:
        order = (ModelActivationRow.created_at, ModelActivationRow.id)
        statement = (
            select(ModelActivationRow.snapshot)
            .where(ModelActivationRow.project_id == project_id,
                   ModelActivationRow.dataset_id == dataset_id)
            .order_by(*(c.desc() for c in order) if newest_first else order)
            .offset(offset).limit(limit)
        )
        with self._sessions() as session:
            return [
                ModelActivation.model_validate(snapshot) for snapshot in session.scalars(statement)
            ]

    def add_interval_calibration(self, calibration: IntervalCalibration) -> None:
        try:
            with self._sessions.begin() as session:
                if self._dataset_row(
                    session, calibration.project_id, calibration.dataset_id
                ) is None:
                    raise ValueError("the dataset of this calibration does not exist")
                session.add(IntervalCalibrationRow(
                    id=calibration.id, project_id=calibration.project_id,
                    dataset_id=calibration.dataset_id, created_at=calibration.created_at,
                    snapshot=calibration.model_dump(mode="json"),
                ))
        except IntegrityError as exc:
            raise ValueError("the project or dataset of this calibration is gone") from exc

    def list_interval_calibrations(
        self, project_id: str, dataset_id: str, *,
        limit: int | None = None, offset: int = 0, newest_first: bool = False,
        version: int | None = None,
    ) -> list[IntervalCalibration]:
        statement = select(IntervalCalibrationRow.snapshot).where(
            IntervalCalibrationRow.project_id == project_id,
            IntervalCalibrationRow.dataset_id == dataset_id,
        )
        if version is not None:
            statement = statement.where(
                IntervalCalibrationRow.snapshot["model_version"].as_integer() == version,
            )
        order = (IntervalCalibrationRow.created_at, IntervalCalibrationRow.id)
        statement = statement.order_by(
            *(c.desc() for c in order) if newest_first else order,
        ).offset(offset).limit(limit)
        with self._sessions() as session:
            return [
                IntervalCalibration.model_validate(snapshot)
                for snapshot in session.scalars(statement)
            ]

    def forget_project(self, project_id: str) -> None:
        """Nothing to do: the rows go with the project (ON DELETE CASCADE)."""
