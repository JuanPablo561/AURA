"use client";

import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";

import { type ApiError, api } from "@/lib/api";
import { fullTextLabel, plainDetail, progressLabel } from "@/lib/format";
import type { CandidateList, FlowDocument, FlowReport, FlowTask } from "@/lib/types";

import { DocumentRecord, Excerpt, Failure } from "./records";

const SOURCE_NAMES: Record<string, string> = {
  crossref: "Crossref",
  europe_pmc: "Europe PMC",
  pubmed: "PubMed",
};
const MAX_CHOSEN = 10;
const POLL_MS = 1500;

function fullTextTone(document: FlowDocument): string {
  if (document.fragments_stored > 0) return "done";
  return document.full_text === "source_unavailable" || document.full_text === "failed"
    ? "caution"
    : "";
}

function foundBy(hits: { source: string; rank: number }[]): string {
  return hits.map((hit) => `${SOURCE_NAMES[hit.source] ?? hit.source} (result ${hit.rank})`).join(" and ");
}

function Sources({ sources }: { sources: FlowReport["sources"] }) {
  return (
    <>
      {sources.map((source) => (
        <span
          key={source.source}
          className={`tag${source.status === "ok" ? "" : " caution"}`}
          title={source.detail || undefined}
        >
          {SOURCE_NAMES[source.source] ?? source.source}:{" "}
          {source.status === "ok"
            ? `${source.returned} result${source.returned === 1 ? "" : "s"}`
            : "could not be consulted"}
        </span>
      ))}
    </>
  );
}

/** Three steps: ask the sources, choose which works to keep, then collect them in the
 *  background while showing what the server is doing. */
