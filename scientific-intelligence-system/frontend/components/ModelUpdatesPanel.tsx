"use client";

import { type FormEvent, useCallback, useState } from "react";

import { Failure } from "@/components/records";
import { api } from "@/lib/api";

export interface UpdateComparison {
  n_held_out: number;
  unit: string;
  current_rmse: number;
  candidate_rmse: number;
  current_mae: number;
  candidate_mae: number;
  interval_level: number;
  current_interval_coverage: number;
  candidate_interval_coverage: number;
  retained_n: number;
  retained_rmse_current: number;
  retained_rmse_candidate: number;
  verdict: "improvement_supported" | "no_clear_difference" | "candidate_worse";
  message: string;
}

export interface ModelUpdate {
  id: string;
  status: "candidate" | "approved" | "rejected";
  base_version: number;
  new_result_ids: string[];
  n_rows_before: number;
  n_rows_after: number;
  comparison: UpdateComparison;
  proposed_by: string;
  model_version: number | null;
  decided_by: string | null;
  decision_reason: string | null;
}

export interface ModelState {
  active_version: number;
  n_training_rows: number;
  n_new_observations: number;
  min_new_observations: number;
  updates: ModelUpdate[];
  history: {
    id: string; model_version: number; kind: "approval" | "rollback"; activated_by: string;
    reason: string; created_at: string;
  }[];
}

export interface Monitoring {
  drift: { n: number; assessed: boolean; drift_suspected: boolean; message: string };
  calibration: {
    assessed: boolean; factor: number | null; observed_coverage: number | null;
    interval_level: number | null; message: string;
  };
  applied_factor: number;
}

const VERDICT = {
  improvement_supported: { label: "Improvement supported on these points", tone: "" },
  no_clear_difference: { label: "No clear difference", tone: "caution" },
  candidate_worse: { label: "Worse: cannot be approved", tone: "caution" },
};
const MIN_REASON = 10;

function num(value: number): string {
  return Number(value.toPrecision(4)).toString();
}

function failure(caught: unknown): { message: string } {
  return caught instanceof Error ? caught : { message: "The request failed." };
}

function Candidate({ update, nextVersion, busy, onDecide }: {
  update: ModelUpdate; nextVersion: number; busy: boolean; onDecide: (approve: boolean, reason: string) => void;
}) {
  const [reason, setReason] = useState("");
  const c = update.comparison;
  const worse = c.verdict === "candidate_worse";
  const ready = reason.trim().length >= MIN_REASON && !busy;
  const field = `reason-${update.id}`;
  return (
    <div className="stack">
      <div className="row">
        <h4>Candidate update, proposed by {update.proposed_by}</h4>
        <span className={`tag ${VERDICT[c.verdict].tone}`}>{VERDICT[c.verdict].label}</span>
      </div>
      <p className="small muted">
        Adds {update.new_result_ids.length} measurement(s): {update.n_rows_before} →
        {" "}{update.n_rows_after} rows. It has no effect until it is approved.
      </p>
      <table aria-label="Current model against the candidate">
        <thead>
          <tr>
            <th scope="col">Model</th>
            <th scope="col">Error on {c.n_held_out} new measurements (RMSE, {c.unit})</th>
            <th scope="col">Mean absolute error</th>
            <th scope="col">Inside {Math.round(c.interval_level * 100)}% interval</th>
            <th scope="col">Misfit on the {c.retained_n} rows it already had</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <th scope="row">Current (version {update.base_version})</th>
            <td>{num(c.current_rmse)}</td>
            <td>{num(c.current_mae)}</td>
            <td>{Math.round(c.current_interval_coverage * 100)}%</td>
            <td>{num(c.retained_rmse_current)}</td>
          </tr>
          <tr>
            <th scope="row">Candidate</th>
            <td>{num(c.candidate_rmse)}</td>
            <td>{num(c.candidate_mae)}</td>
            <td>{Math.round(c.candidate_interval_coverage * 100)}%</td>
            <td>{num(c.retained_rmse_candidate)}</td>
          </tr>
        </tbody>
      </table>
      <p className={`notice ${worse ? "stop" : ""}`}>{c.message}</p>
      <p className="small muted">
        Each model is scored on measurements it was not fitted to. The measurements were
        taken where someone chose to predict, so this describes those points only.
      </p>
      <form className="stack" onSubmit={(event: FormEvent) => event.preventDefault()}>
        <div>
          <label htmlFor={field}>Reason for your decision</label>
          <p className="small muted" id={`${field}-help`}>
            At least {MIN_REASON} characters. It is kept with the decision. Only the project
            owner can decide.
          </p>
          <textarea id={field} aria-describedby={`${field}-help`} value={reason} rows={2}
            maxLength={1000} disabled={busy} onChange={(event) => setReason(event.target.value)} />
        </div>
        <div className="row">
          <button className="button" type="button" disabled={!ready || worse}
            onClick={() => onDecide(true, reason.trim())}>
            Approve as version {nextVersion}
          </button>
          <button className="button quiet" type="button" disabled={!ready}
            onClick={() => onDecide(false, reason.trim())}>
            Reject
          </button>
        </div>
      </form>
    </div>
  );
}

