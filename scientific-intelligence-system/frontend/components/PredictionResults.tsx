interface Candidate {
  model: string;
  evaluated: boolean;
  reason_not_evaluated: string | null;
  cv_folds: number | null;
  cv_rmse: number | null;
  cv_mae: number | null;
}

interface PointPrediction {
  inputs: Record<string, number>;
  value: number;
  unit: string;
  interval_lower: number;
  interval_upper: number;
  interval_level: number;
  uncertainty: { kind: string; method: string; std: number | null }[];
  extrapolation_risk: "in_domain" | "borderline" | "extrapolation" | "not_assessed";
  domain_notes: string[];
}

export interface RegressionResponse {
  data_is_synthetic: boolean;
  notes: string;
  result: {
    random_seed: number;
    data: {
      n_rows: number;
      n_train: number;
      n_test: number;
      split?: {
        kind: "random" | "grouped" | "time_ordered";
        n_groups: number | null;
        n_test_groups: number | null;
      } | null;
      content_sha256: string;
      output: { name: string; unit: string };
    };
    candidates: Candidate[];
    selected_model: string;
    selection_note: string;
    test_metrics: {
      n: number;
      mae: number;
      rmse: number;
      r2: number | null;
      interval_level: number;
      interval_coverage: number;
      baseline_rmse: number;
      skill_vs_baseline: number;
    };
    predictions: PointPrediction[];
    validity_domain: string;
    limitations: string[];
    warnings: string[];
  };
}

const MODEL_NAMES: Record<string, string> = {
  mean_baseline: "Mean baseline",
  linear: "Linear regression",
  quadratic: "Quadratic regression",
  gaussian_process: "Gaussian process",
};

const RISK: Record<PointPrediction["extrapolation_risk"], { label: string; tone: string }> = {
  in_domain: { label: "Inside the data", tone: "" },
  borderline: { label: "Edge of the data", tone: "caution" },
  extrapolation: { label: "Extrapolation", tone: "caution" },
  not_assessed: { label: "Not assessed", tone: "caution" },
};

function modelName(model: string): string {
  return MODEL_NAMES[model] ?? model;
}

function numberLabel(value: number | null): string {
  return value === null ? "Unavailable" : Number(value.toPrecision(4)).toString();
}

function percent(value: number): string {
  return `${Math.round(value * 100)}%`;
}

function std(point: PointPrediction, kind: string): string {
  return numberLabel(point.uncertainty.find((item) => item.kind === kind)?.std ?? null);
}

export function PredictionResults({ response }: { response: RegressionResponse }) {
  const { result } = response;
  const metrics = result.test_metrics;
  const unit = result.data.output.unit;

  return (
    <section className="stack prediction-results" aria-labelledby="prediction-results">
      <h2 id="prediction-results">Model evaluation and predictions</h2>
      <div className="notice stack measure">
        <p>
          <strong>{response.data_is_synthetic ? "Synthetic data" : "Experimental measurements"}</strong>
          {" · "}{result.data.n_rows} rows, {result.data.n_train} used to fit and choose,
          {" "}{result.data.n_test} held out to test.
          {result.data.split?.kind === "random" && " Rows were held out at random."}
          {result.data.split?.kind === "grouped"
            && ` Whole groups were held out: ${result.data.split.n_test_groups} of ${result.data.split.n_groups}.`}
          {result.data.split?.kind === "time_ordered"
            && " The latest rows were held out, and models were compared by predicting later rows from earlier ones."}
        </p>
        {response.notes && <p>{response.notes}</p>}
        <p>
          <strong>{modelName(result.selected_model)}</strong> was selected. {result.selection_note}
        </p>
        <p className="small muted">
          Seed {result.random_seed} · data SHA-256 {result.data.content_sha256.slice(0, 12)}…
        </p>
      </div>

      {result.warnings.length > 0 && (
        <ul className="notice caution" aria-label="Warnings">
          {result.warnings.map((warning) => <li key={warning}>{warning}</li>)}
        </ul>
      )}

      {result.predictions.length > 0 && (
        <div className="stack">
          <div className="row">
            <h3>Predicted {result.data.output.name}</h3>
            <span className="tag">Prediction, not a measurement</span>
          </div>
          <table aria-label="Predictions">
            <thead>
              <tr>
                <th scope="col">Inputs</th>
                <th scope="col">Predicted ({unit})</th>
                <th scope="col">{percent(metrics.interval_level)} interval</th>
                <th scope="col">Noise std.</th>
                <th scope="col">Mean std.</th>
                <th scope="col">Position</th>
              </tr>
            </thead>
            <tbody>
              {result.predictions.map((point, index) => (
                <tr key={index}>
                  <th scope="row">
                    {Object.entries(point.inputs).map(([name, value]) => `${name} = ${value}`).join(", ")}
                  </th>
                  <td>{numberLabel(point.value)}</td>
                  <td>{numberLabel(point.interval_lower)} to {numberLabel(point.interval_upper)}</td>
                  <td>{std(point, "aleatoric")}</td>
                  <td>{std(point, "epistemic")}</td>
                  <td>
                    <span className={`tag ${RISK[point.extrapolation_risk].tone}`}>
                      {RISK[point.extrapolation_risk].label}
                    </span>
                    {point.domain_notes.map((note) => <p className="small" key={note}>{note}</p>)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="stack">
        <h3>Check on held-out rows</h3>
        <table aria-label="Held-out test metrics">
          <tbody>
            <tr><th scope="row">Rows tested</th><td>{metrics.n}</td></tr>
            <tr><th scope="row">RMSE ({unit})</th><td>{numberLabel(metrics.rmse)}</td></tr>
            <tr><th scope="row">MAE ({unit})</th><td>{numberLabel(metrics.mae)}</td></tr>
            <tr><th scope="row">R²</th><td>{numberLabel(metrics.r2)}</td></tr>
            <tr>
              <th scope="row">Mean-baseline RMSE ({unit})</th>
              <td>{numberLabel(metrics.baseline_rmse)}</td>
            </tr>
            <tr>
              <th scope="row">Rows inside the {percent(metrics.interval_level)} interval</th>
              <td>{percent(metrics.interval_coverage)}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div className="stack">
        <h3>Candidate models</h3>
        <table aria-label="Cross-validated candidates">
          <thead>
            <tr>
              <th scope="col">Model</th>
              <th scope="col">Cross-validated RMSE ({unit})</th>
              <th scope="col">Cross-validated MAE ({unit})</th>
            </tr>
          </thead>
          <tbody>
            {result.candidates.map((candidate) => (
              <tr key={candidate.model}>
                <th scope="row">{modelName(candidate.model)}</th>
                {candidate.evaluated ? (
                  <>
                    <td>{numberLabel(candidate.cv_rmse)}</td>
                    <td>{numberLabel(candidate.cv_mae)}</td>
                  </>
                ) : (
                  <td colSpan={2}>Not evaluated: {candidate.reason_not_evaluated}</td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <details className="stack measure">
        <summary>Validity and limitations</summary>
        <p>{result.validity_domain}</p>
        <ul>
          {result.limitations.map((limitation) => <li key={limitation}>{limitation}</li>)}
        </ul>
      </details>
    </section>
  );
}
