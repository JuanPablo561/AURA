import type { FullTextStatus, PublicationType } from "./types";

export type IdentifierInput = { doi: string } | { pmid: string } | { pmcid: string };

/** Decide which identifier the user typed. Returns null rather than guessing; the
 *  backend still validates whatever is sent. */
export function detectIdentifier(raw: string): IdentifierInput | null {
  const value = raw.trim();
  const pmc = /^pmc(\d+)$/i.exec(value);
  if (pmc) return { pmcid: `PMC${pmc[1]}` };
  const pmid = /^(?:pmid:\s*)?(\d{1,9})$/i.exec(value);
  if (pmid) return { pmid: pmid[1]! };
  const doi = /^(?:https?:\/\/(?:dx\.)?doi\.org\/|doi:\s*)?(10\.\d{4,9}\/\S+)$/i.exec(value);
  if (doi) return { doi: doi[1]! };
  return null;
}

/** "peer_reviewed" is the backend's convention from the record type, not a verified
 *  fact, so the interface names the type and does not assert peer review. */
export function publicationLabel(type: PublicationType): string {
  return {
    peer_reviewed: "Journal article",
    preprint: "Preprint",
    retracted: "Retracted",
    unknown: "Type not established",
  }[type];
}

export function fullTextLabel(status: FullTextStatus): string {
  return {
    ingested: "Full text ingested",
    already_ingested: "Full text already stored",
    refused: "No open-access full text",
    failed: "Full text unusable",
    source_unavailable: "Europe PMC unavailable",
    not_attempted: "Full text not attempted",
    not_from_this_run: "Already in the library",
  }[status];
}

/** Drop the machine-readable reason code the backend puts before its explanation. */
export function plainDetail(detail: string): string {
  return detail.replace(/^[a-z][a-z_]+: /, "");
}

/** A title quoted inside a sentence: without its own final full stop. */
export function quoted(title: string): string {
  return `“${title.replace(/\.$/, "")}”`;
}

/** What a background collection is doing, in the user's words. */
export function progressLabel(stage: string, done: number, total: number): string {
  switch (stage) {
    case "queued":
      return "Waiting for an earlier collection to finish";
    case "searching":
      return total > 0
        ? `Searching the sources (${Math.min(done + 1, total)} of ${total})`
        : "Searching the sources";
    case "saving":
      return "Saving the works into the library";
    case "ingesting":
      return `Fetching open-access full text (work ${Math.min(done + 1, total)} of ${total})`;
    case "retrieving":
      return "Looking for passages that match the question";
    default:
      return "Working";
  }
}

export function authorLine(authors: string[], year: number | null): string {
  const shown = authors.slice(0, 3).join(", ");
  const rest = authors.length - 3;
  const names = !authors.length
    ? "No authors in the record"
    : rest > 0
      ? `${shown} and ${rest} more`
      : shown;
  return year ? `${names} (${year})` : names;
}

export function locationParts(location: string): { path: string[]; place: string } {
  const parts = location.split(" > ").map((part) => part.trim());
  return { path: parts.slice(0, -1), place: parts[parts.length - 1] ?? "" };
}
