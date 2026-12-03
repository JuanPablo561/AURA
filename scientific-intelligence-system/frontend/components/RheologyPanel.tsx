"use client";

import { type FormEvent, useState } from "react";

import { RheologyResults, type RheologyFitResponse } from "@/components/RheologyResults";
import { Failure } from "@/components/records";
import { api } from "@/lib/api";

type Measurement = "viscosity" | "shear_stress";

const MEASUREMENTS = {
  viscosity: { label: "Apparent viscosity", unit: "Pa*s" },
  shear_stress: { label: "Shear stress", unit: "Pa" },
};

const SYNTHETIC_CURVE = `0.1, 8.10
0.2, 6.29
0.5, 4.95
1, 4.13
2, 3.22
5, 2.54
10, 2.01
20, 1.61
50, 1.22
100, 1.00`;

const DECIMAL = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i;

function parseMeasurements(rows: string) {
  const shearRate: number[] = [];
  const measured: number[] = [];
  for (const [index, rawLine] of rows.split(/\r?\n/).entries()) {
    const line = rawLine.trim();
    if (!line) continue;
    const columns = line.includes(",") ? line.split(",").map((value) => value.trim()) : line.split(/\s+/);
    const [rate, value] = columns.map(Number);
    if (
      columns.length !== 2 || !columns.every((column) => DECIMAL.test(column))
      || rate === undefined || !Number.isFinite(rate) || rate <= 0
      || value === undefined || !Number.isFinite(value) || value <= 0
    ) {
      throw new Error(`Line ${index + 1} needs two positive finite numbers.`);
    }
    shearRate.push(rate);
    measured.push(value);
  }
  if (shearRate.length < 4) throw new Error("Enter at least four measurement pairs.");
  if (new Set(shearRate).size < 3) throw new Error("Enter at least three distinct shear rates.");
  return { shearRate, measured };
}

export function RheologyPanel() {
  const [rows, setRows] = useState("");
  const [measurement, setMeasurement] = useState<Measurement>("viscosity");
  const [rateUnit, setRateUnit] = useState("1/s");
  const [measuredUnit, setMeasuredUnit] = useState(MEASUREMENTS.viscosity.unit);
  const [provenance, setProvenance] = useState("");
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [report, setReport] = useState<RheologyFitResponse | null>(null);

  function loadExample() {
    setRows(SYNTHETIC_CURVE);
    setMeasurement("viscosity");
    setRateUnit("1/s");
    setMeasuredUnit(MEASUREMENTS.viscosity.unit);
    setProvenance("synthetic");
    setNotes("Synthetic example for a hypothetical inert fluid.");
    setError(null);
    setReport(null);
  }

  async function fit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setReport(null);
    setBusy(true);
    try {
      const { shearRate, measured } = parseMeasurements(rows);
      const values = measurement === "viscosity"
        ? { viscosity: measured, viscosity_unit: measuredUnit.trim() }
        : { shear_stress: measured, shear_stress_unit: measuredUnit.trim() };
      if (!rateUnit.trim() || !measuredUnit.trim()) throw new Error("Enter both measurement units.");
      const result = await api.post<RheologyFitResponse>("/rheology/fit", {
        shear_rate: shearRate,
        shear_rate_unit: rateUnit.trim(),
        ...values,
        is_synthetic: provenance === "synthetic",
        notes: notes.trim(),
      });
      setReport(result);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Model fitting failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="stack-lg">
      <form
        onSubmit={fit}
        onChange={() => { setReport(null); setError(null); }}
        className="stack measure"
        aria-labelledby="curve-heading"
      >
        <h2 id="curve-heading">Flow curve</h2>
        <fieldset disabled={busy} className="stack rheology-fields">
          <legend className="rheology-legend">Measurements and data source</legend>
          <button type="button" className="button quiet" onClick={loadExample}>
            Load synthetic example
          </button>
          <div>
            <label htmlFor="rheology-measurement">Second column</label>
            <select
              id="rheology-measurement"
              value={measurement}
              onChange={(event) => {
                const next = event.target.value as Measurement;
                setMeasurement(next);
                setMeasuredUnit(MEASUREMENTS[next].unit);
              }}
            >
              {Object.entries(MEASUREMENTS).map(([value, { label }]) => (
                <option key={value} value={value}>{label}</option>
              ))}
            </select>
          </div>
          <div className="rheology-units">
            <div>
              <label htmlFor="rheology-rate-unit">Shear rate unit</label>
              <input id="rheology-rate-unit" type="text" value={rateUnit} required
                onChange={(event) => setRateUnit(event.target.value)} />
            </div>
            <div>
              <label htmlFor="rheology-measured-unit">{MEASUREMENTS[measurement].label} unit</label>
              <input id="rheology-measured-unit" type="text" value={measuredUnit} required
                onChange={(event) => setMeasuredUnit(event.target.value)} />
            </div>
          </div>
          <div>
            <label htmlFor="rheology-rows">Measurements</label>
            <p className="small muted" id="rheology-row-help">
              Paste one pair per line with shear rate first. Use commas, tabs or spaces between
              columns and a period for decimals. Enter at least four pairs without a header.
            </p>
            <textarea id="rheology-rows" aria-describedby="rheology-row-help" value={rows}
              onChange={(event) => setRows(event.target.value)} rows={7} required />
          </div>
          <div>
            <label htmlFor="rheology-provenance">Data source</label>
            <select id="rheology-provenance" value={provenance} required
              onChange={(event) => setProvenance(event.target.value)}>
              <option value="">Choose a source</option>
              <option value="measured">Experimental measurements</option>
              <option value="synthetic">Synthetic data</option>
            </select>
          </div>
          <div>
            <label htmlFor="rheology-notes">Source notes <span className="muted">(optional)</span></label>
            <input id="rheology-notes" type="text" value={notes} maxLength={1000}
              onChange={(event) => setNotes(event.target.value)} />
          </div>
          <button className="button" type="submit">{busy ? "Fitting…" : "Fit models"}</button>
        </fieldset>
        <div role="status" className="rheology-status">
          {busy && <p>Fitting steady-shear models…</p>}
          {report && <p>Model fitting finished. See the results below.</p>}
        </div>
        {error && <Failure error={{ message: error }} />}
      </form>
      {report && <RheologyResults response={report} />}
    </div>
  );
}
