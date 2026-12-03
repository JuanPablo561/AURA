interface ModelFit {
  model: string;
  fitted: boolean;
  reason_not_fitted: string | null;
  parameters: { name: string; value: number; unit: string; std_error: number | null }[];
  aicc: number | null;
  delta_aicc: number | null;
  rmse_log: number | null;
  validity: string;
  warnings: string[];
}

export interface RheologyFitResponse {
  data_is_synthetic: boolean;
  notes: string;
  result: {
    description: { shear_rate_min: number; shear_rate_max: number; behaviour: string };
    fits: ModelFit[];
    best_model: string | null;
    statistically_indistinguishable: string[];
  };
}

const MODEL_NAMES: Record<string, string> = {
  newtonian: "Newtonian",
  power_law: "Power law",
  bingham: "Bingham",
  herschel_bulkley: "Herschel–Bulkley",
  cross: "Cross",
  carreau_yasuda: "Carreau–Yasuda",
};

function modelName(model: string): string {
  return MODEL_NAMES[model] ?? model;
}

function numberLabel(value: number | null): string {
  return value === null ? "Unavailable" : Number(value.toPrecision(4)).toString();
}

export function RheologyResults({ response }: { response: RheologyFitResponse }) {
  const { result } = response;
  const { description } = result;
  const fits = result.fits.toSorted((left, right) => {
    if (left.aicc === null) return right.aicc === null ? 0 : 1;
    if (right.aicc === null) return -1;
    return left.aicc - right.aicc;
  });

  return (
    <section className="stack" aria-labelledby="rheology-results">
      <h2 id="rheology-results">Model comparison</h2>
      <div className="notice stack measure rheology-summary">
        <p>
          <strong>{response.data_is_synthetic ? "Synthetic data" : "Experimental measurements"}</strong>
        </p>
        {response.notes && <p>{response.notes}</p>}
        <p>
          Shear rate {numberLabel(description.shear_rate_min)}–{numberLabel(description.shear_rate_max)} s⁻¹.
          {" "}{description.behaviour}
        </p>
        <p>
          {result.best_model
            ? <><strong>{modelName(result.best_model)}</strong> had the lowest AICc for this dataset.</>
            : "No candidate model could be fitted."}
        </p>
        {result.statistically_indistinguishable.length > 0 && (
          <p>
            Models within 2 AICc units of the leading fit include {result.statistically_indistinguishable.map(modelName).join(", ")}.
          </p>
        )}
        {result.best_model && (
          <p className="small">
            Use this comparison within the measured shear-rate range. Standard errors quantify local,
            linearised parameter uncertainty.
          </p>
        )}
      </div>
      <ul className="list rheology-fits">
        {fits.map((fit) => (
          <li className="stack" key={fit.model}>
            <div className="row">
              <h3>{modelName(fit.model)}</h3>
              {fit.fitted && <span className="tag">ΔAICc {numberLabel(fit.delta_aicc)}</span>}
              {!fit.fitted && <span className="tag caution">Fit unavailable</span>}
            </div>
            {fit.fitted ? (
              <details className="stack">
                <summary>{modelName(fit.model)} fit details</summary>
                <p className="small muted">AICc {numberLabel(fit.aicc)} · log-viscosity RMSE {numberLabel(fit.rmse_log)}</p>
                <table aria-label={`${modelName(fit.model)} fitted parameters`}>
                  <thead>
                    <tr>
                      <th scope="col">Parameter</th>
                      <th scope="col">Value</th>
                      <th scope="col">Unit</th>
                      <th scope="col">Std. error</th>
                    </tr>
                  </thead>
                  <tbody>
                    {fit.parameters.map((parameter) => (
                      <tr key={parameter.name}>
                        <th scope="row">{parameter.name}</th>
                        <td>{numberLabel(parameter.value)}</td>
                        <td>{parameter.unit}</td>
                        <td>{numberLabel(parameter.std_error)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <p>{fit.validity}</p>
              </details>
            ) : (
              <p>{fit.reason_not_fitted}</p>
            )}
            {fit.warnings.length > 0 && (
              <ul className="notice caution rheology-warnings">
                {fit.warnings.map((warning) => <li key={warning}>{warning}</li>)}
              </ul>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
