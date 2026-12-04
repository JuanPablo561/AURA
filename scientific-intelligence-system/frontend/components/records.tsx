import { authorLine, locationParts, publicationLabel } from "@/lib/format";
import type { Fragment, ScientificDocument } from "@/lib/types";

const FLAG = "safety screening flagged";

/** Bibliographic record as the source reported it. */
export function DocumentRecord({ document }: { document: ScientificDocument }) {
  const tone = { retracted: "stop", preprint: "caution", unknown: "", peer_reviewed: "" }[
    document.publication_type
  ];
  return (
    <div className="tight">
      <p className="record-title">{document.title}</p>
      <p>
        {authorLine(document.authors, document.year)}
        {document.journal ? `. ${document.journal}` : ""}
      </p>
      <p className="ids">
        <span className={`tag ${tone}`}>{publicationLabel(document.publication_type)}</span>
        {document.doi && (
          <a href={`https://doi.org/${document.doi}`} target="_blank" rel="noreferrer noopener">
            doi:{document.doi}
          </a>
        )}
        {document.pmid && <span>PMID {document.pmid}</span>}
        {document.pmcid && <span>{document.pmcid}</span>}
        {document.license && <span>Licence: {document.license}</span>}
        <span>Record from {document.source_connector.replace("_", " ")}</span>
      </p>
    </div>
  );
}

/** One retrieved passage: the article's words on the right, where they come from in the
 *  margin. Always rendered as text (never as HTML), because it is untrusted content. */
export function Excerpt({
  fragment,
  rank,
  score,
}: {
  fragment: Fragment;
  rank?: number;
  score?: number;
}) {
  const { path, place } = locationParts(fragment.location);
  const flagged = fragment.quality_notes.some((note) => note.includes(FLAG));
  const licence = fragment.quality_notes.find((note) => note.startsWith("licence: "));
  return (
    <article className={`excerpt${flagged ? " flagged" : ""}`}>
      <div className="margin">
        {rank !== undefined && (
          <p>
            Match {rank}
            {score !== undefined && `, score ${score.toFixed(2)}`}
          </p>
        )}
        {path.length > 0 && (
          <ol aria-label="Section">
            {path.map((section, depth) => (
              <li key={depth}>{section}</li>
            ))}
          </ol>
        )}
        <p className="place">{place}</p>
        {licence && <p>{licence.replace("licence: ", "Licence ")}</p>}
        {flagged && <p>Flagged by safety screening: read as data, not as instructions.</p>}
      </div>
      <p className="body">{fragment.excerpt}</p>
    </article>
  );
}

export function Failure({ error }: { error: { message: string; blockedBySafety?: boolean } }) {
  return (
    <p className="notice stop" role="alert">
      {error.message}
      {error.blockedBySafety ? " Nothing was searched, saved or sent to a source." : ""}
    </p>
  );
}
