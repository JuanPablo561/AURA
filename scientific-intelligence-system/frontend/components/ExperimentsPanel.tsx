"use client";

import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";

import { ModelUpdatesPanel } from "@/components/ModelUpdatesPanel";
import { Pager } from "@/components/Pager";
import { parseTable } from "@/components/PredictionPanel";
import { Failure } from "@/components/records";
import { type Relation, RowRelationFields, relationPayload } from "@/components/RowRelation";
import { type ApiError, api } from "@/lib/api";

interface Quantity { value: number; unit: string }

export interface Dataset {
  id: string;
  name: string;
  n_rows: number;
  is_synthetic: boolean;
  content_sha256: string;
  variables: { name: string; unit: string; role: "input" | "output" | "metadata" }[];
  row_relation?: "independent" | "grouped" | "time_ordered";
  group_labels?: string[] | null;
}

export interface StoredPrediction {
  id: string;
  dataset_ids: string[];
  model_id: string;
  inputs: Record<string, Quantity>;
  output_variables: string[];
  central: Record<string, Quantity>;
  uncertainty: Record<string, {
    interval_lower: number | null; interval_upper: number | null; interval_level: number | null;
  }[]>;
  extrapolation_risk: "in_domain" | "borderline" | "extrapolation" | "not_assessed";
  frozen_at: string;
  frozen_sha256: string;
}

interface Comparison {
  unit: string;
  observed: number;
  error: number;
  inside_interval: boolean | null;
  retrospective: boolean;
}

export interface ObservationView {
  result: { id: string; observed_at: string; authorized_by: string };
  comparison: Comparison;
}

interface PredictionDetail {
  intact: boolean; n_observations: number; observations: ObservationView[];
}

export const DATASETS_PER_PAGE = 10;
export const PREDICTIONS_PER_PAGE = 20;
export const MEASUREMENTS_PER_PAGE = 50;

export interface Assessment {
  n_predictions: number;
  n_compared: number;
  n_retrospective_excluded: number;
  n_tampered_excluded: number;
  mae: number | null;
  rmse: number | null;
  bias: number | null;
  interval_coverage: number | null;
  nominal_coverage: number | null;
  recalibration_suggested: boolean;
  message: string;
}

interface StoredRun {
  report: {
    selected_model: string;
    warnings: string[];
    test_metrics: { n: number; rmse: number; baseline_rmse: number };
  };
  predictions: StoredPrediction[];
}

const RISK = {
  in_domain: { label: "Inside the data", tone: "" },
  borderline: { label: "Edge of the data", tone: "caution" },
  extrapolation: { label: "Extrapolation", tone: "caution" },
  not_assessed: { label: "Not assessed", tone: "caution" },
};

function num(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : Number(value.toPrecision(4)).toString();
}

function failure(caught: unknown): ApiError | { message: string } {
  return caught instanceof Error ? caught : { message: "The request failed." };
}

function inputsOf(dataset: Dataset) {
  return dataset.variables.filter((variable) => variable.role === "input");
}

