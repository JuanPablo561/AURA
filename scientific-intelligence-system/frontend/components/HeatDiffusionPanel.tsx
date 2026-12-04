"use client";

import { type FormEvent, useState } from "react";

import { Failure } from "@/components/records";
import { api } from "@/lib/api";

interface HeatDiffusionResult {
  method: string;
  equation: string;
  boundary_condition: "insulated";
  diffusivity_m2_s: number;
  cell_width_m: number;
  cell_centres_m: number[];
  times_s: number[];
  temperature_k: number[][];
  conservation_check: { quantity: string; relative_error: number; tolerance: number; passed: boolean };
  software_versions: Record<string, string>;
  physically_validated: false;
  limitations: string[];
}

const QUANTITIES = [
  {
    name: "length", label: "Slab length", unitKey: "lengthUnit",
    units: [["mm", "mm"], ["cm", "cm"], ["m", "m"]],
  },
  {
    name: "diffusivity", label: "Thermal diffusivity", unitKey: "diffusivityUnit",
    units: [["mm^2/s", "mm²/s"], ["cm^2/s", "cm²/s"], ["m^2/s", "m²/s"]],
  },
  {
    name: "duration", label: "Duration", unitKey: "durationUnit",
    units: [["s", "s"], ["min", "min"], ["h", "h"]],
  },
] as const;

const EMPTY_DRAFT = {
  length: "", lengthUnit: "mm", diffusivity: "", diffusivityUnit: "mm^2/s",
  duration: "", durationUnit: "s", profile: "", temperatureUnit: "K", snapshots: "11",
};

function quantity(value: string, unit: string, label: string) {
  const numeric = Number(value);
  if (!Number.isFinite(numeric) || numeric <= 0) throw new Error(`${label} must be positive.`);
  return { value: numeric, unit };
}

function initialTemperatures(profile: string): number[] {
  const tokens = profile.trim().split(/\s*,\s*|\s+/);
  if (tokens.length < 4 || tokens.length > 512) throw new Error("Enter 4 to 512 temperatures.");
  const values = tokens.map(Number);
  const decimal = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i;
  if (!tokens.every((token, index) => decimal.test(token) && Number.isFinite(values[index]))) {
    throw new Error("Enter finite temperatures separated by commas or spaces.");
  }
  return values;
}

function displayNumber(value: number | undefined): string {
  return value === undefined ? "—" : Number(value.toPrecision(7)).toString();
}

