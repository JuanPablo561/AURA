"use client";

import { type FormEvent, useId, useState } from "react";

import { Pager } from "@/components/Pager";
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
  next_version: number;
  is_owner: boolean;
  n_training_rows: number;
  n_new_observations: number;
  min_new_observations: number;
  pending_update: ModelUpdate | null;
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
  calibration_history: {
    id: string; kind: "apply" | "withdraw"; model_version: number; factor: number;
    decided_by: string; created_at: string; reason: string;
  }[];
}

const VERDICT = {
  improvement_supported: { label: "Improvement supported on these points", tone: "" },
  no_clear_difference: { label: "No clear difference", tone: "caution" },
  candidate_worse: { label: "Worse: cannot be approved", tone: "caution" },
};
const MIN_REASON = 10;
export const HISTORY_PER_PAGE = 10;

function num(value: number): string {
  return Number(value.toPrecision(4)).toString();
}

function failure(caught: unknown): { message: string } {
  return caught instanceof Error ? caught : { message: "The request failed." };
}

function Candidate({ update, isOwner, nextVersion, busy, onDecide }: {
  update: ModelUpdate; isOwner: boolean; nextVersion: number; busy: boolean;
  onDecide: (approve: boolean, reason: string) => void;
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
            <th scope="col">Error on {c.retained_n} retained training rows (RMSE, {c.unit})</th>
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
        The new measurements are scored on held-out folds. The retained rows are scored
        after fitting to them to check for loss of fit to previously accepted data.
      </p>
      {isOwner ? (
        <form className="stack" onSubmit={(event: FormEvent) => event.preventDefault()}>
          <div>
            <label htmlFor={field}>Reason for your decision</label>
            <p className="small muted" id={`${field}-help`}>
              At least {MIN_REASON} characters. It is kept with the decision.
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
      ) : <p className="small muted">The project owner reviews and decides on this candidate.</p>}
    </div>
  );
}