function Rollback({ state, busy, onRollback }: {
  state: ModelState; busy: boolean; onRollback: (version: number, reason: string) => void;
}) {
  const versions = [1, ...state.updates.flatMap((u) => (u.model_version ? [u.model_version] : []))]
    .filter((version) => version !== state.active_version);
  const [target, setTarget] = useState("");
  const [reason, setReason] = useState("");
  if (versions.length === 0) return null;
  const ready = target !== "" && reason.trim().length >= MIN_REASON && !busy;
  return (
    <form className="stack" onSubmit={(event: FormEvent) => {
      event.preventDefault();
      if (ready) onRollback(Number(target), reason.trim());
    }}>
      <h4>Switch to another version</h4>
      <p className="small muted">
        Nothing is deleted: the history keeps every step, and stored predictions stay as
        they were made.
      </p>
      <div className="row">
        <div>
          <label htmlFor="rollback-version">Version</label>
          <select id="rollback-version" value={target} disabled={busy}
            onChange={(event) => setTarget(event.target.value)}>
            <option value="">Choose a version</option>
            {versions.map((version) => (
              <option key={version} value={version}>
                Version {version}{version === 1 ? " (the dataset alone)" : ""}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor="rollback-reason">Reason for switching</label>
          <input id="rollback-reason" type="text" value={reason} maxLength={1000} disabled={busy}
            onChange={(event) => setReason(event.target.value)} />
        </div>
        <button className="button quiet" type="submit" disabled={!ready}>
          Make this version active
        </button>
      </div>
    </form>
  );
}

function IntervalFactor({ monitoring, busy, onApply, onWithdraw }: {
  monitoring: Monitoring; busy: boolean;
  onApply: (factor: number, reason: string) => void; onWithdraw: (reason: string) => void;
}) {
  const [reason, setReason] = useState("");
  const { factor, assessed } = monitoring.calibration;
  const applied = monitoring.applied_factor;
  const canApply = assessed && factor !== null && factor !== applied;
  if (!canApply && applied === 1) return null;
  const ready = reason.trim().length >= MIN_REASON && !busy;
  return (
    <form className="stack" onSubmit={(event: FormEvent) => event.preventDefault()}>
      {applied !== 1 && (
        <p>
          <strong>New predictions carry intervals {num(applied)} times the model’s own.</strong>
          {" "}Stored predictions were not changed.
        </p>
      )}
      <div>
        <label htmlFor="factor-reason">Reason for changing the interval factor</label>
        <p className="small muted" id="factor-reason-help">
          At least {MIN_REASON} characters. Only the project owner can change it. It affects
          the intervals of new predictions only, and assumes future errors resemble past ones.
        </p>
        <input id="factor-reason" type="text" aria-describedby="factor-reason-help" value={reason}
          maxLength={1000} disabled={busy} onChange={(event) => setReason(event.target.value)} />
      </div>
      <div className="row">
        {canApply && factor !== null && (
          <button className="button" type="button" disabled={!ready}
            onClick={() => onApply(factor, reason.trim())}>
            Use intervals {num(factor)} times as wide for new predictions
          </button>
        )}
        {applied !== 1 && (
          <button className="button quiet" type="button" disabled={!ready}
            onClick={() => onWithdraw(reason.trim())}>
            Go back to the model’s own intervals
          </button>
        )}
      </div>
    </form>
  );
}

/** Which data a dataset's model is fitted to, and the controlled way to change it. */
export function ModelUpdatesPanel({ projectId, datasetId }: {
  projectId: string; datasetId: string;
}) {
  const [state, setState] = useState<ModelState | null>(null);
  const [monitoring, setMonitoring] = useState<Monitoring | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ message: string } | null>(null);
  const base = `/projects/${projectId}/datasets/${datasetId}`;

  const load = useCallback(
    () => Promise.all([
      api.get<ModelState>(`${base}/model`), api.get<Monitoring>(`${base}/monitoring`),
    ]).then(([nextState, nextMonitoring]) => {
      setState(nextState);
      setMonitoring(nextMonitoring);
    }, (caught) => setError(failure(caught))),
    [base],
  );

  async function act(request: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await request();
    } catch (caught) {
      setError(failure(caught));
    } finally {
      await load();
      setBusy(false);
    }
  }

  const candidate = state?.updates.find((update) => update.status === "candidate");
  const missing = state ? state.min_new_observations - state.n_new_observations : 0;

  return (
    <details className="stack measure" onToggle={(event) => {
      if ((event.target as HTMLDetailsElement).open) void load();
    }}>
      <summary className="linkish">Model data version</summary>
      {!state && !error && <p className="muted">Loading…</p>}
      {state && (
        <>
          <p>
            <strong>Version {state.active_version} is active</strong>: predictions are fitted to
            {" "}{state.n_training_rows} rows
            {state.active_version === 1 ? " (the dataset alone)." : " (the dataset plus approved measurements)."}
          </p>
          {monitoring && (
            <div className="stack">
              <h4>How version {state.active_version} is holding up</h4>
              <p className={`notice ${monitoring.drift.drift_suspected ? "caution" : ""}`}>
                <strong>Drift over time.</strong> {monitoring.drift.message}
              </p>
              <p className="notice">
                <strong>Interval width.</strong> {monitoring.calibration.message}
                {monitoring.calibration.observed_coverage !== null
                  && monitoring.calibration.interval_level !== null && (
                  <> So far {Math.round(monitoring.calibration.observed_coverage * 100)}% of
                    measurements fell inside their
                    {" "}{Math.round(monitoring.calibration.interval_level * 100)}% interval.</>
                )}
              </p>
              <IntervalFactor key={monitoring.applied_factor} monitoring={monitoring} busy={busy}
                onApply={(factor, reason) => act(() => api.post(
                  `${base}/interval-calibration`, { expected_factor: factor, reason },
                ))}
                onWithdraw={(reason) => act(() => api.post(
                  `${base}/interval-calibration/withdraw`, { reason },
                ))} />
            </div>
          )}
          {!candidate && (
            <div className="stack">
              <p className="small muted">
                {state.n_new_observations} usable measurement(s) are not in this version yet.
                {missing > 0
                  ? ` ${missing} more needed before an update can be evaluated.`
                  : " An update can be evaluated; evaluating changes nothing."}
              </p>
              <div>
                <button className="button" type="button" disabled={busy || missing > 0}
                  onClick={() => act(() => api.post(`${base}/model-updates`, {}))}>
                  {busy ? "Evaluating…" : "Evaluate an update"}
                </button>
              </div>
            </div>
          )}
          {candidate && (
            <Candidate key={candidate.id} update={candidate} busy={busy}
              nextVersion={Math.max(1, ...state.updates.map((u) => u.model_version ?? 1)) + 1}
              onDecide={(approve, reason) => act(() => api.post(
                `/projects/${projectId}/model-updates/${candidate.id}/decision`, { approve, reason },
              ))} />
          )}
          {state.history.length > 0 && (
            <div className="stack">
              <h4>Version history</h4>
              <ol className="small">
                {state.history.map((step) => (
                  <li key={step.id}>
                    {step.kind === "approval" ? "Approved" : "Switched to"} version
                    {" "}{step.model_version} by {step.activated_by},
                    {" "}{new Date(step.created_at).toLocaleString()}: {step.reason}
                  </li>
                ))}
              </ol>
            </div>
          )}
          <Rollback key={state.active_version} state={state} busy={busy}
            onRollback={(version, reason) => act(() => api.post(
              `${base}/model-rollback`, { to_version: version, reason },
            ))} />
        </>
      )}
      {error && <Failure error={error} />}
    </details>
  );
}