function HeatDiffusionResults({ result }: { result: HeatDiffusionResult }) {
  const last = result.times_s.length - 1;
  const [snapshot, setSnapshot] = useState(last);
  const initial = result.temperature_k[0];
  const selected = result.temperature_k[snapshot];
  const check = result.conservation_check;

  return (
    <section className="stack measure" aria-labelledby="heat-results-heading">
      <h2 id="heat-results-heading">Temperature profiles</h2>
      <div className="notice stack">
        <p><strong>Numerical simulation</strong> · Physical validation pending.</p>
        <p>Method {result.method}. Each cell is {displayNumber(result.cell_width_m)} m wide.</p>
      </div>
      <div className={`notice tight${check.passed ? "" : " caution"}`}>
        <p><strong>Conservation check {check.passed ? "passed" : "failed"}</strong></p>
        <p>
          The maximum relative change in {check.quantity} was {displayNumber(check.relative_error)}.
          The tolerance was {displayNumber(check.tolerance)}.
        </p>
      </div>
      <details className="tight">
        <summary>Model assumptions and limitations</summary>
        <p><code>{result.equation}</code> with {result.boundary_condition} boundaries.</p>
        <p>Thermal diffusivity {displayNumber(result.diffusivity_m2_s)} m²/s.</p>
        <ul>{result.limitations.map((limitation) => <li key={limitation}>{limitation}</li>)}</ul>
        <p className="small muted">
          Software {Object.entries(result.software_versions).map(([name, version]) => `${name} ${version}`).join(" · ")}
        </p>
      </details>
      <div className="rheology-fields">
        <label htmlFor="heat-output-time">Comparison time</label>
        <select id="heat-output-time" value={snapshot} onChange={(event) => setSnapshot(Number(event.target.value))}>
          {result.times_s.slice(1).map((time, offset) => {
            const index = offset + 1;
            return (
              <option key={index} value={index}>
                {displayNumber(time)} s{index === last ? " (final)" : ""}
              </option>
            );
          })}
        </select>
      </div>
      <table aria-label="Initial and selected temperatures by cell">
        <thead>
          <tr>
            <th scope="col">Cell centre (m)</th>
            <th scope="col">Initial (K)</th>
            <th scope="col">At {displayNumber(result.times_s[snapshot])} s (K)</th>
          </tr>
        </thead>
        <tbody>
          {result.cell_centres_m.map((position, index) => (
            <tr key={index}>
              <th scope="row">{displayNumber(position)}</th>
              <td>{displayNumber(initial?.[index])}</td>
              <td>{displayNumber(selected?.[index])}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

export function HeatDiffusionPanel() {
  const [draft, setDraft] = useState(EMPTY_DRAFT);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<HeatDiffusionResult | null>(null);

  function update(field: keyof typeof EMPTY_DRAFT, value: string) {
    setDraft((previous) => ({ ...previous, [field]: value }));
    setResult(null);
    setError(null);
  }

  function loadExample() {
    setDraft({
      ...EMPTY_DRAFT, length: "10", diffusivity: "0.12", duration: "60", profile: "310, 315, 300, 295",
    });
    setResult(null);
    setError(null);
  }

  async function run(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setResult(null);
    setError(null);
    setBusy(true);
    try {
      const body = {
        length: quantity(draft.length, draft.lengthUnit, "Slab length"),
        diffusivity: quantity(draft.diffusivity, draft.diffusivityUnit, "Thermal diffusivity"),
        duration: quantity(draft.duration, draft.durationUnit, "Duration"),
        initial_temperature: initialTemperatures(draft.profile),
        temperature_unit: draft.temperatureUnit,
        snapshots: Number(draft.snapshots),
      };
      setResult(await api.post<HeatDiffusionResult>("/simulations/heat-diffusion", body));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The simulation failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="stack-lg">
      <form className="stack measure" aria-labelledby="heat-input-heading" onSubmit={run}>
        <h2 id="heat-input-heading">Simulation inputs</h2>
        <fieldset disabled={busy} className="stack rheology-fields">
          <legend className="rheology-legend">Slab properties and starting temperatures</legend>
          <button className="button quiet" type="button" onClick={loadExample}>Load synthetic example</button>
          {QUANTITIES.map(({ name, label, unitKey, units }) => (
            <div className="rheology-units" key={name}>
              <div>
                <label htmlFor={`heat-${name}`}>{label}</label>
                <input id={`heat-${name}`} type="number" min="0" step="any" required
                  value={draft[name]} onChange={(event) => update(name, event.target.value)} />
              </div>
              <div>
                <label htmlFor={`heat-${unitKey}`}>{label} unit</label>
                <select id={`heat-${unitKey}`} value={draft[unitKey]}
                  onChange={(event) => update(unitKey, event.target.value)}>
                  {units.map(([value, text]) => <option key={value} value={value}>{text}</option>)}
                </select>
              </div>
            </div>
          ))}
          <div>
            <label htmlFor="heat-profile">Initial temperatures</label>
            <p id="heat-profile-help" className="small muted">
              Enter 4 to 512 cell averages from left to right, separated by commas or spaces.
            </p>
            <textarea id="heat-profile" aria-describedby="heat-profile-help" rows={3} required
              value={draft.profile} onChange={(event) => update("profile", event.target.value)} />
          </div>
          <div className="rheology-units">
            <div>
              <label htmlFor="heat-temperature-unit">Temperature unit</label>
              <select id="heat-temperature-unit" value={draft.temperatureUnit}
                onChange={(event) => update("temperatureUnit", event.target.value)}>
                <option value="K">K</option>
                <option value="degC">°C</option>
                <option value="degF">°F</option>
              </select>
            </div>
            <div>
              <label htmlFor="heat-snapshots">Time snapshots</label>
              <p id="heat-snapshots-help" className="small muted">2 to 101, including the start and end.</p>
              <input id="heat-snapshots" type="number" min="2" max="101" required
                aria-describedby="heat-snapshots-help" value={draft.snapshots}
                onChange={(event) => update("snapshots", event.target.value)} />
            </div>
          </div>
          <button className="button" type="submit">{busy ? "Simulating…" : "Run simulation"}</button>
        </fieldset>
        <div role="status" className="rheology-status">
          {busy && <p>Calculating temperature profiles…</p>}
          {result && <p>Simulation finished.</p>}
        </div>
        {error && <Failure error={{ message: error }} />}
      </form>
      {result && <HeatDiffusionResults result={result} />}
    </div>
  );
}
