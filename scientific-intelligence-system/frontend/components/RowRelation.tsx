"use client";

export type Relation = "independent" | "groups" | "time";

/** `groups` or `order` for the API, or nothing when rows are independent. Rows listed
 * oldest first are sent as their position. Throws a message for the form to show. */
export function relationPayload(relation: Relation, labels: string, rows: number) {
  if (relation === "time") return { order: Array.from({ length: rows }, (_, index) => index) };
  if (relation !== "groups") return {};
  const groups = labels.split(/\r?\n/).map((label) => label.trim()).filter(Boolean);
  if (groups.length !== rows) {
    throw new Error(`Enter one group per data row: the table has ${rows} rows and there are ${groups.length} groups.`);
  }
  return { groups };
}

/** Asks how the rows of a table are related, and for the group of each row if grouped. */
export function RowRelationFields({ id, relation, labels, onRelation, onLabels }: {
  id: string; relation: Relation; labels: string;
  onRelation: (relation: Relation) => void; onLabels: (labels: string) => void;
}) {
  return (
    <>
      <div>
        <label htmlFor={`${id}-relation`}>How the rows are related</label>
        <p className="small muted" id={`${id}-relation-help`}>
          This decides which rows are held out to test the model. Repeated measurements
          tested as if they were independent make a model look better than it is.
        </p>
        <select id={`${id}-relation`} aria-describedby={`${id}-relation-help`} value={relation}
          onChange={(event) => onRelation(event.target.value as Relation)}>
          <option value="independent">Each row is an independent measurement</option>
          <option value="groups">Rows belong to samples, batches or runs</option>
          <option value="time">Rows are listed from oldest to newest</option>
        </select>
      </div>
      {relation === "groups" && (
        <div>
          <label htmlFor={`${id}-groups`}>Group of each row</label>
          <p className="small muted" id={`${id}-groups-help`}>
            One label per line, in the order of the data rows: the sample, batch or run
            each row came from. At least five different groups. Whole groups are held out.
          </p>
          <textarea id={`${id}-groups`} aria-describedby={`${id}-groups-help`} value={labels}
            onChange={(event) => onLabels(event.target.value)} rows={5} required />
        </div>
      )}
    </>
  );
}