export function FlowPanel({ projectId }: { projectId: string }) {
  const base = `/projects/${projectId}/literature-flow`;
  const taskKey = `sis.literatureTask.${projectId}`;
  const [question, setQuestion] = useState("");
  const [listing, setListing] = useState<CandidateList | null>(null);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [task, setTask] = useState<FlowTask | null>(null);
  const [report, setReport] = useState<FlowReport | null>(null);
  const [error, setError] = useState<ApiError | { message: string } | null>(null);
  const [searching, setSearching] = useState(false);
  const [restoring, setRestoring] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [cancelMessage, setCancelMessage] = useState<string | null>(null);
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const showTask = useCallback((next: FlowTask) => {
    setError(null);
    if (next.status === "queued" || next.status === "running") {
      setTask(next);
      return;
    }
    setTask(null);
    if (next.status === "succeeded" && next.report) {
      setReport(next.report);
      setListing(null);
    } else if (next.status === "cancelled") {
      setCancelMessage(next.error ?? "Collection cancelled.");
    } else {
      setError({
        message: next.error
          ? `The collection did not finish. ${next.error}`
          : `The collection did not finish (${next.status}).`,
      });
    }
  }, []);

  const showTaskError = useCallback((caught: ApiError) => {
    if (caught.status === 404) {
      window.sessionStorage.removeItem(taskKey);
      setTask(null);
    }
    setError(caught);
  }, [taskKey]);

  useEffect(() => {
    const remembered = window.sessionStorage.getItem(taskKey);
    if (!remembered) return;
    let watching = true;
    setRestoring(true);
    api.get<FlowTask>(`${base}/tasks/${remembered}`).then((next) => {
      if (watching) showTask(next);
    }).catch((caught: ApiError) => {
      if (watching) showTaskError(caught);
    }).finally(() => {
      if (watching) setRestoring(false);
    });
    return () => { watching = false; };
  }, [base, showTask, showTaskError, taskKey]);

  const taskId = task?.id;
  useEffect(() => {
    if (!taskId || cancelling) return;
    let watching = true;
    async function poll() {
      try {
        const next = await api.get<FlowTask>(`${base}/tasks/${taskId}`);
        if (!watching) return;
        showTask(next);
        if (next.status !== "queued" && next.status !== "running") return;
      } catch (caught) {
        if (!watching) return;
        showTaskError(caught as ApiError);
        if ((caught as ApiError).status === 404) return;
      }
      timer = window.setTimeout(poll, POLL_MS);
    }
    let timer = window.setTimeout(poll, POLL_MS);
    return () => {
      watching = false;
      window.clearTimeout(timer);
    };
  }, [base, cancelling, showTask, showTaskError, taskId]);

  async function find(event: FormEvent) {
    event.preventDefault();
    setSearching(true);
    setError(null);
    setReport(null);
    setListing(null);
    setCancelMessage(null);
    window.sessionStorage.removeItem(taskKey);
    try {
      const found = await api.post<CandidateList>(`${base}/candidates`, { question });
      setListing(found);
      // Nothing is pre-selected: choosing is the researcher's call.
      setChosen(new Set());
    } catch (caught) {
      setError(caught as ApiError);
    } finally {
      setSearching(false);
    }
  }

  function toggle(key: string) {
    setChosen((current) => {
      const next = new Set(current);
      if (next.has(key)) next.delete(key);
      else if (next.size < MAX_CHOSEN) next.add(key);
      return next;
    });
  }

  async function collect() {
    if (!listing) return;
    setError(null);
    setCancelMessage(null);
    setSubmitting(true);
    try {
      const started = await api.post<FlowTask>(`${base}/tasks`, {
        question: listing.question,
        selected_keys: [...chosen],
      });
      window.sessionStorage.setItem(taskKey, started.id);
      if (alive.current) showTask(started);
    } catch (caught) {
      if (alive.current) setError(caught as ApiError);
    } finally {
      if (alive.current) setSubmitting(false);
    }
  }

  async function cancel() {
    if (!task) return;
    setCancelling(true);
    setError(null);
    try {
      const stopped = await api.post<FlowTask>(`${base}/tasks/${task.id}/cancel`);
      if (alive.current) showTask(stopped);
    } catch (caught) {
      if (alive.current) showTaskError(caught as ApiError);
    } finally {
      if (alive.current) setCancelling(false);
    }
  }

  const running = restoring || submitting || task !== null;

  return (
    <div className="stack-lg">
      <form onSubmit={find} className="stack measure">
        <h2>Collect literature for a question</h2>
        <p>
          Searches Crossref, Europe PMC and PubMed and lists what they return. You choose which
          works to keep; their open-access text is then ingested and the passages sharing words with
          your question are shown. It collects text; it does not answer the question or judge the
          works.
        </p>
        <div>
          <label htmlFor="question">Question or topic</label>
          <textarea
            id="question"
            minLength={3}
            maxLength={300}
            placeholder="gelatin methacryloyl bioink rheology and printability"
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            required
          />
        </div>
        <button className="button" disabled={searching || running}>
          {searching ? "Asking the sources…" : "Find candidate works"}
        </button>
      </form>

      {error && <Failure error={error} />}
      {restoring && <p className="notice" role="status">Checking the previous collection…</p>}
      {cancelMessage && <p className="notice" role="status">{cancelMessage}</p>}
      {task && (
        <div className="notice stack">
          <p role="status">
            {task.cancel_requested
              ? "Stopping after the current operation…"
              : progressLabel(task.stage, task.done, task.total)}
          </p>
          <p className="small muted">{task.durability}</p>
          <button
            type="button"
            className="button quiet"
            disabled={cancelling || task.cancel_requested}
            onClick={cancel}
          >
            {cancelling ? "Requesting cancellation…" : "Cancel collection"}
          </button>
        </div>
      )}

      {listing && !report && (
        <div className="stack">
          <h3>Choose the works to keep</h3>
          <p className="row small">
            <Sources sources={listing.sources} />
          </p>
          <p className="measure muted">
            These are each source's top results in the source's own order. The order is not a
            judgement of relevance or quality.
            {!running && !cancelMessage && !error && " Nothing has been saved yet."}
          </p>
          {listing.candidates.length === 0 ? (
            <p className="notice caution">
              The sources returned nothing for this wording. That is not evidence that no literature
              exists: try other terms.
            </p>
          ) : (
            <ul className="list">
              {listing.candidates.map((candidate) => (
                <li key={candidate.key}>
                  <div className="choice">
                    <input
                      type="checkbox"
                      checked={chosen.has(candidate.key)}
                      disabled={running || (!chosen.has(candidate.key) && chosen.size >= MAX_CHOSEN)}
                      onChange={() => toggle(candidate.key)}
                      aria-label={`Keep: ${candidate.document.title}`}
                    />
                    <div className="stack">
                      <DocumentRecord document={candidate.document} />
                      <p className="small muted">
                        Found by {foundBy(candidate.found_by)}
                        {candidate.in_library ? ". Already in this library." : ""}
                      </p>
                      {candidate.warnings.map((warning) => (
                        <p
                          key={warning}
                          className={`notice ${warning.startsWith("RETRACTED") ? "stop" : "caution"} small`}
                        >
                          {warning}
                        </p>
                      ))}
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          )}
          <div className="row">
            <button
              type="button"
              className="button"
              disabled={running || chosen.size === 0}
              onClick={collect}
            >
              {running ? "Collecting…" : `Save and collect ${chosen.size} chosen`}
            </button>
            <span className="small muted">Up to {MAX_CHOSEN} works at a time.</span>
          </div>
        </div>
      )}

      {report && (
        <div className="stack-lg">
          <div className="stack">
            <p
              className={`notice${report.complete && report.evidence_found ? "" : " caution"}`}
              role="status"
            >
              {report.message}
            </p>
            {report.selection_not_found.length > 0 && (
              <p className="notice caution">
                {report.selection_not_found.length} chosen work(s) were no longer among the sources'
                results and were not saved: {report.selection_not_found.join(", ")}.
              </p>
            )}
            <p className="row small">
              <Sources sources={report.sources} />
              <span className="muted">{report.documents_selected} saved.</span>
            </p>
          </div>

          <ul className="list">
            {report.documents.map((item) => (
              <li key={item.document.id} className="stack">
                <DocumentRecord document={item.document} />
                <p className="row small">
                  <span className={`tag ${fullTextTone(item)}`}>{fullTextLabel(item.full_text)}</span>
                  {item.found_by.length > 0 && (
                    <span className="muted">
                      Found by {foundBy(item.found_by)}
                      {item.newly_added ? "" : "; already in this library"}
                    </span>
                  )}
                </p>
                {item.full_text_detail && item.full_text !== "ingested" && (
                  <p className="small muted measure">{plainDetail(item.full_text_detail)}</p>
                )}
                {item.warnings.map((warning) => (
                  <p
                    key={warning}
                    className={`notice ${warning.startsWith("RETRACTED") ? "stop" : "caution"} small`}
                  >
                    {warning}
                  </p>
                ))}
                {item.hits.length > 0 ? (
                  <div>
                    {item.hits.map((hit) => (
                      <Excerpt key={hit.fragment.id} fragment={hit.fragment} rank={hit.rank} score={hit.score} />
                    ))}
                  </div>
                ) : (
                  item.fragments_stored > 0 && (
                    <p className="small muted">
                      {item.fragments_stored} passages stored; none among the top matches for this
                      question.
                    </p>
                  )
                )}
              </li>
            ))}
          </ul>

          <details className="measure">
            <summary>What this result does not tell you</summary>
            <ul>
              {report.limitations.map((limitation) => (
                <li key={limitation}>{limitation}</li>
              ))}
            </ul>
          </details>
        </div>
      )}
    </div>
  );
}
