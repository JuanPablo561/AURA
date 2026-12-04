"use client";

import { type FormEvent, useState } from "react";

import { type ApiError, api } from "@/lib/api";
import type { SearchHit, SearchResponse } from "@/lib/types";

import { DocumentRecord, Excerpt, Failure } from "./records";

/** Consecutive hits of the same document are shown under one record. */
function grouped(hits: SearchHit[]): SearchHit[][] {
  const groups: SearchHit[][] = [];
  for (const hit of hits) {
    const last = groups[groups.length - 1];
    if (last && last[0]!.document.id === hit.document.id) last.push(hit);
    else groups.push([hit]);
  }
  return groups;
}

export function SearchPanel({ projectId }: { projectId: string }) {
  const [query, setQuery] = useState("");
  const [result, setResult] = useState<SearchResponse | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  async function search(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setResult(
        await api.get<SearchResponse>(`/projects/${projectId}/search`, { q: query, limit: 10 }),
      );
    } catch (caught) {
      setResult(null);
      setError(caught as ApiError);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="stack-lg">
      <form onSubmit={search} className="stack measure">
        <h2>Search the text of this library</h2>
        <div className="field-row">
          <div className="grow">
            <label htmlFor="query">Words to look for</label>
            <input
              id="query"
              type="search"
              minLength={3}
              maxLength={300}
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              required
            />
          </div>
          <button className="button" disabled={busy}>
            {busy ? "Searching…" : "Search"}
          </button>
        </div>
        <p className="small muted">
          Matches words, not meaning: synonyms and paraphrases are missed, and a passage sharing a
          single word is still returned. Only works with stored full text are searched.
        </p>
      </form>

      {error && <Failure error={error} />}

      {result && (
        <div className="stack">
          <p className={`notice${result.evidence_found ? "" : " caution"}`} role="status">
            {result.message} Searched {result.fragments_searched} passages in{" "}
            {result.documents_with_full_text} of {result.documents_in_library} works.
          </p>
          {grouped(result.results).map((group) => (
            <div key={group[0]!.rank} className="stack">
              <DocumentRecord document={group[0]!.document} />
              <div>
                {group.map((hit) => (
                  <Excerpt key={hit.fragment.id} fragment={hit.fragment} rank={hit.rank} score={hit.score} />
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
