"use client";

import { useEffect, useState } from "react";

import { Failure } from "@/components/records";
import { type ApiError, api } from "@/lib/api";
import type { Capability } from "@/lib/types";

const STATUS: Record<string, { label: string; tone: string }> = {
  implemented: { label: "Works", tone: "done" },
  partial: { label: "Partly works", tone: "caution" },
  interface_only: { label: "Declared only", tone: "" },
  planned: { label: "Not built", tone: "" },
};

export default function SystemPage() {
  const [capabilities, setCapabilities] = useState<Capability[] | null>(null);
  const [error, setError] = useState<ApiError | null>(null);

  useEffect(() => {
    api.get<Capability[]>("/system/capabilities").then(setCapabilities, setError);
  }, []);

  return (
    <div className="stack-lg">
      <div className="stack measure">
        <h1>What works</h1>
        <p>
          The server reports the real state of each component. Anything not marked as working
          should be treated as absent, whatever its name suggests.
        </p>
      </div>
      {error && <Failure error={error} />}
      {capabilities === null && !error && <p className="muted">Loading…</p>}
      {capabilities && (
        <table>
          <thead>
            <tr>
              <th scope="col">Component</th>
              <th scope="col">State</th>
              <th scope="col">Notes from the server</th>
            </tr>
          </thead>
          <tbody>
            {capabilities.map((capability) => {
              const status = STATUS[capability.status] ?? { label: capability.status, tone: "" };
              return (
                <tr key={capability.component}>
                  <td>{capability.component.replaceAll("_", " ")}</td>
                  <td>
                    <span className={`tag ${status.tone}`}>{status.label}</span>
                  </td>
                  <td>{capability.notes}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </div>
  );
}
