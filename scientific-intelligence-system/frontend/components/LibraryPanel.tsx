"use client";

import { type FormEvent, useCallback, useEffect, useState } from "react";

import { type ApiError, api } from "@/lib/api";
import { detectIdentifier, quoted } from "@/lib/format";
import type { FragmentPage, IngestionReport, LibraryEntry } from "@/lib/types";

import { DocumentRecord, Excerpt, Failure } from "./records";

const PAGE = 50;

export function LibraryPanel({ projectId }: { projectId: string }) {
  const base = `/projects/${projectId}/documents`;
  const [entries, setEntries] = useState<LibraryEntry[] | null>(null);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [error, setError] = useState<ApiError | { message: string } | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [identifier, setIdentifier] = useState("");
  const [busy, setBusy] = useState<string | null>(null); // "add" or a document id
  const [open, setOpen] = useState<FragmentPage | null>(null);

  const load = useCallback(async () => {
    try {
      const library = await api.get<LibraryEntry[]>(base);
      setEntries(library);
      const totals = await Promise.all(
        library.map((entry) =>
          api
            .get<FragmentPage>(`${base}/${entry.document.id}/fragments`, { limit: 1 })
            .then((page) => [entry.document.id, page.total] as const),
        ),
      );
      setCounts(Object.fromEntries(totals));
    } catch (caught) {
      setError(caught as ApiError);
    }
  }, [base]);

  useEffect(() => {
    void load();
  }, [load]);

  async function run(key: string, action: () => Promise<string | null>) {
    setBusy(key);
    setError(null);
    setNotice(null);
    try {
      setNotice(await action());
      await load();
    } catch (caught) {
      setError(caught as ApiError);
    } finally {
      setBusy(null);
    }
  }

  function add(event: FormEvent) {
    event.preventDefault();
    const detected = detectIdentifier(identifier);
    if (!detected) {
      setError({
        message:
          "That is not a DOI (10.xxxx/…), a PMID (digits) or a PMCID (PMC followed by digits).",
      });
      return;
    }
    void run("add", async () => {
      const before = entries?.length ?? 0;
      const entry = await api.post<LibraryEntry>(base, detected);
      setIdentifier("");
      const library = await api.get<LibraryEntry[]>(base);
      return library.length > before
        ? `Saved ${quoted(entry.document.title)}.`
        : `${quoted(entry.document.title)} was already in this library; its record was refreshed.`;
    });
  }

  const ingest = (entry: LibraryEntry) =>
    run(entry.document.id, async () => {
      const report = await api.post<IngestionReport>(`${base}/${entry.document.id}/fulltext`);
      const flagged = report.flagged_fragments
        ? ` ${report.flagged_fragments} flagged by safety screening.`
        : "";
      return `Ingested ${report.fragments} passages from ${report.pmcid} (licence ${report.licence}).${flagged}`;
    });

  const remove = (entry: LibraryEntry) =>
    run(entry.document.id, async () => {
      await api.delete(`${base}/${entry.document.id}`);
      if (open?.document_id === entry.document.id) setOpen(null);
      return `Removed ${quoted(entry.document.title)} from this library.`;
    });

  async function read(documentId: string) {
    if (open?.document_id === documentId) {
      setOpen(null);
      return;
    }
    try {
      setOpen(await api.get<FragmentPage>(`${base}/${documentId}/fragments`, { limit: PAGE }));
    } catch (caught) {
      setError(caught as ApiError);
    }
  }

  return (
    <div className="stack-lg">
      <form onSubmit={add} className="stack measure">
        <h2>Add a work</h2>
        <div className="field-row">
          <div className="grow">
            <label htmlFor="identifier">DOI, PMID or PMCID</label>
            <input
              id="identifier"
              type="text"
              placeholder="10.1038/nbt.2958"
              value={identifier}
              onChange={(event) => setIdentifier(event.target.value)}
              required
            />
          </div>
          <button className="button" disabled={busy !== null}>
            {busy === "add" ? "Looking it up…" : "Add to library"}
          </button>
        </div>
        <p className="small muted">
          The record is fetched from Crossref (DOI), PubMed (PMID) or Europe PMC (PMCID). You cannot
          type a record in by hand.
        </p>
      </form>

      {error && <Failure error={error} />}
      {notice && (
        <p className="notice" role="status">
          {notice}
        </p>
      )}

      {entries === null && !error && <p className="muted">Loading library…</p>}
      {entries?.length === 0 && (
        <p className="measure">
          This library is empty. Add a work above, or use “Collect literature” to search the sources
          with a question.
        </p>
      )}
      {entries && entries.length > 0 && (
        <ul className="list">
          {entries.map((entry) => {
            const id = entry.document.id;
            const count = counts[id];
            const working = busy === id;
            return (
              <li key={id} className="stack">
                <DocumentRecord document={entry.document} />
                <div className="row">
                  {count === undefined ? (
                    <span className="small muted">Checking stored text…</span>
                  ) : count > 0 ? (
                    <>
                      <span className="tag done">{count} passages stored</span>
                      <button type="button" className="button quiet" onClick={() => read(id)}>
                        {open?.document_id === id ? "Hide text" : "Read text"}
                      </button>
                    </>
                  ) : (
                    <>
                      <span className="tag">No full text stored</span>
                      <button
                        type="button"
                        className="button quiet"
                        disabled={busy !== null}
                        onClick={() => ingest(entry)}
                      >
                        {working ? "Asking Europe PMC…" : "Ingest open-access text"}
                      </button>
                    </>
                  )}
                  <button
                    type="button"
                    className="button danger"
                    disabled={busy !== null}
                    onClick={() => remove(entry)}
                  >
                    Remove
                  </button>
                </div>
                {open?.document_id === id && (
                  <div>
                    <p className="small muted" style={{ marginBottom: "0.5rem" }}>
                      {open.total > open.fragments.length
                        ? `First ${open.fragments.length} of ${open.total} passages. `
                        : ""}
                      Retrieved article text, not verified facts.
                    </p>
                    {open.fragments.map((fragment) => (
                      <Excerpt key={fragment.id} fragment={fragment} />
                    ))}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