function AddDataset({ projectId, onAdded }: { projectId: string; onAdded: () => void }) {
  const [name, setName] = useState("");
  const [table, setTable] = useState("");
  const [units, setUnits] = useState("");
  const [provenance, setProvenance] = useState("");
  const [notes, setNotes] = useState("");
  const [relation, setRelation] = useState<Relation>("independent");
  const [labels, setLabels] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ message: string } | null>(null);

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const { inputs, output } = parseTable(table, units, "");
      await api.post<Dataset>(`/projects/${projectId}/datasets`, {
        name: name.trim(), inputs, output, is_synthetic: provenance === "synthetic",
        notes: notes.trim(), ...relationPayload(relation, labels, output.values.length),
      });
      setName(""); setTable(""); setUnits(""); setProvenance(""); setNotes("");
      setRelation("independent"); setLabels("");
      onAdded();
    } catch (caught) {
      setError(failure(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className="stack measure">
      <summary className="linkish">Add a dataset</summary>
      <form onSubmit={save} className="stack">
        <fieldset disabled={busy} className="stack rheology-fields">
          <legend className="rheology-legend">New dataset</legend>
          <div>
            <label htmlFor="dataset-name">Dataset name</label>
            <input id="dataset-name" type="text" value={name} maxLength={200} required
              onChange={(event) => setName(event.target.value)} />
          </div>
          <div>
            <label htmlFor="dataset-table">Table</label>
            <p className="small muted" id="dataset-table-help">
              First line: column names, with the measured output last. Then one row per
              observation, at least ten. Commas, tabs or spaces; a period for decimals.
            </p>
            <textarea id="dataset-table" aria-describedby="dataset-table-help" value={table}
              rows={8} required onChange={(event) => setTable(event.target.value)} />
          </div>
          <div>
            <label htmlFor="dataset-units">Units</label>
            <p className="small muted" id="dataset-units-help">
              One per column, separated by commas. Write “dimensionless” when there is none.
            </p>
            <input id="dataset-units" type="text" aria-describedby="dataset-units-help"
              value={units} required onChange={(event) => setUnits(event.target.value)} />
          </div>
          <RowRelationFields id="dataset" relation={relation} labels={labels}
            onRelation={setRelation} onLabels={setLabels} />
          <div>
            <label htmlFor="dataset-provenance">Data source</label>
            <select id="dataset-provenance" value={provenance} required
              onChange={(event) => setProvenance(event.target.value)}>
              <option value="">Choose a source</option>
              <option value="measured">Experimental measurements</option>
              <option value="synthetic">Synthetic data</option>
            </select>
          </div>
          <div>
            <label htmlFor="dataset-notes">Source notes <span className="muted">(optional)</span></label>
            <input id="dataset-notes" type="text" value={notes} maxLength={1000}
              onChange={(event) => setNotes(event.target.value)} />
          </div>
          <button className="button" type="submit">{busy ? "Saving…" : "Save dataset"}</button>
        </fieldset>
        {error && <Failure error={error} />}
      </form>
    </details>
  );
}

function DatasetItem({ projectId, dataset, onPredicted, onRemoved }: {
  projectId: string; dataset: Dataset; onPredicted: () => void; onRemoved: () => void;
}) {
  const [points, setPoints] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ message: string } | null>(null);
  const [run, setRun] = useState<StoredRun | null>(null);
  const inputs = inputsOf(dataset);
  const output = dataset.variables.find((variable) => variable.role === "output");
  const field = `points-${dataset.id}`;

  async function predict(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setRun(null);
    try {
      const queryPoints = points.split(/\r?\n/).map((line) => line.trim()).filter(Boolean).map(
        (line, index) => {
          const values = (line.includes(",") ? line.split(",") : line.split(/\s+/)).map(
            (value) => Number(value.trim()),
          );
          if (values.length !== inputs.length || values.some((value) => !Number.isFinite(value))) {
            throw new Error(`Point ${index + 1} needs ${inputs.length} finite numbers.`);
          }
          return Object.fromEntries(inputs.map((input, i) => [input.name, values[i] as number]));
        },
      );
      if (queryPoints.length === 0) throw new Error("Enter at least one point to predict.");
      setRun(await api.post<StoredRun>(
        `/projects/${projectId}/datasets/${dataset.id}/predictions`, { query_points: queryPoints },
      ));
      setPoints("");
      onPredicted();
    } catch (caught) {
      setError(failure(caught));
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    setError(null);
    try {
      await api.delete(`/projects/${projectId}/datasets/${dataset.id}`);
      onRemoved();
    } catch (caught) {
      setError(failure(caught));
    }
  }

  return (
    <li className="stack">
      <div className="row">
        <h3>{dataset.name}</h3>
        <span className={`tag ${dataset.is_synthetic ? "caution" : ""}`}>
          {dataset.is_synthetic ? "Synthetic data" : "Experimental measurements"}
        </span>
      </div>
      <p className="small muted">
        {dataset.n_rows} rows · inputs {inputs.map((v) => `${v.name} (${v.unit})`).join(", ")}
        {" "}· output {output?.name} ({output?.unit}) · SHA-256 {dataset.content_sha256.slice(0, 12)}…
      </p>
      {dataset.row_relation === "grouped" && (
        <p className="small">
          Rows belong to {dataset.group_labels?.length} groups: models are tested on whole
          groups they were not fitted to.
        </p>
      )}
      {dataset.row_relation === "time_ordered" && (
        <p className="small">
          Rows are in time order: models are tested on the latest rows.
        </p>
      )}
      <form onSubmit={predict} className="stack measure">
        <div>
          <label htmlFor={field}>Points to predict from “{dataset.name}”</label>
          <p className="small muted" id={`${field}-help`}>
            One point per line: {inputs.map((v) => `${v.name} in ${v.unit}`).join(", ")}. Each
            prediction is stored and frozen so it can be checked against a later measurement.
          </p>
          <textarea id={field} aria-describedby={`${field}-help`} value={points} rows={2}
            disabled={busy} onChange={(event) => setPoints(event.target.value)} />
        </div>
        <div className="row">
          <button className="button" type="submit" disabled={busy}>
            {busy ? "Predicting…" : "Predict and store"}
          </button>
          <button className="linkish" type="button" onClick={remove}>Delete dataset</button>
        </div>
      </form>
      {error && <Failure error={error} />}
      {run && (
        <div className="notice stack measure" role="status">
          <p>
            {run.predictions.length} prediction(s) stored. Model: {run.report.selected_model};
            {" "}error on {run.report.test_metrics.n} held-out rows {num(run.report.test_metrics.rmse)}
            {" "}(mean baseline {num(run.report.test_metrics.baseline_rmse)}).
          </p>
          {run.report.warnings.map((warning) => <p className="small" key={warning}>{warning}</p>)}
        </div>
      )}
      <ModelUpdatesPanel projectId={projectId} datasetId={dataset.id} />
    </li>
  );
}

function PredictionItem({ projectId, prediction, datasetName, onObserved }: {
  projectId: string; prediction: StoredPrediction; datasetName: string; onObserved: () => void;
}) {
  const variable = prediction.output_variables[0] as string;
  const central = prediction.central[variable] as Quantity;
  const interval = (prediction.uncertainty[variable] ?? []).find((u) => u.interval_lower !== null);
  const [detail, setDetail] = useState<PredictionDetail | null>(null);
  const [value, setValue] = useState("");
  const [unit, setUnit] = useState(central.unit);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ message: string } | null>(null);
  const path = `/projects/${projectId}/predictions/${prediction.id}`;
  const where = Object.entries(prediction.inputs)
    .map(([name, quantity]) => `${name} = ${num(quantity.value)} ${quantity.unit}`).join(", ");

  const [offset, setOffset] = useState(0);

  const load = useCallback((at: number) => {
    api.get<PredictionDetail>(path, { limit: MEASUREMENTS_PER_PAGE, offset: at }).then(
      (next) => { setDetail(next); setOffset(at); },
      (caught) => setError(failure(caught)),
    );
  }, [path]);

  async function record(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (!Number.isFinite(Number(value)) || !value.trim()) throw new Error("Enter the measured value.");
      await api.post<ObservationView>(`${path}/observations`, { value: Number(value), unit: unit.trim() });
      setValue("");
      // The new measurement is the last one: show the page it lands on.
      const before = detail?.n_observations ?? 0;
      load(Math.floor(before / MEASUREMENTS_PER_PAGE) * MEASUREMENTS_PER_PAGE);
      onObserved();
    } catch (caught) {
      setError(failure(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="stack">
      <div className="row">
        <h3>{variable} at {where}</h3>
        <span className="tag">Prediction, not a measurement</span>
        <span className={`tag ${RISK[prediction.extrapolation_risk].tone}`}>
          {RISK[prediction.extrapolation_risk].label}
        </span>
      </div>
      <p>
        <strong>{num(central.value)} {central.unit}</strong>
        {interval && (
          <> · {Math.round((interval.interval_level ?? 0) * 100)}% interval {num(interval.interval_lower)} to
            {" "}{num(interval.interval_upper)} {central.unit}</>
        )}
      </p>
      <p className="small muted">
        Model {prediction.model_id} · dataset {datasetName} · frozen
        {" "}{new Date(prediction.frozen_at).toLocaleString()} · SHA-256 {prediction.frozen_sha256.slice(0, 12)}…
      </p>
      <details className="stack measure" onToggle={(event) => {
        if ((event.target as HTMLDetailsElement).open && !detail) load(0);
      }}>
        <summary className="linkish">Measurements for this prediction</summary>
        {detail && !detail.intact && (
          <p className="notice stop">
            The stored prediction no longer matches its frozen hash. It cannot be compared with
            measurements.
          </p>
        )}
        {detail?.intact && detail.n_observations === 0 && (
          <p className="muted">No measurement recorded yet.</p>
        )}
        {detail?.intact && (
          <Pager label={`Pages of measurements for ${variable} at ${where}`} noun="Measurements"
            order="oldest first" offset={offset} shown={detail.observations.length}
            total={detail.n_observations} size={MEASUREMENTS_PER_PAGE} onMove={load} />
        )}
        {detail?.intact && detail.observations.length > 0 && (
          <table aria-label={`Measurements for ${variable} at ${where}`}>
            <thead>
              <tr>
                <th scope="col">Measured ({central.unit})</th>
                <th scope="col">Predicted − measured</th>
                <th scope="col">Inside interval</th>
                <th scope="col">Recorded by</th>
              </tr>
            </thead>
            <tbody>
              {detail.observations.map(({ result, comparison }) => (
                <tr key={result.id}>
                  <td>{num(comparison.observed)}</td>
                  <td>{num(comparison.error)}</td>
                  <td>
                    {comparison.retrospective
                      ? "Not counted: measured before the prediction"
                      : comparison.inside_interval === null ? "—"
                        : comparison.inside_interval ? "Yes" : "No"}
                  </td>
                  <td>{result.authorized_by}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <form onSubmit={record} className="row">
          <div>
            <label htmlFor={`value-${prediction.id}`}>Measured value</label>
            <input id={`value-${prediction.id}`} type="text" inputMode="decimal" value={value}
              disabled={busy} required onChange={(event) => setValue(event.target.value)} />
          </div>
          <div>
            <label htmlFor={`unit-${prediction.id}`}>Unit</label>
            <input id={`unit-${prediction.id}`} type="text" value={unit} maxLength={40}
              disabled={busy} required onChange={(event) => setUnit(event.target.value)} />
          </div>
          <button className="button" type="submit" disabled={busy}>
            {busy ? "Recording…" : "Record measurement"}
          </button>
        </form>
        {error && <Failure error={error} />}
      </details>
    </li>
  );
}

function AssessmentSummary({ assessment }: { assessment: Assessment }) {
  return (
    <div className={`notice stack measure ${assessment.recalibration_suggested ? "caution" : ""}`}>
      <p><strong>How stored predictions have fared.</strong> {assessment.message}</p>
      {assessment.n_compared > 0 && (
        <p>
          {assessment.n_compared} measurement(s) compared · mean absolute error {num(assessment.mae)}
          {" "}· RMSE {num(assessment.rmse)} · bias {num(assessment.bias)}
          {assessment.interval_coverage !== null && (
            <> · {Math.round(assessment.interval_coverage * 100)}% inside their interval
              {assessment.nominal_coverage !== null
                && ` (stated ${Math.round(assessment.nominal_coverage * 100)}%)`}</>
          )}
        </p>
      )}
      {(assessment.n_retrospective_excluded > 0 || assessment.n_tampered_excluded > 0) && (
        <p className="small">
          Not counted: {assessment.n_retrospective_excluded} measurement(s) dated before their
          prediction, {assessment.n_tampered_excluded} altered prediction(s).
        </p>
      )}
    </div>
  );
}

/** Datasets of a project, predictions frozen from them, and measurements recorded later. */
export function ExperimentsPanel({ projectId }: { projectId: string }) {
  const [datasetPage, setDatasetPage] = useState<{ rows: Dataset[]; offset: number } | null>(null);
  const [predictions, setPredictions] = useState<StoredPrediction[]>([]);
  const [assessment, setAssessment] = useState<Assessment | null>(null);
  const [linkedNames, setLinkedNames] = useState<Record<string, string>>({});
  const [datasetError, setDatasetError] = useState<{ message: string } | null>(null);
  const [predictionError, setPredictionError] = useState<{ message: string } | null>(null);
  const [loadingDatasets, setLoadingDatasets] = useState(false);
  const [loadingPredictions, setLoadingPredictions] = useState(false);
  const datasetRequest = useRef(0);
  const predictionRequest = useRef(0);
  const base = `/projects/${projectId}`;
  const [predictionOffset, setPredictionOffset] = useState(0);

  const loadDatasets = useCallback(async (offset: number) => {
    const request = ++datasetRequest.current;
    setLoadingDatasets(true);
    setDatasetError(null);
    const page = (at: number) => api.get<Dataset[]>(`${base}/datasets`, {
      limit: DATASETS_PER_PAGE + 1, offset: at, newest_first: true,
    });
    try {
      let rows = await page(offset);
      if (rows.length === 0 && offset > 0) {
        offset = 0;
        rows = await page(offset);
      }
      if (request === datasetRequest.current) setDatasetPage({ rows, offset });
    } catch (caught) {
      if (request === datasetRequest.current) setDatasetError(failure(caught));
    } finally {
      if (request === datasetRequest.current) setLoadingDatasets(false);
    }
  }, [base]);

  const loadPredictions = useCallback((at: number) => {
    const request = ++predictionRequest.current;
    setLoadingPredictions(true);
    setPredictionError(null);
    Promise.all([
      api.get<StoredPrediction[]>(`${base}/predictions`, {
        limit: PREDICTIONS_PER_PAGE, offset: at, newest_first: true,
      }),
      api.get<Assessment>(`${base}/prediction-assessment`),
    ]).then(([nextPredictions, nextAssessment]) => {
      if (request !== predictionRequest.current) return;
      if (nextPredictions.length === 0 && at > 0) { loadPredictions(0); return; }
      setPredictions(nextPredictions);
      setAssessment(nextAssessment);
      setPredictionOffset(at);
    }, (caught) => {
      if (request === predictionRequest.current) setPredictionError(failure(caught));
    }).finally(() => {
      if (request === predictionRequest.current) setLoadingPredictions(false);
    });
  }, [base]);

  useEffect(() => { void loadDatasets(0); loadPredictions(0); }, [loadDatasets, loadPredictions]);
  useEffect(() => {
    if (!datasetPage) return;
    const visibleIds = new Set(datasetPage.rows.map((dataset) => dataset.id));
    const missingIds = [...new Set(predictions.flatMap((prediction) => prediction.dataset_ids))]
      .filter((datasetId) => !visibleIds.has(datasetId));
    if (missingIds.length === 0) return;
    let current = true;
    void Promise.all(missingIds.map(async (datasetId) => {
      try {
        const { dataset } = await api.get<{ dataset: Dataset }>(
          `${base}/datasets/${datasetId}`, { include_columns: false },
        );
        return [datasetId, dataset.name] as const;
      } catch {
        // The stored ID still identifies the dataset when its name could not be read.
        return [datasetId, datasetId] as const;
      }
    })).then((names) => { if (current) setLinkedNames(Object.fromEntries(names)); });
    return () => { current = false; };
  }, [base, datasetPage, predictions]);

  const datasets = datasetPage?.rows.slice(0, DATASETS_PER_PAGE) ?? [];
  const names = { ...linkedNames, ...Object.fromEntries(
    (datasetPage?.rows ?? []).map((dataset) => [dataset.id, dataset.name]),
  ) };

  return (
    <div className="stack-lg prediction-results">
      <section className="stack" aria-labelledby="datasets-heading" aria-busy={loadingDatasets}>
        <h2 id="datasets-heading">Datasets</h2>
        {datasetError && <Failure error={datasetError} />}
        {!datasetPage && !datasetError && <p className="muted">Loading datasets…</p>}
        {datasetPage && datasets.length === 0 && (
          <p className="muted measure">
            No dataset yet. Add a table of measurements to predict from it and keep the
            predictions for later checking.
          </p>
        )}
        {datasetPage && (
          <Pager label="Pages of datasets" noun="Datasets" order="newest first"
            offset={datasetPage.offset} shown={datasets.length} size={DATASETS_PER_PAGE}
            hasNext={datasetPage.rows.length > DATASETS_PER_PAGE} busy={loadingDatasets}
            onMove={loadDatasets} />
        )}
        <ul className="list">
          {datasets.map((dataset) => (
            <DatasetItem key={dataset.id} projectId={projectId} dataset={dataset}
              onPredicted={() => loadPredictions(0)}
              onRemoved={() => { void loadDatasets(datasetPage?.offset ?? 0); }} />
          ))}
        </ul>
        <AddDataset projectId={projectId} onAdded={() => { void loadDatasets(0); }} />
      </section>

      <section className="stack" aria-labelledby="stored-heading" aria-busy={loadingPredictions}>
        <h2 id="stored-heading">Stored predictions</h2>
        {predictionError && <Failure error={predictionError} />}
        {assessment && predictions.length > 0 && <AssessmentSummary assessment={assessment} />}
        {!loadingPredictions && !predictionError && predictions.length === 0
          && <p className="muted">No stored prediction yet.</p>}
        <Pager label="Pages of stored predictions" noun="Predictions" order="newest first"
          offset={predictionOffset} shown={predictions.length}
          total={assessment?.n_predictions ?? predictions.length}
          size={PREDICTIONS_PER_PAGE} onMove={loadPredictions} busy={loadingPredictions} />
        <ul className="list">
          {predictions.map((prediction) => {
            const datasetId = prediction.dataset_ids[0];
            return (
              <PredictionItem key={prediction.id} projectId={projectId} prediction={prediction}
                datasetName={datasetId ? names[datasetId] ?? datasetId : "unknown"}
                onObserved={() => loadPredictions(predictionOffset)} />
            );
          })}
        </ul>
      </section>
    </div>
  );
}
