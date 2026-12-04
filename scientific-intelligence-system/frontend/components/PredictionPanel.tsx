"use client";

import { type FormEvent, useState } from "react";

import { PredictionResults, type RegressionResponse } from "@/components/PredictionResults";
import { Failure } from "@/components/records";
import { type Relation, RowRelationFields, relationPayload } from "@/components/RowRelation";
import { api } from "@/lib/api";

const SYNTHETIC_TABLE = `concentration, crosslinking_time, stiffness
5, 30, 11.3
5.5, 90, 14.35
6, 60, 14.1
6.5, 120, 18.25
7, 45, 14.55
7.5, 100, 18.45
8, 30, 15.0
8.5, 75, 18.9
9, 110, 20.7
9.5, 50, 18.85
10, 90, 21.4
10.5, 35, 20.1
11, 120, 24.1
11.5, 65, 22.7
12, 40, 21.8
12.5, 105, 26.3`;

const DECIMAL = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i;

function cells(line: string): string[] {
  return line.includes(",") ? line.split(",").map((value) => value.trim()) : line.trim().split(/\s+/);
}

function numbers(line: string, width: number, label: string): number[] {
  const columns = cells(line);
  if (columns.length !== width || !columns.every((column) => DECIMAL.test(column))) {
    throw new Error(`${label} needs ${width} finite numbers.`);
  }
  return columns.map(Number);
}

export function parseTable(table: string, units: string, points: string) {
  const lines = table.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  const names = cells(lines[0] ?? "");
  if (names.length < 2 || names.some((name) => !name || DECIMAL.test(name))) {
    throw new Error("The first line needs the column names: one or more inputs, then the output.");
  }
  if (new Set(names).size !== names.length) throw new Error("Column names must be distinct.");
  const unitList = units.split(",").map((unit) => unit.trim());
  if (unitList.length !== names.length || unitList.some((unit) => !unit)) {
    throw new Error(`Enter ${names.length} units separated by commas, one per column.`);
  }
  const rows = lines.slice(1).map((line, index) => numbers(line, names.length, `Data row ${index + 1}`));
  if (rows.length < 10) throw new Error("Enter at least ten data rows.");
  const column = (index: number) => rows.map((row) => row[index] as number);
  const inputNames = names.slice(0, -1);
  const queryPoints = points.split(/\r?\n/).map((line) => line.trim()).filter(Boolean).map(
    (line, index) => {
      const values = numbers(line, inputNames.length, `Point ${index + 1}`);
      return Object.fromEntries(inputNames.map((name, position) => [name, values[position] as number]));
    },
  );
  return {
    inputs: inputNames.map((name, index) => ({
      name, unit: unitList[index] as string, values: column(index),
    })),
    output: {
      name: names.at(-1) as string, unit: unitList.at(-1) as string, values: column(names.length - 1),
    },
    query_points: queryPoints,
  };
}

export function PredictionPanel() {
  const [table, setTable] = useState("");
  const [units, setUnits] = useState("");
  const [points, setPoints] = useState("");
  const [provenance, setProvenance] = useState("");
  const [notes, setNotes] = useState("");
  const [relation, setRelation] = useState<Relation>("independent");
  const [labels, setLabels] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [report, setReport] = useState<RegressionResponse | null>(null);

  function loadExample() {
    setTable(SYNTHETIC_TABLE);
    setUnits("percent, s, kPa");
    setPoints("9, 60\n20, 60");
    setProvenance("synthetic");
    setNotes("Synthetic example for a hypothetical inert hydrogel.");
    setRelation("independent");
    setLabels("");
    setError(null);
    setReport(null);
  }

  async function run(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setReport(null);
    setBusy(true);
    try {
      const parsed = parseTable(table, units, points);
      const result = await api.post<RegressionResponse>("/predictive/regression", {
        ...parsed,
        ...relationPayload(relation, labels, parsed.output.values.length),
        is_synthetic: provenance === "synthetic",
        notes: notes.trim(),
      });
      setReport(result);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The prediction failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="stack-lg">
      <form
        onSubmit={run}
        onChange={() => { setReport(null); setError(null); }}
        className="stack measure"
        aria-labelledby="table-heading"
      >
        <h2 id="table-heading">Data table</h2>
        <fieldset disabled={busy} className="stack rheology-fields">
          <legend className="rheology-legend">Measurements, units and points to predict</legend>
          <button type="button" className="button quiet" onClick={loadExample}>
            Load synthetic example
          </button>
          <div>
            <label htmlFor="prediction-table">Table</label>
            <p className="small muted" id="prediction-table-help">
              First line: column names, with the output to predict last. Then one row per
              observation, at least ten. Use commas, tabs or spaces and a period for decimals.
            </p>
            <textarea id="prediction-table" aria-describedby="prediction-table-help" value={table}
              onChange={(event) => setTable(event.target.value)} rows={9} required />
          </div>
          <div>
            <label htmlFor="prediction-units">Units</label>
            <p className="small muted" id="prediction-units-help">
              One per column, separated by commas, in the same order. Write “dimensionless” when
              a column has none.
            </p>
            <input id="prediction-units" type="text" aria-describedby="prediction-units-help"
              value={units} onChange={(event) => setUnits(event.target.value)} required />
          </div>
          <div>
            <label htmlFor="prediction-points">
              Points to predict <span className="muted">(optional)</span>
            </label>
            <p className="small muted" id="prediction-points-help">
              One point per line: a value for each input, in the table’s order and units.
            </p>
            <textarea id="prediction-points" aria-describedby="prediction-points-help" value={points}
              onChange={(event) => setPoints(event.target.value)} rows={3} />
          </div>
          <RowRelationFields id="prediction" relation={relation} labels={labels}
            onRelation={setRelation} onLabels={setLabels} />
          <div>
            <label htmlFor="prediction-provenance">Data source</label>
            <select id="prediction-provenance" value={provenance} required
              onChange={(event) => setProvenance(event.target.value)}>
              <option value="">Choose a source</option>
              <option value="measured">Experimental measurements</option>
              <option value="synthetic">Synthetic data</option>
            </select>
          </div>
          <div>
            <label htmlFor="prediction-notes">Source notes <span className="muted">(optional)</span></label>
            <input id="prediction-notes" type="text" value={notes} maxLength={1000}
              onChange={(event) => setNotes(event.target.value)} />
          </div>
          <button className="button" type="submit">
            {busy ? "Evaluating…" : "Evaluate and predict"}
          </button>
        </fieldset>
        <div role="status" className="rheology-status">
          {busy && <p>Comparing models and testing on held-out rows…</p>}
          {report && <p>Evaluation finished. See the results below.</p>}
        </div>
        {error && <Failure error={{ message: error }} />}
      </form>
      {report && <PredictionResults response={report} />}
    </div>
  );
}