function Rollback({ activeVersion, nextVersion, busy, onRollback }: {
  activeVersion: number; nextVersion: number; busy: boolean;
  onRollback: (version: number, reason: string) => void;
}) {
  const [target, setTarget] = useState("");
  const [reason, setReason] = useState("");
  const field = useId();
  const version = Number(target);
  const latestVersion = nextVersion - 1;
  if (latestVersion === 1) return null;
  const ready = Number.isInteger(version) && version >= 1 && version <= latestVersion
    && version !== activeVersion && reason.trim().length >= MIN_REASON && !busy;
  return (
    <form className="stack" onSubmit={(event: FormEvent) => {
      event.preventDefault();
      if (ready) onRollback(version, reason.trim());
    }}>
      <h4>Switch to another version</h4>
      <p className="small muted">
        Nothing is deleted: the history keeps every step, and stored predictions stay as
        they were made.
      </p>
      <div className="row">
        <div>
          <label htmlFor={`${field}-version`}>Version</label>
          <p className="small muted" id={`${field}-help`}>
            Enter a version from 1 to {latestVersion}. Version {activeVersion} is already active.
          </p>
          <input id={`${field}-version`} type="number" min={1} max={latestVersion} step={1}
            aria-describedby={`${field}-help`} value={target} disabled={busy} required
            onChange={(event) => setTarget(event.target.value)} />
        </div>
        <div>
          <label htmlFor={`${field}-reason`}>Reason for switching</label>
          <input id={`${field}-reason`} type="text" value={reason} maxLength={1000}
            disabled={busy} onChange={(event) => setReason(event.target.value)} />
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
  const field = useId();
  const { factor, assessed } = monitoring.calibration;
  const applied = monitoring.applied_factor;
  const canApply = assessed && factor !== null && factor !== applied;
  if (!canApply && applied === 1) return null;
  const ready = reason.trim().length >= MIN_REASON && !busy;
  return (
    <form className="stack" onSubmit={(event: FormEvent) => event.preventDefault()}>
      <div>
        <label htmlFor={field}>Reason for changing the interval factor</label>
        <p className="small muted" id={`${field}-help`}>
          At least {MIN_REASON} characters. Only the project owner can change it. It affects
          the intervals of new predictions only, and assumes future errors resemble past ones.
        </p>
        <input id={field} type="text" aria-describedby={`${field}-help`} value={reason}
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
  const [updatesOffset, setUpdatesOffset] = useState(0);
  const [historyOffset, setHistoryOffset] = useState(0);
  const [calibrationOffset, setCalibrationOffset] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ message: string } | null>(null);
  const base = `/projects/${projectId}/datasets/${datasetId}`;

  async function loadModel(updatesAt: number, historyAt: number) {
    setState(await api.get<ModelState>(`${base}/model`, {
      updates_limit: HISTORY_PER_PAGE + 1, updates_offset: updatesAt,
      history_limit: HISTORY_PER_PAGE + 1, history_offset: historyAt,
    }));
    setUpdatesOffset(updatesAt);
    setHistoryOffset(historyAt);
  }

  async function loadMonitoring(at: number) {
    setMonitoring(await api.get<Monitoring>(`${base}/monitoring`, {
      limit: HISTORY_PER_PAGE + 1, offset: at,
    }));
    setCalibrationOffset(at);
  }

  function load() {
    return Promise.all([loadModel(updatesOffset, historyOffset), loadMonitoring(calibrationOffset)]);
  }

  async function act(request: () => Promise<unknown>, mutatesModel = false) {
    setBusy(true);
    setError(null);
    try {
      await request();
      if (mutatesModel) await load();
    } catch (caught) {
      setError(failure(caught));
    } finally {
      setBusy(false);
    }
  }

  const candidate = state?.pending_update;
  const missing = state ? state.min_new_observations - state.n_new_observations : 0;
  const updates = state?.updates.slice(0, HISTORY_PER_PAGE) ?? [];
  const history = state?.history.slice(0, HISTORY_PER_PAGE) ?? [];
  const calibrations = monitoring?.calibration_history.slice(0, HISTORY_PER_PAGE) ?? [];

  return (
    <details className="stack measure" aria-busy={busy} onToggle={(event) => {
      if (event.target === event.currentTarget && event.currentTarget.open && !busy) void act(load);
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
              {monitoring.applied_factor !== 1 && (
                <p>
                  <strong>New predictions carry intervals {num(monitoring.applied_factor)} times the model’s own.</strong>
                </p>
              )}
              {state.is_owner && (
                <IntervalFactor key={monitoring.applied_factor} monitoring={monitoring} busy={busy}
                  onApply={(factor, reason) => act(() => api.post(
                    `${base}/interval-calibration`, { expected_factor: factor, reason },
                  ), true)}
                  onWithdraw={(reason) => act(() => api.post(
                    `${base}/interval-calibration/withdraw`, { reason },
                  ), true)} />
              )}
              {calibrations.length > 0 && (
                <div className="stack">
                  <h4>Interval calibration history</h4>
                  <Pager label="Pages of interval calibrations" noun="Calibrations" order="oldest first"
                    offset={calibrationOffset} shown={calibrations.length} size={HISTORY_PER_PAGE}
                    hasNext={monitoring.calibration_history.length > HISTORY_PER_PAGE} busy={busy}
                    onMove={(at) => act(() => loadMonitoring(at))} />
                  <ol className="small" start={calibrationOffset + 1}>
                    {calibrations.map((entry) => (
                      <li key={entry.id}>
                        {entry.kind === "apply" ? `Applied factor ${num(entry.factor)}` : "Withdrew factor"}
                        {" "}for version {entry.model_version} by {entry.decided_by},
                        {" "}{new Date(entry.created_at).toLocaleString()}. {entry.reason}
                      </li>
                    ))}
                  </ol>
                </div>
              )}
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
                  onClick={() => act(() => api.post(`${base}/model-updates`, {}), true)}>
                  Evaluate an update
                </button>
              </div>
            </div>
          )}
          {candidate && (
            <Candidate key={candidate.id} update={candidate} busy={busy} isOwner={state.is_owner}
              nextVersion={state.next_version}
              onDecide={(approve, reason) => act(() => api.post(
                `/projects/${projectId}/model-updates/${candidate.id}/decision`, { approve, reason },
              ), true)} />
          )}
          {updates.length > 0 && (
            <div className="stack">
              <h4>Model update history</h4>
              <Pager label="Pages of model updates" noun="Updates" order="oldest first"
                offset={updatesOffset} shown={updates.length} size={HISTORY_PER_PAGE}
                hasNext={state.updates.length > HISTORY_PER_PAGE} busy={busy}
                onMove={(at) => act(() => loadModel(at, historyOffset))} />
              <ol className="small" start={updatesOffset + 1}>
                {updates.map((update) => (
                  <li key={update.id}>
                    {update.status === "candidate" ? (
                      <>Awaiting decision for the update proposed by {update.proposed_by}.</>
                    ) : (
                      <>
                        {update.status === "approved" ? `Approved as version ${update.model_version}` : "Rejected"}
                        {" "}by {update.decided_by}. {update.decision_reason}
                        <p className="muted">{update.comparison.message}</p>
                      </>
                    )}
                  </li>
                ))}
              </ol>
            </div>
          )}
          {history.length > 0 && (
            <div className="stack">
              <h4>Version history</h4>
              <Pager label="Pages of model versions" noun="Version changes" order="oldest first"
                offset={historyOffset} shown={history.length} size={HISTORY_PER_PAGE}
                hasNext={state.history.length > HISTORY_PER_PAGE} busy={busy}
                onMove={(at) => act(() => loadModel(updatesOffset, at))} />
              <ol className="small" start={historyOffset + 1}>
                {history.map((step) => (
                  <li key={step.id}>
                    {step.kind === "approval" ? "Approved" : "Switched to"} version
                    {" "}{step.model_version} by {step.activated_by},
                    {" "}{new Date(step.created_at).toLocaleString()}: {step.reason}
                  </li>
                ))}
              </ol>
            </div>
          )}
          {state.is_owner && (
            <Rollback key={state.active_version} activeVersion={state.active_version}
              nextVersion={state.next_version} busy={busy}
              onRollback={(version, reason) => act(() => api.post(
                `${base}/model-rollback`, { to_version: version, reason },
              ), true)} />
          )}
        </>
      )}
      {error && <Failure error={error} />}
    </details>
  );
}
